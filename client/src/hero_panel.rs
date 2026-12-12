//! Hero Builder controls in the game's overlay. The AP client owns the receipt inventory and
//! selection. Network I/O runs in a worker, never on the game's render thread.
use hudhook::imgui::{Condition, Ui};
use std::io::{Read, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpStream};
use std::thread::{Builder, JoinHandle};
use std::time::{Duration, Instant};

const PORT: u16 = 38302;
const POLL: Duration = Duration::from_secs(2);
const TIMEOUT: Duration = Duration::from_secs(3);
const MAX_RESPONSE: usize = 32 * 1024;

#[derive(Debug)]
struct Slot {
    key: String,
    selected: Option<String>,
    choices: Vec<(String, String)>,
    status: String,
}

impl Slot {
    fn title(&self) -> &str {
        match self.key.as_str() {
            "passive" => "Passive ability",
            "skill" => "Character skill",
            "ultimate" => "Ultimate art",
            "loadout" => "Expedition starting loadout",
            "appearance" => "Appearance",
            "movement" => "Movement and dodge",
            "stats" => "Stats and growth",
            _ => unreachable!("parser validates Hero Builder keys"),
        }
    }

    fn base_choice(&self) -> &str {
        match self.key.as_str() {
            "appearance" => "Base appearance",
            "movement" => "Base movement and dodge",
            "stats" => "Base stats and growth",
            "loadout" => "Base equipment",
            _ => "Empty (keeps own)", // 0.0.122: an Empty slot is the Nightfarer's own ability
        }
    }
}

#[derive(Debug)]
struct Loadout {
    scope: String,
    revision: String,
    base: String,
    status: String,
    editable: bool,
    expedition_draft: bool,
    draft: Option<bool>,
    cost: Option<String>,
    blocked: Option<String>,
    target_actor: Option<String>,
    next_launch: Option<String>,
    template_summary: Option<String>,
    templates: Option<(usize, usize)>,
    slots: Vec<Slot>,
}

#[derive(Debug)]
enum Snapshot {
    Disabled(String),
    Ready(Loadout),
}

fn parse_snapshot(body: &str) -> Result<Snapshot, String> {
    let invalid = || "The AP client sent an invalid Hero Builder state.".to_string();
    let fields: Vec<Vec<&str>> = body.lines().map(|line| line.split('\t').collect()).collect();
    if fields.iter().flatten().any(|value| value.chars().any(char::is_control)) {
        return Err(invalid());
    }
    if let [line] = fields.as_slice() {
        if let ["disabled", reason] = line.as_slice() {
            return Ok(Snapshot::Disabled(reason.to_string()));
        }
    }
    let single = |key: &str| -> Result<String, String> {
        let mut matches = fields.iter().filter(|line| line[0] == key);
        match matches.next().map(Vec::as_slice) {
            Some([_, value]) if !value.is_empty() && matches.next().is_none() => Ok(value.to_string()),
            _ => Err(invalid()),
        }
    };
    let (editable, expedition_draft) = if fields.iter().any(|line| line[0] == "access") {
        match single("access")?.as_str() {
            "hold" => (true, false),
            "draft" => (false, true),
            "away" | "unknown" => (false, false),
            _ => return Err(invalid()),
        }
    } else { (false, false) };
    let optional = |key: &str| fields.iter().any(|line| line[0] == key).then(|| single(key)).transpose();
    let draft = match optional("draft")?.as_deref() {
        None => None,
        Some("clean") => Some(false),
        Some("changed") => Some(true),
        _ => return Err(invalid()),
    };
    let mut templates = None;
    for line in fields.iter().filter(|line| line[0] == "templates") {
        let ["templates", index, count] = line.as_slice() else { return Err(invalid()); };
        let index = index.parse::<usize>().map_err(|_| invalid())?;
        let count = count.parse::<usize>().map_err(|_| invalid())?;
        if templates.is_some() || index > count || (index == 0 && count > 0) { return Err(invalid()); }
        templates = Some((index, count));
    }
    let mut loadout = Loadout {
        scope: single("scope")?, revision: single("revision")?, base: single("base")?,
        status: single("status")?, editable, expedition_draft, draft,
        cost: optional("cost")?, blocked: optional("blocked")?, slots: Vec::new(),
        templates, next_launch: optional("next_launch")?, template_summary: optional("template_summary")?,
        target_actor: optional("target_actor")?,
    };
    for line in &fields {
        if let ["part", key] = line.as_slice() {
            if !matches!(*key, "passive" | "skill" | "ultimate" | "loadout" | "appearance" | "movement" | "stats") ||
                loadout.slots.iter().any(|slot| slot.key == *key) {
                return Err(invalid());
            }
            loadout.slots.push(Slot {
                key: key.to_string(), selected: None, choices: Vec::new(), status: String::new(),
            });
        }
    }
    if loadout.slots.is_empty() {
        return Err(invalid());
    }
    for line in fields {
        match line.as_slice() {
            ["scope" | "revision" | "base" | "status" | "access" | "part" | "draft" | "cost" | "blocked", _] => {}
            ["templates", _, _] | ["target_actor" | "next_launch" | "template_summary", _] => {}
            [kind, key, tail @ ..] => {
                let slot = loadout.slots.iter_mut().find(|slot| slot.key == *key).ok_or_else(invalid)?;
                match (*kind, tail) {
                    ("choice", [donor, label]) if !donor.is_empty() && !label.is_empty()
                        && !slot.choices.iter().any(|(d, _)| d == *donor) => {
                        slot.choices.push((donor.to_string(), label.to_string()));
                    }
                    ("selected", [donor]) if slot.selected.is_none() && !donor.is_empty() => {
                        slot.selected = Some(donor.to_string());
                    }
                    ("part_status", [message]) if slot.status.is_empty() => slot.status = message.to_string(),
                    _ => return Err(invalid()),
                }
            }
            _ => return Err(invalid()),
        }
    }
    if loadout.slots.iter().any(|slot| slot.selected.as_ref()
        .is_some_and(|donor| !slot.choices.iter().any(|(owned, _)| owned == donor))) {
        return Err(invalid());
    }
    Ok(Snapshot::Ready(loadout))
}

fn encode(value: &str) -> String {
    let mut encoded = String::new();
    for b in value.bytes() {
        if b.is_ascii_alphanumeric() || b"-._~".contains(&b) {
            encoded.push(b as char);
        } else {
            use std::fmt::Write;
            write!(encoded, "%{b:02X}").unwrap();
        }
    }
    encoded
}

struct Edit {
    action: &'static str,
    body: String,
}

fn revision_body(loadout: &Loadout) -> String {
    format!("scope={}&revision={}", encode(&loadout.scope), encode(&loadout.revision))
}

fn edit_donor(loadout: &Loadout, slot: &Slot, donor: &str) -> Edit {
    Edit { action: "draft", body: format!("{}&part={}&donor={}",
           revision_body(loadout), encode(&slot.key), encode(donor)) }
}

fn exchange(addr: SocketAddr, post: Option<Edit>) -> Result<Snapshot, String> {
    let unavailable = |_| "Cannot reach the local Archipelago client.".to_string();
    let mut stream = TcpStream::connect_timeout(&addr, TIMEOUT).map_err(unavailable)?;
    // Paid Apply may compile and verify a native regulation before spending a token.
    let read_timeout = if post.as_ref().is_some_and(|edit| edit.action == "apply") {
        Duration::from_secs(300)
    } else { TIMEOUT };
    stream.set_read_timeout(Some(read_timeout)).map_err(unavailable)?;
    stream.set_write_timeout(Some(TIMEOUT)).map_err(unavailable)?;
    let request = match post {
        Some(Edit { action, body }) => format!("POST /hero-builder/{action} HTTP/1.0\r\nHost: {addr}\r\nX-NR-Hero-Builder: 4\r\nX-NR-Expedition-Draft: 1\r\nContent-Type: application/x-www-form-urlencoded\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len()),
        None => format!("GET /hero-builder/state HTTP/1.0\r\nHost: {addr}\r\nX-NR-Hero-Builder: 4\r\nX-NR-Expedition-Draft: 1\r\nConnection: close\r\n\r\n"),
    };
    stream.write_all(request.as_bytes()).map_err(unavailable)?;
    let mut bytes = Vec::new();
    stream.take(MAX_RESPONSE as u64 + 1).read_to_end(&mut bytes).map_err(unavailable)?;
    if bytes.len() > MAX_RESPONSE { return Err("Hero Builder response is too large.".into()); }
    let raw = std::str::from_utf8(&bytes).map_err(|_| "Invalid Hero Builder response encoding.")?;
    let (headers, body) = raw.split_once("\r\n\r\n").ok_or("Incomplete Hero Builder response.")?;
    let status = headers.lines().next().and_then(|line| line.split_whitespace().nth(1));
    if status != Some("200") {
        let message: String = body.trim().chars().filter(|c| !c.is_control()).take(200).collect();
        return Err(if status == Some("404") { "This AP client does not support Hero Builder.".into() }
             else if message.is_empty() { "The AP client rejected the request.".into() } else { message });
    }
    let length = headers.lines().filter_map(|line| line.split_once(':'))
        .find(|(name, _)| name.eq_ignore_ascii_case("Content-Length"))
        .and_then(|(_, value)| value.trim().parse::<usize>().ok());
    if length != Some(body.len()) { return Err("Incomplete Hero Builder state.".into()); }
    parse_snapshot(body)
}

#[derive(Default)]
pub(super) struct Panel {
    open: bool,
    snapshot: Option<Snapshot>,
    request: Option<JoinHandle<Result<Snapshot, String>>>,
    applying: bool,
    next_poll: Option<Instant>,
    error: Option<String>,
}

impl Panel {
    pub(super) fn open(&mut self) {
        if !self.open {
            self.open = true;
            self.next_poll = None;
            self.snapshot = None;
            self.error = None;
        }
    }

    fn request(&mut self, body: Option<Edit>) {
        let addr = SocketAddr::from((Ipv4Addr::LOCALHOST, PORT));
        self.applying = body.as_ref().is_some_and(|edit| edit.action == "apply");
        match Builder::new().name("nr-ap-hero-panel".into()).spawn(move || exchange(addr, body)) {
            Ok(worker) => self.request = Some(worker),
            Err(_) => {
                self.error = Some("Could not start the Hero Builder client connection.".into());
                self.next_poll = Some(Instant::now() + POLL);
            }
        }
    }

    pub(super) fn draw(&mut self, ui: &Ui) {
        if !self.open { return; }
        if self.request.as_ref().is_some_and(|r| r.is_finished()) {
            let response = self.request.take().unwrap().join()
                .unwrap_or_else(|_| Err("Hero Builder connection interrupted.".into()));
            match response {
                Ok(view) => { self.snapshot = Some(view); self.error = None; }
                Err(error) => { self.error = Some(error); }
            }
            self.next_poll = Some(Instant::now() + POLL);
        }
        // A loaded editor is a stable view. New receipts appear on Refresh or reopen;
        // the companion still validates the Hold, receipts and revision on every edit.
        if self.request.is_none() && !matches!(self.snapshot, Some(Snapshot::Ready(_)))
                && self.next_poll.is_none_or(|t| Instant::now() >= t) {
            self.request(None);
        }
        let mut open = true;
        let mut change = None;
        let mut refresh = false;
        ui.window("Hero Builder###nraphb")
            .opened(&mut open)
            .size([415.0, 390.0], Condition::FirstUseEver)
            .size_constraints([280.0, 160.0], [1400.0, 1200.0])
            .bg_alpha(0.96)
            .build(|| {
                if let Some(error) = &self.error { ui.text_wrapped(error); }
                let data = match &self.snapshot {
                    Some(Snapshot::Disabled(reason)) => { ui.text_wrapped(reason); return; }
                    Some(Snapshot::Ready(data)) => data,
                    None => { ui.text_disabled("Connecting to the AP client..."); return; }
                };
                ui.text_colored([0.92, 0.80, 0.54, 1.0], format!("Seed starter: {}", data.base));
                if let Some(actor) = &data.target_actor {
                    ui.text_wrapped(format!("This build uses {actor}'s movement slot. Select {actor} in Character Selection."));
                }
                ui.text_wrapped(&data.status);
                if let Some(cost) = &data.cost { ui.text_wrapped(cost); }
                else if data.templates.is_some() { ui.text("Unlimited builds"); }
                if self.applying && self.request.is_some() { ui.text_wrapped("Validating your build..."); }
                if data.draft.is_none() {
                    ui.text_wrapped("Update the Archipelago companion to edit this build.");
                }
                let ready = data.draft.is_some() && self.request.is_none() && self.error.is_none();
                let editable = data.editable && ready;
                let can_draft = (data.editable || data.expedition_draft) && ready;
                {
                    let _disabled = ui.begin_disabled(self.request.is_some());
                    refresh = ui.button("Refresh unlocks");
                }
                if let Some((index, count)) = data.templates {
                    if let Some(target) = &data.next_launch { ui.text(format!("Next launch: {target}")); }
                    ui.text_wrapped("To load your chosen template, quit Nightreign to desktop and enter /launch in the connected client.");
                    let _disabled = ui.begin_disabled(!editable || data.draft == Some(true));
                    if ui.button("Return to defaults") {
                        change = Some(Edit { action: "defaults", body: revision_body(data) });
                    }
                    if count > 0 {
                        ui.text(format!("Saved template {index} of {count}"));
                        if let Some(summary) = &data.template_summary { ui.text_wrapped(summary); }
                        let indexed = |action, target| Edit { action, body: format!("{}&index={target}", revision_body(data)) };
                        if index > 1 && ui.button("Previous") { change = Some(indexed("browse", index - 1)); }
                        if index < count && ui.button("Next") { change = Some(indexed("browse", index + 1)); }
                        if ui.button("Activate template") { change = Some(indexed("activate", index)); }
                    }
                    ui.separator();
                }
                if data.draft == Some(true) {
                    if let Some(reason) = &data.blocked { ui.text_wrapped(reason); }
                    else if data.expedition_draft { ui.text_wrapped("Return to the Hold to apply this draft."); }
                    let _disabled = ui.begin_disabled(!can_draft);
                    {
                        let _blocked = ui.begin_disabled(!editable || data.blocked.is_some());
                        if ui.button("Apply Build") {
                            change = Some(Edit { action: "apply", body: revision_body(data) });
                        }
                    }
                    ui.same_line();
                    if ui.button("Discard changes") {
                        change = Some(Edit { action: "discard", body: revision_body(data) });
                    }
                }
                ui.separator();
                for slot in &data.slots {
                    let _id = ui.push_id(&slot.key);
                    ui.text(slot.title());
                    let chosen = slot.choices.iter().find(|(donor, _)| Some(donor) == slot.selected.as_ref());
                    let empty = slot.base_choice();
                    let preview = chosen.map(|(_, label)| label.as_str()).unwrap_or(empty);
                    let _disabled = ui.begin_disabled(self.request.is_some() || slot.choices.is_empty());
                    ui.set_next_item_width(-1.0);
                    if let Some(_combo) = ui.begin_combo("##choice", preview) {
                        // Allow inspection of newly received items during an expedition.
                        let _read_only = ui.begin_disabled(!can_draft);
                        if ui.selectable_config(empty).selected(chosen.is_none()).build() && chosen.is_some() {
                            change = Some(edit_donor(data, slot, ""));
                        }
                        for (donor, label) in &slot.choices {
                            let _donor_id = ui.push_id(donor);
                            let selected = slot.selected.as_ref() == Some(donor);
                            if ui.selectable_config(format!("{label} ({donor})")).selected(selected).build() && !selected {
                                change = Some(edit_donor(data, slot, donor));
                            }
                        }
                    }
                    drop(_disabled);
                    ui.spacing();
                }
                if ui.collapsing_header("Build status", hudhook::imgui::TreeNodeFlags::empty()) {
                    for slot in &data.slots {
                        if !slot.status.is_empty() { ui.text_wrapped(format!("{}: {}", slot.title(), slot.status)); }
                    }
                }
            });
        self.open = open;
        if let Some(body) = change { self.request(Some(body)); }
        else if refresh { self.request(None); }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{BufRead, BufReader};
    use std::net::TcpListener;

    const STATE: &str = "scope\tteam A&1\nrevision\t7\nbase\tDuchess\nstatus\tAwaiting native verification\npart\tpassive\npart\tskill\nchoice\tskill\tGuardian\tWhirlwind\nselected\tskill\tGuardian\npart_status\tskill\tSelection saved\n";

    #[test]
    fn owned_selection_and_empty_slot() {
        let Snapshot::Ready(data) = parse_snapshot(STATE).unwrap() else { panic!() };
        assert_eq!(data.slots.len(), 2);
        assert!(data.slots[0].choices.is_empty() && data.slots[0].selected.is_none());
        assert_eq!(data.slots[1].selected.as_deref(), Some("Guardian"));
        assert_eq!(data.slots[1].status, "Selection saved");
        assert_eq!(edit_donor(&data, &data.slots[1], "").body, "scope=team%20A%261&revision=7&part=skill&donor=");
        assert!(matches!(parse_snapshot("disabled\tDisabled for this seed\r\n"), Ok(Snapshot::Disabled(_))));
    }

    #[test]
    fn malformed_or_unowned_slots_are_rejected() {
        for extra in ["selected\tpassive\tDuchess", "choice\tloadout\tWylder\tKit",
                      "choice\tskill\tGuardian\tOther label", "revision\t8", "part\tskill",
                      "part_status\tpassive\tBad\0label"] {
            assert!(parse_snapshot(&format!("{STATE}{extra}\n")).is_err(), "{extra}");
        }
        assert!(parse_snapshot("scope\ta\n").is_err());
    }

    #[test]
    fn only_confirmed_hold_enables_edits() {
        for (access, expected, draft) in [("access\thold\n", true, false), ("access\taway\n", false, false),
                ("access\tdraft\n", false, true), ("access\tunknown\n", false, false), ("", false, false)] {
            let Snapshot::Ready(view) = parse_snapshot(&format!("{STATE}{access}")).unwrap() else { panic!() };
            assert_eq!(view.editable, expected);
            assert_eq!(view.expedition_draft, draft);
            assert_eq!(view.slots[1].selected.as_deref(), Some("Guardian"));
        }
        assert!(parse_snapshot(&format!("{STATE}access\thold\naccess\taway\n")).is_err());
        assert!(parse_snapshot(&format!("{STATE}access\tmaybe\n")).is_err());
    }

    #[test]
    fn new_slots_keep_natural_defaults_and_independent_donors() {
        let data = format!("{STATE}draft\tchanged\ncost\tOne token per rebuild\nblocked\tChoose starting equipment\npart\tappearance\npart\tmovement\npart\tstats\nchoice\tappearance\tRaider\tRaider appearance\nselected\tappearance\tRaider\n");
        let Snapshot::Ready(view) = parse_snapshot(&data).unwrap() else { panic!() };
        assert_eq!(view.draft, Some(true));
        assert_eq!(view.cost.as_deref(), Some("One token per rebuild"));
        assert_eq!(view.blocked.as_deref(), Some("Choose starting equipment"));
        assert_eq!(view.slots[2].selected.as_deref(), Some("Raider"));
        assert_eq!(view.slots[2].base_choice(), "Base appearance");
        assert_eq!(view.slots[3].base_choice(), "Base movement and dodge");
        assert_eq!(view.slots[4].base_choice(), "Base stats and growth");
        assert!(view.slots[3].selected.is_none() && view.slots[4].selected.is_none());
        assert!(parse_snapshot(&format!("{data}selected\tmovement\tRaider\n")).is_err());
    }

    #[test]
    fn template_navigation_and_actor_are_distinct_from_seed_starter() {
        let data = format!("{STATE}templates\t2\t3\nnext_launch\tStock characters\ntarget_actor\tGuardian\ntemplate_summary\tMovement: Guardian, Skill: Ironeye\n");
        let Snapshot::Ready(view) = parse_snapshot(&data).unwrap() else { panic!() };
        assert_eq!(view.templates, Some((2, 3)));
        assert_eq!(view.base, "Duchess");
        assert_eq!(view.target_actor.as_deref(), Some("Guardian"));
        assert_eq!(view.next_launch.as_deref(), Some("Stock characters"));
        assert!(parse_snapshot(&format!("{STATE}templates\t0\t2\n")).is_err());
    }

    #[test]
    fn loaded_panel_generates_imgui_draw_data_without_a_game() {
        let _context = super::super::IMGUI_TEST_CONTEXT.lock().unwrap();
        let mut ctx = hudhook::imgui::Context::create();
        ctx.set_ini_filename(None);
        ctx.set_log_filename(None);
        ctx.io_mut().display_size = [1024.0, 768.0];
        ctx.io_mut().delta_time = 1.0 / 60.0;
        ctx.fonts().build_rgba32_texture();
        let mut panel = Panel {
            open: true,
            snapshot: Some(parse_snapshot(STATE).unwrap()),
            next_poll: Some(Instant::now()),
            ..Panel::default()
        };
        panel.draw(ctx.frame());
        assert!(ctx.render().total_vtx_count > 0);
        assert!(panel.request.is_none());
    }

    #[test]
    fn fetch_is_read_only_and_clear_posts_to_companion() {
        let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let addr = listener.local_addr().unwrap();
        let mock = std::thread::spawn(move || {
            for post in [false, true] {
                let (stream, _) = listener.accept().unwrap();
                let mut reader = BufReader::new(stream);
                let mut headers = String::new();
                loop {
                    let mut line = String::new();
                    assert_ne!(reader.read_line(&mut line).unwrap(), 0);
                    if line == "\r\n" { break; }
                    headers.push_str(&line);
                }
                if post {
                    assert!(headers.starts_with("POST /hero-builder/draft HTTP/1.0\r\n"));
                    assert!(headers.contains("X-NR-Hero-Builder: 4\r\n"));
                    let length: usize = headers.lines().find_map(|l| l.strip_prefix("Content-Length: "))
                        .unwrap().parse().unwrap();
                    let mut body = vec![0; length];
                    reader.read_exact(&mut body).unwrap();
                    assert_eq!(body, b"scope=team%20A%261&revision=7&part=skill&donor=");
                } else {
                    assert!(headers.starts_with("GET /hero-builder/state HTTP/1.0\r\n"));
                }
                write!(reader.get_mut(), "HTTP/1.0 200 OK\r\nContent-Length: {}\r\n\r\n{STATE}", STATE.len()).unwrap();
            }
        });
        let Snapshot::Ready(view) = exchange(addr, None).unwrap() else { panic!() };
        assert!(exchange(addr, Some(edit_donor(&view, &view.slots[1], ""))).is_ok());
        mock.join().unwrap();
    }
}
