//! CSChrHookshotModule retains the last aimed contact when the skill is released.
//! The trial compiler sets characterSkillWeapon on every garb for its movement actor.
use super::{log, patch_code, rd_bytes};

pub(super) const CLAW: u32 = 60_000_000;
const GATE: usize = 0x446A25;
const STOCK: [u8; 25] = [
    0xE8, 0xF6, 0x56, 0xFE, 0xFF, 0x48, 0x8B, 0x10, 0x48, 0x8B, 0xC8, 0xFF, 0x92,
    0x78, 0x01, 0, 0, 0x3C, 1, 0x0F, 0x85, 0x5E, 3, 0, 0,
];

fn gate_for(hero: u8) -> [u8; 25] {
    // RBX is the hookshot module. Inline its stock owner getter and keep the
    // virtual hero lookup, Wylder success path, and original rejection target.
    [
        0x48, 0x8B, 0x4B, 8,             // mov rcx,[rbx+8]
        0x48, 0x8B, 0x01,                // mov rax,[rcx]
        0xFF, 0x90, 0x78, 1, 0, 0,       // call [rax+178h]
        0x3C, 1, 0x74, 8,                // cmp al,Wylder / je success
        0x3C, hero,                      // cmp al,recipient
        0x0F, 0x85, 0x5E, 3, 0, 0,       // jne original exit
    ]
}

pub(super) fn apply(base: usize, hero: u8) {
    if rd_bytes(base + 0x42C120, 5).as_deref() != Some(&[0x48, 0x8B, 0x41, 8, 0xC3])
        || rd_bytes(base + 0x446A0D, 3).as_deref() != Some(&[0x48, 0x8B, 0xD9])
        || rd_bytes(base + GATE, STOCK.len()).as_deref() != Some(&STOCK[..])
    {
        log("Claw Shot: unsupported contact gate");
        return;
    }
    let ok = patch_code(base + GATE, &STOCK, &gate_for(hero));
    log(&format!("Claw Shot: contact gate for skill weapon {CLAW}, hero {hero}, applied={ok}"));
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::trial_skills::{borrower, is_trial};

    #[test]
    fn contact_gate_follows_equipment_for_every_trial_actor() {
        let mut weapons = [0; 10];
        weapons[0] = CLAW;
        assert_eq!(borrower(&weapons, 1, CLAW), None);
        for hero in 2..=10 {
            let mut equipped = weapons;
            equipped[hero - 1] = CLAW;
            assert_eq!(borrower(&equipped, 1, CLAW), Some(hero as u8));
            let code = gate_for(hero as u8);
            assert_eq!(17 + code[16] as usize, STOCK.len());
            assert_eq!(&code[19..], &STOCK[19..]);
            for owner in 0u8..=11 {
                assert_eq!(owner == code[14] || owner == code[18], owner == 1 || owner as usize == hero);
            }
        }
        weapons[1..3].fill(CLAW);
        assert_eq!(borrower(&weapons, 1, CLAW), None);
        assert!(!is_trial(""));
        assert!(!is_trial(&"0".repeat(64)));
        assert!(is_trial(&"af".repeat(32)));
    }
}
