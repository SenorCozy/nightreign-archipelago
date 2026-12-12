//! Let one Hero Builder borrower raise Necromancy ghosts alongside native Revenant.
//!
//! The ghost-on-kill routine at 0x3930F0 loads the local player (WorldChrMan +0x174E8) into R14,
//! null-checks it, then asks the virtual is-Revenant predicate (player vtable +0x150, the leaf
//! `hero_id() == 6`) before its NPC eligibility bit and chance roll. The private field roster
//! proved the owner check is the only gate: replacing it with "hero == Duchess" raised ghosts on
//! Duchess in a solo expedition. Here the same 20 bytes call the non-virtual hero-ID leaf directly,
//! which frees room to accept both Revenant and the borrower. The failure branch keeps its rel32.
use super::{log, patch_code, rd_bytes, rd_u64};

pub(super) const ENV: &str = "NIGHTREIGN_AP_HERO_TRIAL_NECROMANCY";
const SITE: usize = 0x393197;
const HERO_ID: usize = 0x66C320;
const PLAYER_VTABLE: usize = 0x2C307F8;
const STOCK: [u8; 16] = [
    0x49, 0x8b, 0x06, 0x49, 0x8b, 0xce, // mov rax,[r14]; mov rcx,r14
    0xff, 0x90, 0x50, 1, 0, 0, // call [rax+0x150]  is_revenant()
    0x84, 0xc0, 0x0f, 0x84, // test al,al; je 0x3937AE
];
const FAIL_REL: [u8; 4] = [0x03, 0x06, 0, 0];
const LEAF: [u8; 21] = [
    0x48, 0x8b, 0x81, 0xa0, 5, 0, 0, 0x48, 0x85, 0xc0, 0x74, 8, // PlayerGameData or return 0
    0x0f, 0xb6, 0x80, 0xc7, 0, 0, 0, 0xc3, 0xc3, // movzx eax, byte [rax+0xC7]
];

fn owner_for(hero: u8) -> [u8; 16] {
    let call = (HERO_ID as i64 - (SITE + 8) as i64) as i32;
    let r = call.to_le_bytes();
    [
        0x49, 0x8b, 0xce, // mov rcx,r14
        0xe8, r[0], r[1], r[2], r[3], // call hero_id leaf (clobbers RAX only)
        0x3c, 6, 0x74, 8, // native Revenant -> continue at 0x3931AB
        0x3c, hero, 0x0f, 0x85, // other heroes -> original failure target
    ]
}

/// The env value names one playable non-Revenant hero, else None.
pub(super) fn borrower(value: &str) -> Option<u8> {
    let hero: u8 = value.parse().ok()?;
    ((1..=10).contains(&hero) && hero != 6 && value == hero.to_string()).then_some(hero)
}

pub(super) fn apply(base: usize, hero: u8) {
    let stock: Vec<u8> = STOCK.iter().chain(&FAIL_REL).copied().collect();
    if rd_bytes(base + SITE, stock.len()).as_deref() != Some(&stock[..])
        || rd_bytes(base + HERO_ID, LEAF.len()).as_deref() != Some(&LEAF[..])
        || rd_u64(base + PLAYER_VTABLE + 0x178) != Some(base + HERO_ID)
        || rd_u64(base + PLAYER_VTABLE + 0x150) != Some(base + 0x66D5D0)
    {
        log("Necromancy: unsupported ghost-on-kill owner check");
        return;
    }
    if !patch_code(base + SITE, &STOCK, &owner_for(hero)) {
        log("Necromancy: ghost-on-kill owner gate could not be applied");
        return;
    }
    log(&format!("Necromancy: ghost-on-kill owner gate applied for hero {hero} and native Revenant"));
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn owner_gate_accepts_revenant_and_borrower_and_keeps_targets() {
        for hero in (1u8..=10).filter(|&h| h != 6) {
            let gate = owner_for(hero);
            assert_eq!(gate.len(), STOCK.len());
            let call = i32::from_le_bytes(gate[4..8].try_into().unwrap());
            assert_eq!((SITE as i64 + 8 + call as i64) as usize, HERO_ID);
            assert_eq!(SITE + 12 + gate[11] as usize, 0x3931AB); // je past the failure jump
            assert_eq!(SITE + 20 + u32::from_le_bytes(FAIL_REL) as usize, 0x3937AE);
            for owner in 0u8..=11 {
                let accepted = owner == gate[9] || owner == gate[13];
                assert_eq!(accepted, owner == 6 || owner == hero, "hero {hero} owner {owner}");
            }
        }
    }

    #[test]
    fn env_names_exactly_one_playable_borrower() {
        assert_eq!(borrower("4"), Some(4));
        assert_eq!(borrower("10"), Some(10));
        for bad in ["", "0", "6", "11", "04", "+4", " 4", "4 ", "Duchess", "255"] {
            assert_eq!(borrower(bad), None, "{bad:?}");
        }
    }
}
