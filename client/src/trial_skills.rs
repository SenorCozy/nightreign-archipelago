use super::{claw_contact, family_slots, log, necromancy, param_row, param_tables, rd_u32, rd_u64, GAME, ITEM_DROP_BUILD};
use std::time::{Duration, Instant};

pub(super) fn is_trial(nonce: &str) -> bool {
    nonce.len() == 64 && nonce.bytes().all(|b| b.is_ascii_hexdigit()) && nonce.bytes().any(|b| b != b'0')
}

pub(super) fn borrower(weapons: &[u32; 10], donor: u8, weapon: u32) -> Option<u8> {
    let mut matches = (1..=10).filter(|&hero| hero != donor && weapons[hero as usize - 1] == weapon);
    let hero = matches.next()?;
    matches.next().is_none().then_some(hero)
}

pub(super) fn apply_at_boot() {
    let game = GAME.get().unwrap();
    let base = game.base;
    if rd_u32(base + 0x3C).and_then(|pe| rd_u32(base + pe as usize + 8)) != Some(ITEM_DROP_BUILD) {
        log("Hero Builder skill gates: unsupported game build");
        return;
    }
    let start = Instant::now();
    while start.elapsed() < Duration::from_secs(120) {
        if let Some(t) = param_tables().into_iter().find(|t| t.name == "CharaInitParam" && t.row_size >= 0x50) {
            let mut weapons = [0; 10];
            let ready = weapons.iter_mut().enumerate().all(|(i, weapon)| {
                let row = 50000 + 100 * i as u32;
                let Some(value) = param_row(&t, row).and_then(|r| rd_u32(r + 0x4C)) else { return false };
                *weapon = value;
                true
            });
            if ready {
                if rd_u64(game.world_chr_man_global).and_then(|w| rd_u64(w + 0x174E8)).unwrap_or(0) != 0 {
                    log("Hero Builder skill gates: skipped late initialization with a loaded player");
                    return;
                }
                if let Some(hero) = borrower(&weapons, 1, claw_contact::CLAW) {
                    claw_contact::apply(base, hero);
                }
                std::thread::spawn(move || super::cocktail_hud::watch(base, weapons));
                let family_borrower = borrower(&weapons, 6, family_slots::LYRE);
                let native_family = weapons[5] == family_slots::LYRE;
                if family_borrower.is_some() || (!native_family && !weapons.contains(&family_slots::LYRE)) {
                    family_slots::apply(base, family_borrower, native_family);
                }
                if weapons.iter().enumerate().any(|(i, w)| i != 7 && *w == 60_700_000) {
                    std::thread::spawn(move || super::sword_motion::watch(weapons));
                }
                if let Some(hero) = borrower(&weapons, 10, 60_900_000) {
                    super::trance_hit::apply(base, hero);
                }
                // A passive has no equipment marker: the companion names the Applied template's borrower.
                if let Some(hero) = std::env::var(necromancy::ENV).ok().as_deref().and_then(necromancy::borrower) {
                    necromancy::apply(base, hero);
                }
                return;
            }
        }
        std::thread::sleep(Duration::from_millis(200));
    }
    log("Hero Builder skill gates: timed out waiting for character equipment");
}
