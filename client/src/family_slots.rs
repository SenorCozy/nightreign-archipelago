//! Keep the native family lifetime and HP-panel paths for a Summon Spirit borrower.
use super::{log, patch_code, rd_bytes, rd_u64};

pub(super) const LYRE: u32 = 60_500_000;
const LIFETIME: usize = 0x387BF2;
const HUD: usize = 0x7CBAB3;
const STOCK_LIFETIME: [u8; 17] = [
    0x4c, 0x8b, 0x03, 0x48, 0x8b, 0xcb, 0x41, 0xff, 0x90, 0x50, 1, 0, 0, 0x84, 0xc0, 0x74, 0x15,
];
const STOCK_HUD: [u8; 45] = [
    0x48, 0x85, 0xdb, 0x0f, 0x84, 0x0d, 3, 0, 0, 0x48, 0x8b, 0x9b, 0xe8, 0x74, 1, 0,
    0x48, 0x85, 0xdb, 0x0f, 0x84, 0xfd, 2, 0, 0, 0x48, 0x8b, 3, 0x48, 0x8b, 0xcb,
    0xff, 0x90, 0x50, 1, 0, 0, 0x84, 0xc0, 0x0f, 0x84, 0xe2, 2, 0, 0,
];

fn lifetime_for(hero: u8) -> [u8; 17] {
    // The preceding is-local-player leaf preserves RCX = owner. Native Revenant
    // and the borrower fall through to the original SpEffect 457 test. All other
    // owners take the original branch that requests dismissal of active slots.
    [
        0x48, 0x8b, 1, 0xff, 0x90, 0x78, 1, 0, 0, // owner->hero_id()
        0x3c, 6, 0x74, 4, 0x3c, hero, 0x75, 0x15,
    ]
}

fn hud_for(hero: u8, revenant_equipped: bool) -> [u8; 45] {
    // Both null checks still return at 0x7CBDC9; the first shares the second
    // conditional jump. An unrelated hero still takes the hide-panel branch.
    [
        0x48, 0x85, 0xdb, 0x74, 10, 0x48, 0x8b, 0x9b, 0xe8, 0x74, 1, 0,
        0x48, 0x85, 0xdb, 0x0f, 0x84, 1, 3, 0, 0,
        0x48, 0x8b, 0xcb, 0x48, 0x8b, 1, 0xff, 0x90, 0x78, 1, 0, 0,
        0x3c, if revenant_equipped { 6 } else { hero }, 0x74, 8, 0x3c, hero, 0x0f, 0x85, 0xe2, 2, 0, 0,
    ]
}

pub(super) fn apply(base: usize, borrower: Option<u8>, revenant_equipped: bool) {
    let local_check = [0x48,0x8b,0xc8,0xe8,0x92,0xc5,4,0,0x84,0xc0,0x74,0x4d];
    let local_leaf = [0x48,0x8b,5,0x21,0xaf,0x83,3,0x48,0x85,0xc0,0x74,0x0c,0x48,0x39,
        0x88,0xe8,0x74,1,0,0x75,3,0xb0,1,0xc3,0x32,0xc0,0xc3];
    let is_revenant = [0x48,0x83,0xec,0x28,0x48,0x8b,1,0xff,0x90,0x78,1,0,0,0x3c,6,
        0x0f,0x94,0xc0,0x48,0x83,0xc4,0x28,0xc3];
    for (rva, bytes) in [(LIFETIME, &STOCK_LIFETIME[..]), (HUD, &STOCK_HUD[..]),
        (LIFETIME - local_check.len(), &local_check), (0x3D4180, &local_leaf), (0x66D5D0, &is_revenant)] {
        if rd_bytes(base + rva, bytes.len()).as_deref() != Some(bytes) {
            log(&format!("Summon Spirit: unsupported family code at RVA {rva:#x}"));
            return;
        }
    }
    if rd_u64(base + 0x2C307F8 + 0x150) != Some(base + 0x66D5D0) {
        log("Summon Spirit: unsupported player identity predicate");
        return;
    }
    // A trial may have no family owner. 255 is outside the playable hero IDs.
    let hero = borrower.unwrap_or(u8::MAX);
    let lifetime = lifetime_for(hero);
    if borrower.is_some() && !patch_code(base + LIFETIME, &STOCK_LIFETIME, &lifetime) {
        log("Summon Spirit: lifetime gate could not be applied");
        return;
    }
    if !patch_code(base + HUD, &STOCK_HUD, &hud_for(hero, revenant_equipped)) {
        let restored = borrower.is_none() || patch_code(base + LIFETIME, &lifetime, &STOCK_LIFETIME);
        log(&format!("Summon Spirit: HUD gate failed, lifetime restored={restored}"));
        return;
    }
    log(&format!("Summon Spirit: family lifetime and HUD gates applied for skill weapon {LYRE}, hero {hero}"));
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::trial_skills::borrower;

    #[test]
    fn family_gates_follow_the_lyre_and_keep_native_branch_targets() {
        let mut weapons = [0; 10];
        weapons[5] = LYRE;
        assert_eq!(borrower(&weapons, 6, LYRE), None);
        for hero in (1u8..=10).filter(|&h| h != 6) {
            let mut equipped = weapons;
            equipped[hero as usize - 1] = LYRE;
            assert_eq!(borrower(&equipped, 6, LYRE), Some(hero));
            let life = lifetime_for(hero);
            let hud = hud_for(hero, true);
            let swapped = hud_for(hero, false);
            for owner in 0..=11 {
                let allowed = owner == 6 || owner == hero;
                assert_eq!(owner == life[10] || owner == life[14], allowed);
                assert_eq!(owner == hud[34] || owner == hud[38], allowed);
                assert_eq!(owner == swapped[34] || owner == swapped[38], owner == hero);
            }
            assert_eq!(13 + life[12] as usize, life.len());
            assert_eq!(LIFETIME + life.len() + life[16] as usize, 0x387C18);
            assert_eq!(5 + hud[4] as usize, 15);
            assert_eq!(HUD + 21 + u32::from_le_bytes(hud[17..21].try_into().unwrap()) as usize, 0x7CBDC9);
            assert_eq!(37 + hud[36] as usize, hud.len());
            assert_eq!(HUD + hud.len() + u32::from_le_bytes(hud[41..].try_into().unwrap()) as usize, 0x7CBDC2);
        }
        let empty = hud_for(u8::MAX, false);
        assert!((1..=10).all(|owner| owner != empty[34] && owner != empty[38]));
        weapons[0..2].fill(LYRE);
        assert_eq!(borrower(&weapons, 6, LYRE), None);
    }
}
