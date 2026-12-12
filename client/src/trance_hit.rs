//! Private solo trial for the native enhanced-Trance predicate used by incoming-hit processing.
use super::{log, patch_code, rd_bytes};

const PREDICATE: usize = 0x3D3C80;
const OWNER_LOOKUP: [u8; 18] = [
    0x40,0x53,0x48,0x83,0xec,0x20,0x48,0x8b,0x01,0x48,0x8b,0xd9,0xff,0x90,0x78,0x01,0,0,
];
const STOCK: [u8; 41] = [
    0x3c,10,0x75,0x1d,0x48,0x8b,0x83,0xb8,1,0,0,0x48,0x8b,0x88,0xb8,1,0,0,
    0x48,0x85,0xc9,0x74,0x0a,0x48,0x83,0xc4,0x20,0x5b,0xe9,0x9d,0x4f,0x0c,0,
    0x32,0xc0,0x48,0x83,0xc4,0x20,0x5b,0xc3,
];

fn enhanced_for(hero: u8) -> [u8; 41] {
    // Keep the original frame, saved owner (RBX) and false/return epilogue.
    // The original tail-called effect test uses RCX = Trance module. Call it
    // with the existing aligned shadow space and return its boolean unchanged.
    [
        0x3c,10,0x74,4,0x3c,hero,0x75,25,                 // Undertaker or the skill borrower
        0x48,0x8b,0x83,0xb8,1,0,0,0x48,0x8b,0x88,0xb8,1,0,0,
        0xe3,9,                                          // null module -> false
        0xe8,0xa1,0x4f,0x0c,0,                            // original enhanced effect test
        0xeb,4,0x90,0x90,                                 // return the native result
        0x32,0xc0,0x48,0x83,0xc4,0x20,0x5b,0xc3,
    ]
}

pub(super) fn apply(base: usize, hero: u8) {
    if rd_bytes(base + PREDICATE, OWNER_LOOKUP.len()).as_deref() != Some(&OWNER_LOOKUP)
        || !patch_code(base + PREDICATE + OWNER_LOOKUP.len(), &STOCK, &enhanced_for(hero))
    {
        log("Enhanced Trance: unsupported incoming-hit predicate");
        return;
    }
    log(&format!("Enhanced Trance: hit predicate enabled for skill borrower {hero} and Undertaker"));
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn enhanced_hit_preserves_effect_test_and_rejection_paths() {
        for hero in 1..10 {
            let b = enhanced_for(hero);
            assert_eq!(&b[..8], &[0x3c,10,0x74,4,0x3c,hero,0x75,25]);
            assert_eq!(4 + b[3] as usize, 8);
            assert_eq!(8 + b[7] as usize, 33);
            assert_eq!(&b[8..22], &STOCK[4..18]);
            assert_eq!(&b[22..24], &[0xe3,9]);
            assert_eq!(24 + b[23] as usize, 33);
            let disp = u32::from_le_bytes(b[25..29].try_into().unwrap());
            assert_eq!(PREDICATE + OWNER_LOOKUP.len() + 29 + disp as usize, 0x498c50);
            assert_eq!(31 + b[30] as usize, 35);
            assert_eq!(&b[33..], &STOCK[33..]);
        }
    }
}
