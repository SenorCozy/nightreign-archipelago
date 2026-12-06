//! In-game overlay: a small Dear ImGui window drawn through hudhook's DirectX 12 present hook.
//!
//! The Python AP client pushes lines over the local HTTP API (`/overlay?text=...&kind=...`, `/overlay?status=...`);
//! this module only draws them. Toggle with the overlay key (default F8). Disabled entirely with `overlay = 0` in
//! nr_ap_client.ini, in which case no hook is installed at all.
//!
//! ImGui's own settings/log files are switched OFF (it would otherwise write imgui.ini into the working directory,
//! which for the game process is the game folder).
use std::collections::VecDeque;
use std::time::{Duration, Instant};
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, AtomicI32, AtomicU32, Ordering};

use hudhook::hooks::dx12::ImguiDx12Hooks;
use hudhook::imgui::{self, Condition};
use hudhook::windows::Win32::Foundation::HINSTANCE;
use hudhook::{Hudhook, ImguiRenderLoop, RenderContext};

#[path = "hero_panel.rs"]
mod hero_panel;

// Dear ImGui permits one active context per process, including parallel rendering tests.
#[cfg(test)]
static IMGUI_TEST_CONTEXT: Mutex<()> = Mutex::new(());

pub struct Line {
    pub text: String,
    pub kind: String, // "item" (we received), "found" (we sent), "hint", "goal", "info"
    pub at: std::time::Instant,
}

pub struct State {
    pub lines: VecDeque<Line>,
    pub status: String,
    pub progress: String,
    pub merchant_checks: String,
    pub result_history: String,
}

pub static STATE: Mutex<State> = Mutex::new(State { lines: VecDeque::new(), status: String::new(), progress: String::new(), merchant_checks: String::new(), result_history: String::new() });
/// When the AP client last polled flags (ms since UNIX epoch; 0 = never). Its status line ("Connected") is only
/// sent on changes, so without this the header kept saying "Connected" after the client was closed (live
/// 2026-11-23).
pub static CLIENT_SEEN_MS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

pub fn now_ms() -> u64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_millis() as u64).unwrap_or(0)
}

pub static VISIBLE: AtomicBool = AtomicBool::new(true);
pub static ACTIVE: AtomicBool = AtomicBool::new(false);
static KEY: AtomicI32 = AtomicI32::new(0x77); // VK_F8
static SCALE_X100: AtomicU32 = AtomicU32::new(130);

/// Display settings: from nr_ap_client.ini at start (overlay_alpha, overlay_x, overlay_y, overlay_width,
/// overlay_lines, overlay_fade, overlay_progress), changeable live via /overlay?alpha=&x=&y=&width=&lines=&fade=&progress=.
pub static ALPHA_X100: AtomicU32 = AtomicU32::new(55);
pub static POS_X: AtomicI32 = AtomicI32::new(12);
pub static POS_Y: AtomicI32 = AtomicI32::new(12);
pub static WIDTH: AtomicU32 = AtomicU32::new(560);
/// Bumped when x/y/width change (ini or /overlay): the next frame moves/sizes the window there once; otherwise
/// the player can drag and resize it freely (live 2026-11-22: "I can't resize the overlay").
pub static LAYOUT_GEN: AtomicU32 = AtomicU32::new(1);
/// Window rectangles (x, y, w, h) saved in overlay_layout.txt next to the DLL and restored on the next start
/// (user request 2026-11-22). SAVED_* = loaded at start (applied once), CUR_* = live, written back by lib.rs.
pub static SAVED_MAIN: std::sync::Mutex<Option<[f32; 4]>> = std::sync::Mutex::new(None);
pub static SAVED_MAP: std::sync::Mutex<Option<[f32; 4]>> = std::sync::Mutex::new(None);
pub static CUR_MAIN: std::sync::Mutex<Option<[f32; 4]>> = std::sync::Mutex::new(None);
pub static CUR_MAP: std::sync::Mutex<Option<[f32; 4]>> = std::sync::Mutex::new(None);
static MAP_APPLIED: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
pub static MAX_LINES: AtomicU32 = AtomicU32::new(10);
pub static FADE_S: AtomicU32 = AtomicU32::new(0); // 0 = messages never fade
pub static SHOW_PROGRESS: AtomicBool = AtomicBool::new(true);
// In-overlay options window (user request 2026-11-23): toggled by overlay_options_key (default F5) or the "Options"
// button in either window's menu; every change is saved to overlay_layout.txt ("opt <name> <value>") by lib.rs.
pub static OPTIONS_OPEN: AtomicBool = AtomicBool::new(false);
pub static LEGEND_ON: AtomicBool = AtomicBool::new(false); // legend under the map at any detail level
static MARKER_HOVER: AtomicBool = AtomicBool::new(true);
static OPTIONS_KEY: AtomicI32 = AtomicI32::new(0x74); // VK_F5
static SCALE_DIRTY: AtomicBool = AtomicBool::new(false);
pub fn set_options_key(k: i32) {
    if k > 0 {
        OPTIONS_KEY.store(k, Ordering::Relaxed);
    }
}
pub fn set_scale(pct: u32) {
    SCALE_X100.store(pct.clamp(60, 250), Ordering::Relaxed);
    SCALE_DIRTY.store(true, Ordering::Relaxed);
}

/// The options as "opt name value" lines (saved next to the window layout).
pub fn options_text() -> String {
    let b = |v: bool| if v { 1 } else { 0 };
    format!("opt visible {}
opt alpha {}
opt lines {}
opt fade {}
opt progress {}
opt scale {}
opt map {}
             opt map_alpha {}
opt detail {}
opt zoom {}
opt legend {}
opt marker_hover {}
",
            b(VISIBLE.load(Ordering::Relaxed)), ALPHA_X100.load(Ordering::Relaxed), MAX_LINES.load(Ordering::Relaxed),
            FADE_S.load(Ordering::Relaxed), b(SHOW_PROGRESS.load(Ordering::Relaxed)), SCALE_X100.load(Ordering::Relaxed),
            b(MINIMAP_ON.load(Ordering::Relaxed)), MAP_ALPHA_X100.load(Ordering::Relaxed),
            MINIMAP_DETAIL.load(Ordering::Relaxed), MINIMAP_ZOOM.load(Ordering::Relaxed), b(LEGEND_ON.load(Ordering::Relaxed)),
            b(MARKER_HOVER.load(Ordering::Relaxed)))
}

/// Apply one saved option (last session's choices win over nr_ap_client.ini).
pub fn apply_option(name: &str, v: u32) {
    match name {
        "visible" => VISIBLE.store(v != 0, Ordering::Relaxed),
        "alpha" => ALPHA_X100.store(v.min(100), Ordering::Relaxed),
        "lines" => MAX_LINES.store(v.clamp(1, 50), Ordering::Relaxed),
        "fade" => FADE_S.store(v.min(600), Ordering::Relaxed),
        "progress" => SHOW_PROGRESS.store(v != 0, Ordering::Relaxed),
        "scale" => set_scale(v),
        "map" => MINIMAP_ON.store(v != 0, Ordering::Relaxed),
        "map_alpha" => MAP_ALPHA_X100.store(v.min(100), Ordering::Relaxed),
        "detail" => MINIMAP_DETAIL.store(v.min(4), Ordering::Relaxed),
        "legend" => LEGEND_ON.store(v != 0, Ordering::Relaxed),
        "marker_hover" => MARKER_HOVER.store(v != 0, Ordering::Relaxed),
        "zoom" => MINIMAP_ZOOM.store(match v { 2 | 4 | 8 => v, _ => 1 }, Ordering::Relaxed),
        _ => {}
    }
}

const FADE_LABEL: &str = "Fade after (s, 0 = never)";
const DETAIL_LEVELS: [&str; 5] = ["0: nothing", "1: open checks", "2: + bosses", "3: everything", "4: everything + legend"];

fn options_slider_label(ui: &imgui::Ui, label: &str, track: f32) -> String {
    let available = ui.content_region_avail()[0];
    let gap = ui.clone_style().item_inner_spacing[0];
    if track + gap + ui.calc_text_size(label)[0] <= available {
        ui.set_next_item_width(track);
        label.to_owned()
    } else {
        ui.text_wrapped(label);
        ui.set_next_item_width(available.max(1.0));
        format!("##{label}")
    }
}

fn slider_u32(ui: &imgui::Ui, label: &str, a: &AtomicU32, min: u32, max: u32, track: f32) {
    let mut v = a.load(Ordering::Relaxed).clamp(min, max) as i32;
    if ui.slider(options_slider_label(ui, label, track), min as i32, max as i32, &mut v) {
        a.store(v as u32, Ordering::Relaxed);
    }
}

fn checkbox_atomic(ui: &imgui::Ui, label: &str, a: &AtomicBool) {
    let mut v = a.load(Ordering::Relaxed);
    if ui.checkbox(label, &mut v) {
        a.store(v, Ordering::Relaxed);
    }
}

fn draw_options(ui: &imgui::Ui, hero: &mut hero_panel::Panel) {
    let mut open = true;
    let disp = ui.io().display_size;
    let style = ui.clone_style();
    let track = ui.calc_text_size(DETAIL_LEVELS[4])[0] + 2.0 * style.frame_padding[0];
    let width = track + style.item_inner_spacing[0] + ui.calc_text_size(FADE_LABEL)[0]
        + 2.0 * style.window_padding[0] + style.scrollbar_size + 2.0;
    let max_width = (disp[0] - 2.0 * style.display_safe_area_padding[0]).max(1.0);
    let max_height = (disp[1] - 2.0 * style.display_safe_area_padding[1]).max(1.0);
    let fit = width.ceil().min(max_width);
    ui.window("Archipelago overlay options###nrapopts")
        .position([disp[0] * 0.5, disp[1] * 0.5], Condition::FirstUseEver)
        .position_pivot([0.5, 0.5])
        .size([fit, 0.0], Condition::FirstUseEver)
        .size_constraints([fit, 0.0], [max_width, max_height])
        .bg_alpha(0.92)
        .opened(&mut open)
        .collapsible(false)
        .build(|| {
            if ui.button("Hero Builder") {
                hero.open();
            }
            if ui.button("Relic Builder") {
                if let Some(windows) = std::env::var_os("SystemRoot") {
                    let explorer = std::path::PathBuf::from(windows).join("explorer.exe");
                    if let Err(error) = std::process::Command::new(explorer)
                        .arg("http://127.0.0.1:38302/relics")
                        .spawn()
                    {
                        tracing::warn!("Could not open the Relic Builder: {error}");
                    }
                }
            }
            if ui.is_item_hovered() {
                ui.tooltip_text("Open the local Relic Builder in your browser");
            }
            {
                let st = STATE.lock().unwrap();
                if !st.result_history.is_empty() && ui.collapsing_header("Result History", imgui::TreeNodeFlags::empty()) {
                    for row in st.result_history.lines() {
                        let mut fields = row.splitn(3, '\t');
                        if let (Some(serial), Some(title), Some(detail)) = (fields.next(), fields.next(), fields.next()) {
                            if ui.collapsing_header(format!("{title}###native-result-{serial}"), imgui::TreeNodeFlags::empty()) {
                                ui.text_wrapped(detail);
                            }
                        }
                    }
                }
                if !st.merchant_checks.is_empty() && ui.collapsing_header("Merchant purchases", imgui::TreeNodeFlags::empty()) {
                    for line in st.merchant_checks.lines() {
                        ui.text_wrapped(line);
                    }
                }
            }
            ui.separator();
            ui.text_colored([0.86, 0.74, 0.46, 1.0], "Message log");
            checkbox_atomic(ui, "Show the log (F8)", &VISIBLE);
            slider_u32(ui, "Log opacity %", &ALPHA_X100, 0, 100, track);
            slider_u32(ui, "Lines shown", &MAX_LINES, 1, 50, track);
            slider_u32(ui, FADE_LABEL, &FADE_S, 0, 120, track);
            checkbox_atomic(ui, "Show the progress line", &SHOW_PROGRESS);
            let mut sc = SCALE_X100.load(Ordering::Relaxed) as i32;
            if ui.slider(options_slider_label(ui, "Text size %", track), 60, 250, &mut sc) {
                set_scale(sc as u32);
            }
            ui.separator();
            ui.text_colored([0.86, 0.74, 0.46, 1.0], "Expedition map");
            checkbox_atomic(ui, "Show the map (F7)", &MINIMAP_ON);
            checkbox_atomic(ui, "Show the legend", &LEGEND_ON);
            ui.text_wrapped("The legend lists only icons revealed on your map.");
            checkbox_atomic(ui, "Show marker details on hover", &MARKER_HOVER);
            slider_u32(ui, "Map opacity %", &MAP_ALPHA_X100, 0, 100, track);
            let mut d = MINIMAP_DETAIL.load(Ordering::Relaxed).min(4) as i32;
            if ui.slider_config(options_slider_label(ui, "Map detail", track), 0, 4)
                .display_format(DETAIL_LEVELS[d as usize]).build(&mut d) {
                MINIMAP_DETAIL.store(d as u32, Ordering::Relaxed);
            }
            let z = MINIMAP_ZOOM.load(Ordering::Relaxed);
            ui.text("Zoom (F6)");
            for zz in [1u32, 2, 4, 8].iter() {
                let next_width = ui.frame_height() + ui.calc_text_size("8x")[0] + style.item_inner_spacing[0];
                if ui.item_rect_max()[0] + style.item_spacing[0] + next_width
                    < ui.window_pos()[0] + ui.window_content_region_max()[0] {
                    ui.same_line();
                }
                if ui.radio_button_bool(format!("{zz}x"), z == *zz) {
                    MINIMAP_ZOOM.store(*zz, Ordering::Relaxed);
                }
            }
            ui.separator();
            if ui.button("Reset window layout") {
                *SAVED_MAIN.lock().unwrap() = None;
                *SAVED_MAP.lock().unwrap() = None;
                *CUR_MAIN.lock().unwrap() = None;
                *CUR_MAP.lock().unwrap() = None;
                MAP_APPLIED.store(false, Ordering::Relaxed);
                LAYOUT_GEN.fetch_add(1, Ordering::Relaxed);
            }
            ui.same_line();
            if ui.button("Close") {
                OPTIONS_OPEN.store(false, Ordering::Relaxed);
            }
            let _wrap = ui.push_text_wrap_pos();
            ui.text_disabled("Changes save automatically. Open the game menu (Esc) to use the mouse.");
        });
    if !open {
        OPTIONS_OPEN.store(false, Ordering::Relaxed);
    }
}

/// Mini-map: the AP client sends this run's POIs (`/overlay?markers=x,z,k;...&bounds=x0,x1,z0,z1`, k = c check,
/// d done, b boss, p other); the player dot comes from the DLL's last open-world position. Toggle: overlay_minimap
/// in the ini, /overlay?minimap=0|1, or the minimap key (default F7). North is up, like the map page.
pub struct MiniMap {
    pub markers: Vec<MapMarker>,
    pub bounds: [f32; 4],
}
pub static MINIMAP: Mutex<MiniMap> = Mutex::new(MiniMap { markers: Vec::new(), bounds: [0.0; 4] });
/// Bumped whenever the companion pushes new markers; part of the cached layout's key.
pub static MARKER_GEN: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

// Render-thread caches (perf audit 2026-11-26): the marker layout is O(n^2) and only changes when the markers,
// view or size change; the player position costs ~10 memory reads plus two tracker locks, so it is sampled at
// 10 Hz (the 250 ms poll thread still drives the tracker on its own).
std::thread_local! {
    static LAYOUT_CACHE: std::cell::RefCell<(Option<[u64; 9]>, Vec<PlacedMarker>)> =
        const { std::cell::RefCell::new((None, Vec::new())) };
    static PLAYER_CACHE: std::cell::Cell<Option<(Instant, crate::MapPlayer)>> = const { std::cell::Cell::new(None) };
}
const PLAYER_SAMPLE: Duration = Duration::from_millis(100);

fn sampled_player() -> crate::MapPlayer {
    let now = Instant::now();
    PLAYER_CACHE.with(|c| match c.get() {
        Some((at, p)) if now.duration_since(at) < PLAYER_SAMPLE => p,
        _ => {
            let p = crate::minimap_player();
            c.set(Some((now, p)));
            p
        }
    })
}
pub static MINIMAP_ON: AtomicBool = AtomicBool::new(true);
pub static MINIMAP_SIZE: AtomicU32 = AtomicU32::new(260);
static MINIMAP_KEY: AtomicI32 = AtomicI32::new(0x76); // VK_F7

pub fn set_minimap_key(k: i32) {
    MINIMAP_KEY.store(k, Ordering::Relaxed);
}

#[derive(Debug)]
pub struct MapMarker {
    x: f32,
    z: f32,
    status: u8,
    kind: u8,
    label: String,
}

#[derive(Clone, Copy, Debug)]
struct PlacedMarker {
    center: [f32; 2],
    index: usize,
}

/// The optional fifth column is an escaped label already filtered to the user's map information level.
pub fn parse_markers(s: &str) -> Vec<MapMarker> {
    s.split(';').filter_map(|m| {
        let mut fields = m.splitn(5, ',');
        let x: f32 = fields.next()?.parse().ok()?;
        let z: f32 = fields.next()?.parse().ok()?;
        if !x.is_finite() || !z.is_finite() {
            return None;
        }
        let status = *fields.next()?.as_bytes().first()?;
        let kind = fields.next().and_then(|s| s.as_bytes().first().copied()).unwrap_or(b'.');
        let label = pct_decode(fields.next().unwrap_or("")).replace('\0', "");
        Some(MapMarker { x, z, status, kind, label })
    }).collect()
}

pub fn push(text: String, kind: String) {
    let mut st = STATE.lock().unwrap();
    st.lines.push_back(Line { text, kind, at: std::time::Instant::now() });
    let max = MAX_LINES.load(Ordering::Relaxed).clamp(1, 50) as usize;
    while st.lines.len() > max {
        st.lines.pop_front();
    }
}

#[link(name = "user32")]
unsafe extern "system" {
    fn GetAsyncKeyState(vk: i32) -> i16;
}

struct Overlay {
    hero: hero_panel::Panel,
    key_was_down: bool,
    map_key_was_down: bool,
    zoom_key_was_down: bool,
    opts_key_was_down: bool,
    layout_gen: u32,
    main_applied: bool,
    position_feedback: PositionFeedback,
}

static LAST_FRAME: std::sync::atomic::AtomicI32 = std::sync::atomic::AtomicI32::new(-1);

impl Overlay {
    /// Next frame: draw the windows at their last known position/size (this session's, else last session's).
    fn reapply_layout(&mut self) {
        if let Some(r) = *CUR_MAP.lock().unwrap() {
            *SAVED_MAP.lock().unwrap() = Some(r);
        }
        MAP_APPLIED.store(false, Ordering::Relaxed);
        if let Some(r) = *CUR_MAIN.lock().unwrap() {
            *SAVED_MAIN.lock().unwrap() = Some(r);
        }
        self.main_applied = false;
    }
}

impl ImguiRenderLoop for Overlay {
    fn initialize<'a>(&'a mut self, ctx: &mut imgui::Context, _render_context: &'a mut dyn RenderContext) {
        ctx.set_ini_filename(None); // never write imgui.ini (the game folder is the working directory)
        ctx.set_log_filename(None);
        ctx.io_mut().font_global_scale = SCALE_X100.load(Ordering::Relaxed) as f32 / 100.0;
        let style = ctx.style_mut();
        use imgui::StyleColor::*;
        style.window_rounding = 4.0;
        style.window_border_size = 1.0;
        style.window_padding = [8.0, 6.0];
        style.colors[WindowBg as usize] = [0.042, 0.055, 0.082, 1.0];
        style.colors[TitleBg as usize] = [0.085, 0.104, 0.14, 0.92];
        style.colors[TitleBgActive as usize] = [0.14, 0.16, 0.20, 0.96];
        style.colors[TitleBgCollapsed as usize] = [0.085, 0.104, 0.14, 0.82];
        style.colors[Text as usize] = [0.94, 0.91, 0.83, 1.0];
        style.colors[Border as usize] = [0.70, 0.60, 0.40, 0.75];
        style.colors[Separator as usize] = [0.63, 0.55, 0.39, 0.65];
        ACTIVE.store(true, Ordering::SeqCst);
        self.reapply_layout();
        crate::log("overlay: ImGui initialized (first frame reached our renderer)");
    }

    fn render(&mut self, ui: &mut imgui::Ui) {
        // A fresh ImGui context (frame counter restarted) forgets dragged/resized windows, so the minimap jumped
        // back to its first-launch spot after a while (live 2026-11-22). Put both windows back where they were.
        let fc = ui.frame_count();
        if fc < LAST_FRAME.swap(fc, Ordering::Relaxed) {
            crate::log("overlay: ImGui context restarted; restoring window positions");
            self.reapply_layout();
        }
        let mk = unsafe { GetAsyncKeyState(MINIMAP_KEY.load(Ordering::Relaxed)) } as u16 & 0x8000 != 0;
        if mk && !self.map_key_was_down {
            MINIMAP_ON.fetch_xor(true, Ordering::SeqCst);
        }
        self.map_key_was_down = mk;
        let zk = unsafe { GetAsyncKeyState(MINIMAP_ZOOM_KEY.load(Ordering::Relaxed)) } as u16 & 0x8000 != 0;
        if zk && !self.zoom_key_was_down {
            let z = MINIMAP_ZOOM.load(Ordering::Relaxed);
            MINIMAP_ZOOM.store(match z { 1 => 2, 2 => 4, _ => 1 }, Ordering::Relaxed);
        }
        self.zoom_key_was_down = zk;
        let ok = unsafe { GetAsyncKeyState(OPTIONS_KEY.load(Ordering::Relaxed)) } as u16 & 0x8000 != 0;
        if ok && !self.opts_key_was_down {
            OPTIONS_OPEN.fetch_xor(true, Ordering::SeqCst);
        }
        self.opts_key_was_down = ok;
        if SCALE_DIRTY.swap(false, Ordering::Relaxed) {
            // font scale lives in ImGuiIO; imgui-rs only exposes it mutably at init, so set it through the C API
            unsafe { (*imgui::sys::igGetIO()).FontGlobalScale = SCALE_X100.load(Ordering::Relaxed) as f32 / 100.0 };
        }
        if VISIBLE.load(Ordering::SeqCst) && MINIMAP_ON.load(Ordering::SeqCst) {
            draw_minimap(ui, &mut self.position_feedback);
        } else {
            self.position_feedback = PositionFeedback::default();
        }
        if OPTIONS_OPEN.load(Ordering::SeqCst) {
            draw_options(ui, &mut self.hero);
        }
        self.hero.draw(ui);
        let n = RENDER_CALLS.fetch_add(1, Ordering::Relaxed);
        if n == 0 || n == 600 {
            crate::log(&format!("overlay: render call #{n}"));
        }
        let down = unsafe { GetAsyncKeyState(KEY.load(Ordering::Relaxed)) } as u16 & 0x8000 != 0;
        if down && !self.key_was_down {
            VISIBLE.fetch_xor(true, Ordering::SeqCst);
        }
        self.key_was_down = down;
        if !VISIBLE.load(Ordering::SeqCst) {
            return;
        }
        let st = STATE.lock().unwrap();
        let seen = CLIENT_SEEN_MS.load(Ordering::Relaxed);
        let gone = seen != 0 && now_ms().saturating_sub(seen) > 15_000;
        let status = if gone {
            "AP client offline"
        } else if st.status.is_empty() {
            "waiting for the AP client"
        } else {
            st.status.as_str()
        };
        let title = format!("Archipelago  /  {status}###nrap");
        let fade = FADE_S.load(Ordering::Relaxed);
        let max = MAX_LINES.load(Ordering::Relaxed).clamp(1, 50) as usize;
        let shown: Vec<&Line> = st.lines.iter().rev().take(max)
            .filter(|l| fade == 0 || l.at.elapsed().as_secs() < fade as u64).collect();
        let show_progress = SHOW_PROGRESS.load(Ordering::Relaxed) && !st.progress.is_empty();
        let rows = shown.len() as f32 + if show_progress { 2.5 } else { 0.0 };
        let line_h = ui.text_line_height_with_spacing();
        let height = 30.0 + rows.max(1.0) * line_h;
        let lgen = LAYOUT_GEN.load(Ordering::Relaxed);
        let mut cond = if lgen != self.layout_gen { Condition::Always } else { Condition::Never };
        self.layout_gen = lgen;
        let mut pos = [POS_X.load(Ordering::Relaxed) as f32, POS_Y.load(Ordering::Relaxed) as f32];
        let mut size = [WIDTH.load(Ordering::Relaxed).clamp(200, 2000) as f32, height];
        if !self.main_applied {
            self.main_applied = true;
            if let Some([x, y, w, h]) = *SAVED_MAIN.lock().unwrap() {
                // last session's position/size win over the ini on the first frame
                (pos, size, cond) = ([x, y], [w, h], Condition::Always);
            }
        }
        ui.window(title)
            .position(pos, cond)
            .size(size, cond)
            .size_constraints([200.0, 60.0], [2400.0, 1400.0])
            .bg_alpha(ALPHA_X100.load(Ordering::Relaxed).min(100) as f32 / 100.0)
            .collapsible(true)
            .build(|| {
                let (p, s) = (ui.window_pos(), ui.window_size());
                *CUR_MAIN.lock().unwrap() = Some([p[0], p[1], s[0], s[1]]);
                if ui.is_window_hovered_with_flags(imgui::WindowHoveredFlags::CHILD_WINDOWS)
                    && ui.is_mouse_clicked(imgui::MouseButton::Right) {
                    OPTIONS_OPEN.fetch_xor(true, Ordering::SeqCst); // right-click either window: options
                }
                // 0.0.122 (JP): the progress line stays pinned at the top; only the messages below it scroll.
                if show_progress {
                    let _wrap = ui.push_text_wrap_pos();
                    ui.text_colored([0.84, 0.81, 0.72, 1.0], &st.progress);
                    ui.separator();
                }
                ui.child_window("##nrap_lines").build(|| {
                    // stay pinned to the newest line unless the player scrolled up (user request 2026-11-22)
                    let stick = ui.scroll_y() >= ui.scroll_max_y() - 2.0;
                    for line in shown.iter().rev() {
                        let color = match line.kind.as_str() {
                            "item" => [0.45, 0.85, 0.50, 1.0],  // received
                            "found" => [0.95, 0.80, 0.35, 1.0], // our check sent
                            "hint" => [0.55, 0.70, 1.00, 1.0],
                            "goal" => [1.00, 0.55, 0.85, 1.0],
                            _ => [0.90, 0.90, 0.90, 1.0],
                        };
                        let _wrap = ui.push_text_wrap_pos();
                        ui.text_colored(color, &line.text);
                    }
                    if stick {
                        ui.set_scroll_here_y_with_ratio(1.0);
                    }
                });
            });
    }
}

/// Repeated hudhook lines are logged once, then at most once per `HUDHOOK_LOG_EVERY` with a count of the copies
/// held back. A minimised (0x0) game window made hudhook log "Insufficient display size: 0x0" and "Render error"
/// on every frame: about 4,500 lines in 2 minutes on the fresh PC (2026-11-28).
const HUDHOOK_LOG_EVERY: Duration = Duration::from_secs(30);

struct LogThrottle {
    /// line -> (when it was last written, copies held back since then)
    seen: std::collections::HashMap<String, (Instant, u64)>,
}

impl LogThrottle {
    fn new() -> Self {
        LogThrottle { seen: std::collections::HashMap::new() }
    }

    /// The text to write for `line` at `now`, or None to hold it back.
    fn admit(&mut self, line: &str, now: Instant) -> Option<String> {
        if let Some((last, held)) = self.seen.get_mut(line) {
            if now.duration_since(*last) < HUDHOOK_LOG_EVERY {
                *held += 1;
                return None;
            }
            let out = if *held > 0 {
                format!("{line} (repeated; {held} more in the last {}s not logged)",
                        now.duration_since(*last).as_secs())
            } else {
                line.to_string()
            };
            *last = now;
            *held = 0;
            return Some(out);
        }
        if self.seen.len() >= 256 {
            self.seen.clear(); // distinct lines (addresses, sizes) must not grow without bound
        }
        self.seen.insert(line.to_string(), (now, 0));
        Some(line.to_string())
    }
}

static HUDHOOK_LOG: Mutex<Option<LogThrottle>> = Mutex::new(None);

/// Minimal tracing subscriber: hudhook reports hook setup / render failures through `tracing`; forward them
/// (and its warnings) into nr_ap_client.log so overlay problems are visible. Debug/trace levels are skipped.
struct LogSubscriber;

struct FieldText(String);
impl tracing::field::Visit for FieldText {
    fn record_debug(&mut self, field: &tracing::field::Field, value: &dyn std::fmt::Debug) {
        use std::fmt::Write;
        let _ = write!(self.0, " {}={:?}", field.name(), value);
    }
}

impl tracing::Subscriber for LogSubscriber {
    fn enabled(&self, m: &tracing::Metadata<'_>) -> bool {
        *m.level() <= tracing::Level::INFO
    }
    fn new_span(&self, _: &tracing::span::Attributes<'_>) -> tracing::span::Id {
        tracing::span::Id::from_u64(1)
    }
    fn record(&self, _: &tracing::span::Id, _: &tracing::span::Record<'_>) {}
    fn record_follows_from(&self, _: &tracing::span::Id, _: &tracing::span::Id) {}
    fn event(&self, e: &tracing::Event<'_>) {
        let mut t = FieldText(String::new());
        e.record(&mut t);
        let line = format!("hudhook {} {}:{}", e.metadata().level(), e.metadata().target(), t.0);
        let admitted = match HUDHOOK_LOG.lock() {
            Ok(mut g) => g.get_or_insert_with(LogThrottle::new).admit(&line, Instant::now()),
            Err(_) => Some(line),
        };
        if let Some(text) = admitted {
            crate::log(&text);
        }
    }
    fn enter(&self, _: &tracing::span::Id) {}
    fn exit(&self, _: &tracing::span::Id) {}
}

static RENDER_CALLS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

/// Detail of the mini-map (the player's viewing preference; the seed's map_info_level still decides what the AP
/// client sends at all): 0 = only you, 1 = + spots with an open check, 2 = + bosses, 3 = every POI (default),
/// 4 = every POI + a legend. ini overlay_minimap_detail, /overlay?mapdetail=N.
pub static MINIMAP_DETAIL: AtomicU32 = AtomicU32::new(3);
/// Map window background opacity in percent (ini overlay_minimap_alpha, /overlay?mapalpha=0.3); the log window has its own (alpha).
pub static MAP_ALPHA_X100: AtomicU32 = AtomicU32::new(55);
/// Zoom: 1 = the whole map; 2 / 4 = follow the player, showing 1/2 or 1/4 of the map. ini overlay_minimap_zoom,
/// /overlay?mapzoom=N, or the zoom key (default F6) cycles 1 -> 2 -> 4 -> 1.
pub static MINIMAP_ZOOM: AtomicU32 = AtomicU32::new(1);
static MINIMAP_ZOOM_KEY: AtomicI32 = AtomicI32::new(0x75); // VK_F6

pub fn set_minimap_zoom_key(k: i32) {
    MINIMAP_ZOOM_KEY.store(k, Ordering::Relaxed);
}

/// Status colours: c open check (gold), d done (green), b boss without a check (blue), p other (grey).
fn status_colour(k: u8) -> [f32; 4] {
    match k {
        b'c' => [1.0, 0.81, 0.36, 1.0],
        b'u' => [0.78, 0.60, 0.94, 1.0],
        b'd' => [0.54, 0.81, 0.60, 1.0],
        b'b' => [0.58, 0.76, 1.0, 1.0],
        _ => [0.73, 0.74, 0.78, 1.0],
    }
}

/// POI type codes (from the AP client): C church, K castle, F fort, R ruins, G great church, E Evergaol, B field /
/// basement boss, M camp, S Sorcerer's Rise, T township (merchant), N night boss, H night horde, V event, D DLC POI,
/// $ Scale-Bearing Merchant, X formidable (red) field boss, Q replaced church (no flask), anything else = a plain dot.
/// This is also the map legend. Both views use the same glyph and status ink.
pub const LEGEND: [(u8, &str); 24] = [
    (b'C', "Church"), (b'Q', "Church, no flask"), (b'G', "Great church"), (b'K', "Castle"),
    (b'F', "Fort"), (b'R', "Ruins"), (b'M', "Camp"), (b'S', "Sorcerer's Rise"),
    (b'T', "Wandering merchant"), (b'E', "Evergaol"), (b'$', "Merchant"), (b'B', "Field boss"),
    (b'P', "Castle rooftop"), (b'L', "Castle basement"), (b'?', "Possibly formidable"),
    (b'X', "Formidable boss"), (b'N', "Night boss"), (b'H', "Night horde"), (b'V', "Event"), (b'D', "DLC spot"),
    (b'A', "Site of Grace"), (b'Y', "Spectral hawk tree"), (b'U', "Spiritstream"), (b'I', "Tunnel"),
];

const INK: [f32; 4] = [0.045, 0.052, 0.070, 1.0];
const VERMILION: [f32; 4] = [0.99, 0.32, 0.26, 1.0];

// Draw in a 12-unit square. The backing stroke goes under all pieces of the silhouette,
// so overlaps (e.g. the teeth of a battlement) don't acquire seams.
#[derive(Clone, Copy)]
enum Piece {
    Rect(i8, i8, i8, i8),
    Tri(i8, i8, i8, i8, i8, i8),
    Disc(i8, i8, i8),
    Cut(i8, i8, i8, i8),
}

fn glyph(code: u8) -> &'static [Piece] {
    use Piece::*;
    match code {
        b'C' | b'Q' => &[Rect(-2,-6,2,6), Rect(-5,-3,5,0)], // wayside cross
        b'G' => &[Tri(-6,0,-3,-6,0,0), Tri(0,0,3,-6,6,0), Rect(-5,0,5,5), Cut(0,2,0,5)],
        b'K' => &[Rect(-6,-2,6,5), Rect(-6,-5,-3,0), Rect(-1,-5,1,0), Rect(3,-5,6,0), Cut(0,2,0,5)],
        b'F' => &[Rect(-5,-5,5,0), Tri(-5,0,5,0,0,6)], // heater shield
        b'R' => &[Rect(-6,-5,0,-3), Rect(-5,-3,-2,4), Rect(2,0,5,4), Rect(-6,4,6,6)],
        b'M' => &[Tri(0,-6,6,5,-6,5), Cut(0,1,0,5)], // tent
        b'S' => &[Tri(0,-6,4,-1,-4,-1), Rect(-2,-1,2,4), Rect(-4,4,4,6)],
        b'T' => &[Tri(-1,-5,6,0,-6,0), Rect(-4,0,4,5), Cut(1,2,1,5)],
        b'E' => &[Disc(0,0,6), Cut(-2,-3,-2,3), Cut(2,-3,2,3)], // barred seal
        b'$' => &[Tri(-3,-6,3,-6,0,-2), Disc(0,2,4), Rect(-3,-2,3,0)],
        b'B' => &[Tri(-5,-5,-1,-2,-4,2), Tri(5,-5,4,2,1,-2), Disc(0,0,4), Rect(-2,1,2,5), Cut(-1,0,1,0)],
        b'P' => &[Tri(0,-6,6,0,-6,0), Rect(-4,0,4,4), Cut(-2,2,2,2)],
        b'L' => &[Rect(-5,-5,5,-2), Rect(-3,-1,3,1), Tri(-4,1,4,1,0,6)],
        b'?' => &[Rect(-3,-5,3,-3), Rect(2,-3,4,0), Rect(-1,0,3,2), Disc(0,5,1)],
        b'X' => &[Tri(-6,-6,-1,-2,-4,2), Tri(6,-6,4,2,1,-2), Tri(0,-6,2,-1,-2,-1),
                  Disc(0,0,4), Rect(-2,1,2,5), Cut(-1,0,1,0)],
        b'N' => &[Tri(0,-6,2,0,-2,0), Rect(-1,0,1,6), Rect(-5,1,5,3)], // sword
        b'H' => &[Tri(-6,-5,-2,-3,-2,4), Tri(-2,-6,2,-4,1,6), Tri(3,-5,6,-4,4,4)], // three claws
        b'V' => &[Tri(1,-6,0,1,-5,1), Tri(-1,6,0,-1,5,-1)], // lightning
        b'D' => &[Tri(0,-6,5,-1,0,6), Tri(0,-6,0,6,-5,-1), Cut(-2,-1,0,-4)],
        b'A' => &[Tri(2,-6,1,2,-3,3), Rect(-5,4,4,5)], // grace flame over a low base
        b'Y' => &[Rect(-1,-1,1,5), Tri(-5,-5,0,-1,-2,1), Tri(5,-5,2,1,0,-1), Tri(-3,5,0,3,3,5)],
        b'U' => &[Tri(0,-6,4,-1,-4,-1), Rect(-1,-1,1,2), Rect(-4,4,3,5)], // ascending current
        b'I' => &[Disc(0,0,5), Rect(-5,0,5,4), Cut(0,-1,0,4)], // tunnel mouth
        _ => &[Disc(0,0,3)],
    }
}

fn draw_icon(dl: &imgui::DrawListMut, p: [f32; 2], r: f32, kind: u8, col: [f32; 4]) {
    use Piece::*;
    let unit = r / 6.0;
    let at = |x: i8, y: i8| [p[0] + f32::from(x)*unit, p[1] + f32::from(y)*unit];
    let rim = if matches!(kind, b'X' | b'P') { VERMILION } else { INK };
    for outline in [true, false] {
        let paint = if outline { rim } else { col };
        let weight = if kind == b'X' { 3.3 } else { 2.5 };
        for &piece in glyph(kind) {
            match piece {
                Rect(a,b,c,d) => dl.add_rect(at(a,b), at(c,d), paint).thickness(weight).filled(!outline).build(),
                Tri(a,b,c,d,e,f) => {
                    let (mut v, mut w) = (at(c,d), at(e,f));
                    if i32::from(c-a) * i32::from(f-b) < i32::from(d-b) * i32::from(e-a) {
                        std::mem::swap(&mut v, &mut w);
                    }
                    dl.add_triangle(at(a,b), v, w, paint).thickness(weight).filled(!outline).build();
                }
                Disc(x,y,s) => dl.add_circle(at(x,y), f32::from(s)*unit, paint).num_segments(16)
                    .thickness(weight).filled(!outline).build(),
                Cut(a,b,c,d) if !outline => dl.add_line(at(a,b), at(c,d), INK).thickness((1.5*unit).max(1.3)).build(),
                Cut(..) => {}
            }
        }
    }
    if kind == b'Q' {
        dl.add_line(at(-5,5), at(5,-5), INK).thickness(3.8).build();
        dl.add_line(at(-5,5), at(5,-5), VERMILION).thickness(2.1).build();
    }
}

/// Pure layout of the markers on screen: which ones the detail level shows, and a nudge so close markers don't
/// sit on top of each other (spots with checks are placed first and never move for later ones). Returns
/// each screen position with its original marker index, in descending priority order.
fn layout_markers(markers: &[MapMarker], detail: u32, to: &dyn Fn(f32, f32) -> [f32; 2], r: f32)
    -> Vec<PlacedMarker> {
    let keep = |k: u8| match detail {
        0 => false,
        1 => matches!(k, b'c' | b'u'),
        2 => matches!(k, b'c' | b'u' | b'b'),
        _ => true,
    };
    let prio = |k: u8| match k { b'c' => 0, b'u' => 1, b'b' => 2, b'd' => 3, _ => 4 };
    let mut list: Vec<_> = markers.iter().enumerate().filter(|(_, m)| keep(m.status)).collect();
    list.sort_by_key(|(_, m)| prio(m.status));
    let mut placed: Vec<PlacedMarker> = Vec::with_capacity(list.len());
    let min_d = r * 2.25;
    for (index, marker) in list {
        let origin = to(marker.x, marker.z);
        // Try the true position first, then one ring around it. If the neighbourhood
        // is full, retain the true position; draw order keeps open checks on top.
        let p = [(0,0),(1,0),(-1,0),(0,1),(0,-1),(1,1),(-1,-1),(1,-1),(-1,1)]
            .into_iter()
            .map(|(dx,dy)| [origin[0] + dx as f32 * min_d, origin[1] + dy as f32 * min_d])
            .find(|p| placed.iter().all(|q| (p[0]-q.center[0]).hypot(p[1]-q.center[1]) + 0.01 >= min_d))
            .unwrap_or(origin);
        placed.push(PlacedMarker { center: p, index });
    }
    placed
}

fn hovered_marker(placed: &[PlacedMarker], mouse: [f32; 2], radius: f32, inside: impl Fn([f32; 2]) -> bool)
    -> Option<usize> {
    if !inside(mouse) {
        return None;
    }
    placed.iter().filter(|p| inside(p.center)).filter_map(|p| {
        let distance = (p.center[0] - mouse[0]).hypot(p.center[1] - mouse[1]);
        (distance <= radius).then_some((distance, p.index))
    }).min_by(|a,b| a.0.total_cmp(&b.0)).map(|(_, index)| index)
}

#[derive(Default)]
struct PositionFeedback {
    in_hold: bool,
    missing_since: Option<Instant>,
}

impl PositionFeedback {
    fn message(&mut self, player: &crate::MapPlayer, now: Instant) -> Option<&'static str> {
        let reason = match player {
            crate::MapPlayer::Inactive => { self.in_hold = true; self.missing_since = None; return None; }
            crate::MapPlayer::Located(..) => { *self = Self::default(); return None; }
            crate::MapPlayer::Locating => {
                self.in_hold = false;
                "Locating player. Move into open terrain to recover the marker."
            }
            crate::MapPlayer::Unavailable if self.in_hold => return None,
            crate::MapPlayer::Unavailable => "Player position unavailable. Move into open terrain and wait for the marker before taking a church flask.",
        };
        (now.duration_since(*self.missing_since.get_or_insert(now)) >= Duration::from_secs(2)).then_some(reason)
    }
}

fn draw_minimap(ui: &imgui::Ui, feedback: &mut PositionFeedback) {
    let mm = MINIMAP.lock().unwrap();
    if mm.markers.is_empty() {
        *feedback = PositionFeedback::default();
        return;
    }
    // The bounds are the outermost POIs; the island's coast reaches past them (live 2026-11-22: the marker
    // vanished while hugging the map edge), so pad them and keep the marker inside the box.
    const PAD: f32 = 150.0;
    let [x0, x1, z0, z1] = mm.bounds;
    let (x0, x1, z0, z1) = (x0 - PAD, x1 + PAD, z0 - PAD, z1 + PAD);
    let full = (x1 - x0).max(z1 - z0).max(1.0);
    let disp = ui.io().display_size;
    let apply_layout = !MAP_APPLIED.swap(true, Ordering::Relaxed);
    let saved = *SAVED_MAP.lock().unwrap();
    let scale = (disp[1] / 1080.0).clamp(0.75, 2.0);
    let inset = 24.0 * scale;
    let side = MINIMAP_SIZE.load(Ordering::Relaxed).clamp(120, 800) as f32 * scale;
    let max_w = (disp[0] - 2.0 * inset).clamp(136.0, 1600.0);
    let max_h = (disp[1] - 2.0 * inset).clamp(156.0, 1600.0);
    let w = (side + 16.0 * scale).clamp(136.0, max_w);
    let h = (side + 64.0 * scale).clamp(156.0, max_h);
    let [x, y, w, h] = saved.unwrap_or([disp[0] - w - inset, inset, w, h]);
    let msize = [w.clamp(136.0, max_w), h.clamp(156.0, max_h)];
    let mpos = [x.clamp(0.0, (disp[0] - msize[0]).max(0.0)), y.clamp(0.0, (disp[1] - msize[1]).max(0.0))];
    let mcond = if apply_layout { Condition::Always } else { Condition::FirstUseEver };
    let detail = MINIMAP_DETAIL.load(Ordering::Relaxed).min(4);
    let zoom = MINIMAP_ZOOM.load(Ordering::Relaxed).clamp(1, 8) as f32;
    let reading = sampled_player();
    let warning = feedback.message(&reading, Instant::now());
    let player = if let crate::MapPlayer::Located(x, z) = reading { Some((x, z)) } else { None };
    // View: the whole map, or (zoomed) a window centred on the player, kept inside the map.
    let span = full / zoom;
    let (vx0, vz1) = match player {
        Some((px, pz)) if zoom > 1.0 => (
            (px - span / 2.0).clamp(x0, (x0 + full - span).max(x0)),
            (pz + span / 2.0).clamp((z1 - full + span).min(z1), z1),
        ),
        _ => (x0, z0 + full),
    };
    let title = format!("Expedition map  /  {zoom:.0}x###nrapmap");
    ui.window(title)
        .position(mpos, mcond)
        .size(msize, mcond)
        .collapsed(false, if apply_layout && saved.is_none() { Condition::Always } else { Condition::FirstUseEver })
        .size_constraints([136.0, 156.0], [1600.0, 1600.0])
        .bg_alpha(MAP_ALPHA_X100.load(Ordering::Relaxed).min(100) as f32 / 100.0)
        .collapsible(true)
        .build(|| {
            let (wp, ws) = (ui.window_pos(), ui.window_size());
            *CUR_MAP.lock().unwrap() = Some([wp[0], wp[1], ws[0], ws[1]]);
            if ui.is_window_hovered() && ui.is_mouse_clicked(imgui::MouseButton::Right) {
                OPTIONS_OPEN.fetch_xor(true, Ordering::SeqCst);
            }
            if let Some(message) = warning {
                ui.text_wrapped(message);
            }
            let avail = ui.content_region_avail();
            let show_legend = detail >= 4 || LEGEND_ON.load(Ordering::Relaxed);
            let visible: Vec<_> = LEGEND.iter().filter(|(code, _)| show_legend &&
                mm.markers.iter().any(|m| m.kind == *code)).collect();
            let line_h = ui.text_line_height_with_spacing();
            let column = visible.iter().map(|(_, name)| ui.calc_text_size(name)[0] + 24.0).fold(1.0, f32::max);
            let columns = ((avail[0] / column) as usize).clamp(1, 4);
            let legend_h = if show_legend { (visible.len().div_ceil(columns) + 2) as f32 * line_h } else { 0.0 };
            // A short window can scroll its legend. Keep enough map to use in combat.
            let size = avail[0].min((avail[1] - legend_h).max(112.0)).max(32.0);
            let o = ui.cursor_screen_pos();
            let to = |x: f32, z: f32| [o[0] + (x - vx0) / span * size, o[1] + (vz1 - z) / span * size];
            let dl = ui.get_window_draw_list();
            let end = [o[0]+size, o[1]+size];
            dl.add_rect(o, end, [0.72, 0.64, 0.46, 0.70]).build();
            // Short survey ticks leave the centre clear over busy terrain.
            for i in 1..4 {
                let d = i as f32 * size / 4.0;
                let silver = [0.75, 0.77, 0.80, 0.58];
                dl.add_line([o[0]+d,o[1]], [o[0]+d,o[1]+3.0], silver).build();
                dl.add_line([o[0],o[1]+d], [o[0]+3.0,o[1]+d], silver).build();
            }
            let r = (size / 42.0 * zoom.sqrt()).clamp(6.0, 10.0);
            dl.with_clip_rect_intersect(o, end, || {
                let inside = |p: [f32; 2]| p[0] >= o[0] && p[0] <= o[0] + size && p[1] >= o[1] && p[1] <= o[1] + size;
                // The high-priority pins own their positions and paint last at crowded spots.
                let key = [MARKER_GEN.load(Ordering::Relaxed), detail as u64, r.to_bits() as u64, size.to_bits() as u64,
                           o[0].to_bits() as u64, o[1].to_bits() as u64, vx0.to_bits() as u64, vz1.to_bits() as u64,
                           span.to_bits() as u64];
                let placed = LAYOUT_CACHE.with(|c| {
                    let mut c = c.borrow_mut();
                    if c.0 != Some(key) {
                        c.1 = layout_markers(&mm.markers, detail, &to, r);
                        c.0 = Some(key);
                    }
                    c.1.clone()
                });
                if MARKER_HOVER.load(Ordering::Relaxed) && ui.is_window_hovered() {
                    if let Some(index) = hovered_marker(&placed, ui.io().mouse_pos, r * 1.35, inside) {
                        let label = &mm.markers[index].label;
                        if !label.is_empty() {
                            ui.tooltip(|| {
                                let _wrap = ui.push_text_wrap_pos_with_pos(26.0 * ui.current_font_size());
                                ui.text(label);
                            });
                        }
                    }
                }
                for placed_marker in placed.into_iter().rev() {
                    let p = placed_marker.center;
                    let marker = &mm.markers[placed_marker.index];
                    let (k, t) = (marker.status, marker.kind);
                    if !inside(p) {
                        continue;
                    }
                    let col = status_colour(k);
                    if k == b'c' {
                        // open check: a soft halo so it reads at a glance
                        dl.add_circle(p, r * 1.7, [col[0], col[1], col[2], 0.28]).filled(true).build();
                    }
                    draw_icon(&dl, p, if k == b'p' { r * 0.90 } else { r }, t, col);
                }
                if let Some((px, pz)) = player {
                    // The player has a pearl centre and a sight ring. No facing data is implied.
                    let pr = (size / 40.0).clamp(6.0, 14.0);
                    let p = to(px, pz);
                    let p = [p[0].clamp(o[0] + pr, o[0] + size - pr), p[1].clamp(o[1] + pr, o[1] + size - pr)];
                    let pearl = [1.0, 0.99, 0.94, 1.0];
                    dl.add_circle(p, pr, INK).thickness(3.0).build();
                    dl.add_circle(p, pr, pearl).thickness(1.5).build();
                    dl.add_circle(p, pr*0.50, INK).filled(true).build();
                    dl.add_circle(p, pr*0.34, pearl).filled(true).build();
                }
            });
            ui.dummy([size, size]);
            if show_legend {
                // legend: status colours, then the icon shapes that appear on this map
                ui.separator();
                let mut used = 0.0;
                for (k, label) in [(b'c',"Open"), (b'u',"Possible"), (b'd',"Done"), (b'b',"Boss"), (b'p',"Other")] {
                    let w = ui.calc_text_size(label)[0];
                    if used > 0.0 && used + 8.0 + w <= avail[0] {
                        ui.same_line_with_spacing(0.0, 8.0);
                        used += 8.0;
                    } else { used = 0.0; }
                    ui.text_colored(status_colour(k), label);
                    used += w;
                }
                let col_w = avail[0] / columns as f32;
                let base = ui.cursor_screen_pos();
                for (i, (code, name)) in visible.iter().enumerate() {
                    let (cx, cy) = (base[0] + (i % columns) as f32 * col_w, base[1] + (i / columns) as f32 * line_h);
                    draw_icon(&dl, [cx + 8.0, cy + ui.text_line_height()/2.0], 6.2, *code, [0.90, 0.85, 0.74, 1.0]);
                    dl.add_text([cx + 19.0, cy], [0.90, 0.89, 0.85, 1.0], name);
                }
                ui.dummy([avail[0], visible.len().div_ceil(columns) as f32 * line_h]);
            }
        });
}

#[cfg(test)]
mod log_throttle_tests {
    use super::*;
    #[test]
    fn repeated_hudhook_lines_are_held_back_and_counted() {
        let mut t = LogThrottle::new();
        let start = Instant::now();
        let spam = "hudhook ERROR hudhook::renderer::pipeline: message=Insufficient display size: 0x0";
        assert_eq!(t.admit(spam, start).as_deref(), Some(spam));
        for i in 1..=100u64 {
            assert_eq!(t.admit(spam, start + Duration::from_millis(i * 27)), None);
        }
        // A different line is never held back by another line's throttle.
        assert_eq!(t.admit("hudhook ERROR x: Render error", start).as_deref(), Some("hudhook ERROR x: Render error"));
        let later = t.admit(spam, start + HUDHOOK_LOG_EVERY).unwrap();
        assert!(later.starts_with(spam) && later.contains("100 more in the last 30s"), "{later}");
        // Quiet for a while: the next copy is logged plain.
        assert_eq!(t.admit(spam, start + HUDHOOK_LOG_EVERY * 3).as_deref(), Some(spam));
    }
}

#[cfg(test)]
mod options_tests {
    use super::*;
    #[test]
    fn options_fit_font_scale_and_viewport_without_horizontal_scrolling() {
        let _lock = super::IMGUI_TEST_CONTEXT.lock().unwrap();
        let mut ctx = imgui::Context::create();
        ctx.set_ini_filename(None);
        ctx.set_log_filename(None);
        ctx.fonts().build_rgba32_texture();
        let mut hero = hero_panel::Panel::default();
        let mut widths = Vec::new();
        for (display, scale) in [([1920.0, 1080.0], 1.0), ([1920.0, 1080.0], 1.3),
                                 ([1920.0, 1080.0], 2.5), ([640.0, 360.0], 2.5)] {
            ctx.io_mut().display_size = display;
            ctx.io_mut().font_global_scale = scale;
            let mut bounds = ([0.0; 2], 0.0);
            for _ in 0..4 {
                let ui = ctx.frame();
                draw_options(ui, &mut hero);
                ui.window("###nrapopts").build(|| bounds = (ui.window_size(), ui.scroll_max_x()));
                ctx.render();
            }
            assert!(bounds.0[0] <= display[0] && bounds.0[1] <= display[1], "{bounds:?}");
            assert!(bounds.1 <= 1.0, "horizontal overflow at {display:?} scale {scale}: {bounds:?}");
            widths.push(bounds.0[0]);
        }
        assert!(widths[0] < widths[1] && widths[1] < widths[2], "{widths:?}");
    }
    #[test]
    fn options_round_trip() {
        apply_option("alpha", 30);
        apply_option("detail", 9);   // clamped to 4
        apply_option("zoom", 3);     // not a zoom step -> 1
        apply_option("lines", 0);    // at least 1
        let t = options_text();
        assert!(t.contains("opt alpha 30
") && t.contains("opt detail 4
") && t.contains("opt zoom 1
"));
        assert!(t.contains("opt lines 1
"));
        for line in t.lines() {
            let w: Vec<&str> = line.split_whitespace().collect();
            assert_eq!(w.len(), 3, "{line}");
        }
    }
}

#[cfg(test)]
mod minimap_tests {
    use super::*;
    #[test]
    fn hover_uses_drawn_marker_and_retains_only_the_supplied_label() {
        let markers = parse_markers("0,0,b,G,Fire%20Monk%3B%20Church;0,0,c,G,Mausoleum%20Knight;20,0,p;30,0,d,G");
        let placed = layout_markers(&markers, 2, &|x,z| [x,z], 4.0);
        let pick = |pos| hovered_marker(&placed, pos, 4.0, |p| p[0] >= 0.0 && p[0] < 20.0);
        assert_eq!(markers[pick([0.0,0.0]).unwrap()].label, "Mausoleum Knight");
        assert_eq!(markers[pick([9.0,0.0]).unwrap()].label, "Fire Monk; Church");
        assert_eq!(pick([19.0,0.0]), None);
        assert_eq!(pick([-1.0,0.0]), None);
        assert_eq!(markers[2].kind, b'.');
        assert!(markers[2].label.is_empty() && markers[3].label.is_empty());
    }
    #[test]
    fn locating_message_recovers_and_does_not_follow_the_player_into_the_hold() {
        use crate::MapPlayer::*;
        let t = Instant::now();
        let mut feedback = PositionFeedback::default();
        assert_eq!(feedback.message(&Unavailable, t), None);
        assert!(feedback.message(&Unavailable, t + Duration::from_secs(2)).unwrap().contains("before taking a church flask"));
        assert!(feedback.message(&Locating, t + Duration::from_secs(2)).unwrap().contains("open terrain"));
        assert_eq!(feedback.message(&Located(11040.0, 9800.0), t + Duration::from_secs(3)), None);
        assert_eq!(feedback.message(&Unavailable, t + Duration::from_secs(4)), None);
        assert!(feedback.message(&Unavailable, t + Duration::from_secs(6)).unwrap().contains("unavailable"));
        assert_eq!(feedback.message(&Inactive, t + Duration::from_secs(7)), None);
        assert_eq!(feedback.message(&Unavailable, t + Duration::from_secs(12)), None);
    }

    #[test]
    fn every_legend_glyph_draws_distinct_geometry_at_combat_size() {
        let _context = super::IMGUI_TEST_CONTEXT.lock().unwrap();
        let mut ctx = imgui::Context::create();
        ctx.set_ini_filename(None);
        ctx.set_log_filename(None);
        ctx.io_mut().display_size = [40.0, 40.0];
        ctx.fonts().build_rgba32_texture();
        let mut shapes = std::collections::HashSet::new();
        for code in LEGEND.iter().map(|entry| entry.0).chain([b'.']) {
            let ui = ctx.frame();
            draw_icon(&ui.get_foreground_draw_list(), [20.0, 20.0], 6.0, code, status_colour(b'c'));
            let frame = ctx.render();
            let shape: Vec<_> = frame.draw_lists().flat_map(|list| list.vtx_buffer())
                .map(|v| (v.pos[0].to_bits(), v.pos[1].to_bits(), v.col)).collect();
            assert!(!shape.is_empty());
            assert!(shapes.insert(shape), "duplicate marker {}", char::from(code));
        }
    }

    #[test]
    fn detail_levels_filter_markers() {
        let m = parse_markers("0,0,c,C;100,0,b,B;200,0,d,R;300,0,p,M");
        let to = |x: f32, z: f32| [x, z];
        assert_eq!(layout_markers(&m, 0, &to, 4.0).len(), 0);
        assert_eq!(layout_markers(&m, 1, &to, 4.0).len(), 1);
        assert_eq!(layout_markers(&m, 2, &to, 4.0).len(), 2);
        assert_eq!(layout_markers(&m, 3, &to, 4.0).len(), 4);
    }

    #[test]
    fn overlapping_markers_are_nudged_apart_and_checks_stay_put() {
        let m = parse_markers("10,10,p,M;10,10,c,C;11,10,b,B");
        let to = |x: f32, z: f32| [x, z];
        let out = layout_markers(&m, 3, &to, 4.0);
        assert_eq!(m[out[0].index].status, b'c');
        assert_eq!(out[0].center, [10.0, 10.0], "the check keeps its spot");
        for i in 0..out.len() {
            for j in i + 1..out.len() {
                let (a, b) = (out[i].center, out[j].center);
                assert!((a[0] - b[0]).hypot(a[1] - b[1]) >= 4.0 * 1.9 - 0.01, "{i} {j} overlap: {out:?}");
            }
        }
    }
}

/// Install the DX12 overlay hook (call from a background thread once the game is up).
pub fn start(module: usize, key: i32, scale: f32) {
    let _ = tracing::subscriber::set_global_default(LogSubscriber);
    crate::log("overlay: installing DX12 hooks (hudhook)");
    KEY.store(key, Ordering::Relaxed);
    SCALE_X100.store((scale.clamp(0.5, 4.0) * 100.0) as u32, Ordering::Relaxed);
    let hooks = Hudhook::builder()
        .with::<ImguiDx12Hooks>(Overlay { hero: hero_panel::Panel::default(), key_was_down: false, map_key_was_down: false, zoom_key_was_down: false, opts_key_was_down: false,
                                           layout_gen: 0, main_applied: false, position_feedback: PositionFeedback::default() })
        .with_hmodule(HINSTANCE(module as isize))
        .build();
    match hooks.apply() {
        Ok(()) => crate::log("overlay: DX12 hook installed"),
        Err(e) => crate::log(&format!("overlay: hook failed: {e:?} (the rest of the client keeps working)")),
    }
}

/// Minimal %XX / + decoding for the HTTP query string.
pub fn pct_decode(s: &str) -> String {
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        match b[i] {
            b'+' => out.push(b' '),
            b'%' if i + 2 < b.len() => {
                let hex = std::str::from_utf8(&b[i + 1..i + 3]).ok().and_then(|h| u8::from_str_radix(h, 16).ok());
                match hex {
                    Some(v) => {
                        out.push(v);
                        i += 2;
                    }
                    None => out.push(b'%'),
                }
            }
            c => out.push(c),
        }
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

#[cfg(test)]
mod tests {
    use super::pct_decode;

    #[test]
    fn decodes_query_text() {
        assert_eq!(pct_decode("Bob%20sent%20Murk%20Cache%20to%20JP%20%28Golden%20Seed%3F%29"), "Bob sent Murk Cache to JP (Golden Seed?)");
        assert_eq!(pct_decode("a+b%26c"), "a b&c");
        assert_eq!(pct_decode("100%"), "100%");
        assert_eq!(pct_decode("%E2%80%94dash"), "\u{2014}dash");
    }
}
