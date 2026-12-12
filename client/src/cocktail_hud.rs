//! Solo trial HUD ownership for skills with an exclusive borrower.
use super::{log, patch_code, rd_bytes};

const SKILL_TOOL: u32 = 60_600_000;
const NATIVE: u8 = 7;
const OWNER_BYTE: usize = 7;
const HUD: [(usize, &[u8]); 3] = [
    // Reads the three stored elements from the local player's skill module.
    (0x7cb77e, &[0xff,0x90,0x78,1,0,0,0x3c,7,0x0f,0x85,0xc5,2,0,0,0xc6,0x83,0xb0,0x46,0,0,1]),
    // Projects the target's residue to screen coordinates.
    (0x7d9383, &[0xff,0x90,0x78,1,0,0,0x3c,7,0x0f,0x85,0x5f,1,0,0,0x48,0x85,0xff,0x74,0x73]),
    // Reads that position, visibility and affinity for the target indicator.
    (0x7c90aa, &[0xff,0x90,0x78,1,0,0,0x3c,7,0x75,0x58,0x66,0x89,0x6c,0x24,0x20,0x89,0x6c,0x24,0x24]),
];

// Each template edits one movement actor; the original donor may still own the skill.
fn owner(active: u8, weapons: &[u32; 10], native: u8, tool: u32) -> u8 {
    if (1..=10).contains(&active) && weapons[active as usize - 1] == tool {
        active
    } else if weapons[native as usize - 1] == tool {
        native
    } else {
        u8::MAX
    }
}

pub(super) fn watch(base: usize, weapons: [u32; 10]) {
    let Some(game) = super::GAME.get() else { return };
    let mut owners = [NATIVE, 9];
    loop {
        let actor = super::rd_u64(game.game_data_man_global)
            .filter(|p| *p != 0).and_then(|p| super::rd_u64(p + 8))
            .filter(|p| *p != 0).and_then(|p| rd_bytes(p + 0xc7, 1))
            .and_then(|bytes| bytes.first().copied()).unwrap_or(0);
        for (index, (name, native, tool, sites)) in [
            ("Magic Cocktail", NATIVE, SKILL_TOOL, HUD.as_slice()),
            ("Analyse", 9, 60_800_000, ANALYSE.as_slice()),
        ].into_iter().enumerate() {
            let next = owner(actor, &weapons, native, tool);
            if next != owners[index] {
                if !apply_hud(base, name, owners[index], next, sites) { return; }
                owners[index] = next;
            }
        }
        std::thread::sleep(std::time::Duration::from_millis(100));
    }
}

const ANALYSE: [(usize, &[u8]); 2] = [
    (0x7c7c8a, &[0xff,0x90,0x78,1,0,0,0x3c,9,0x0f,0x85,0x96,3,0,0,0x48,0x8b,0xcb,0xe8,0xa0,0xb2,0xc0,0xff,0x41,0x88,6]),
    (0x7d77ad, &[0xff,0x90,0x78,1,0,0,0x3c,9,0x0f,0x85,0xdb,7,0,0,0x49,0x8b,0xcd,0xe8,0x6d,0xb7,0xbf,0xff,0x84,0xc0]),
];

fn apply_hud(base: usize, name: &str, previous: u8, owner: u8, sites: &[(usize, &[u8])]) -> bool {
    for (rva, stock) in sites {
        let mut expected = stock.to_vec();
        expected[OWNER_BYTE] = previous;
        if rd_bytes(base + rva, expected.len()).as_deref() != Some(expected.as_slice()) {
            log(&format!("{name}: unsupported HUD layout"));
            return false;
        }
    }
    for (index, (rva, _)) in sites.iter().enumerate() {
        if !patch_code(base + rva + OWNER_BYTE, &[previous], &[owner]) {
            for (prior, _) in sites[..index].iter().rev() {
                if !patch_code(base + prior + OWNER_BYTE, &[owner], &[previous]) {
                    log(&format!("{name}: could not restore prior HUD owner"));
                }
            }
            log(&format!("{name}: HUD owner update failed"));
            return false;
        }
    }
    log(&format!("{name}: HUD assigned to hero {owner}"));
    true
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hud_follows_borrower_native_owner_and_displaced_owner() {
        let mut weapons = [0; 10];
        weapons[5] = SKILL_TOOL;
        weapons[6] = SKILL_TOOL;
        assert_eq!(owner(6, &weapons, NATIVE, SKILL_TOOL), 6);
        assert_eq!(owner(7, &weapons, NATIVE, SKILL_TOOL), 7);
        weapons[6] = super::super::family_slots::LYRE;
        assert_eq!(owner(7, &weapons, NATIVE, SKILL_TOOL), u8::MAX);
        assert_eq!(owner(6, &weapons, NATIVE, SKILL_TOOL), 6);
        for (_, stock) in ANALYSE { assert_eq!(&stock[OWNER_BYTE-1..=OWNER_BYTE], &[0x3c,9]); }
        for (_, stock) in HUD { assert_eq!(&stock[OWNER_BYTE-1..=OWNER_BYTE], &[0x3c,NATIVE]); }
    }
}
