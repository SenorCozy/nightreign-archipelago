//! Hooked-prologue fallback for byte patterns that start at a function entry (Claude 2, 2026-11-27).
//!
//! Another DLL loaded before us (Seamless Co-op, `load_early`) may detour SetEventFlag / GetEventFlag / AddMurk /
//! EverdarkListSet by overwriting their first 5-14 bytes with a jump. Our strict in-memory scan then finds 0
//! matches and the whole DLL refuses to start (staging/coop-seamless/hook_tolerance.0.0.115.txt).
//!
//! Fallback, used only after a strict scan found 0 matches:
//! 1. find the pattern in the `.text` of nightreign.exe ON DISK (read only, same build stamp and image size as the
//!    running module), which gives the function's rva;
//! 2. at base + rva in memory, accept only: a known jump encoding at the entry, then original or filler
//!    (0x90 / 0xCC) bytes up to DETOUR_MAX, then the disk bytes exactly for the rest of the WINDOW.
//! We then call the entry as before. The call goes through the other mod's detour, exactly like the game's own
//! calls do, so that mod still sees every flag write.
//!
//! Prototyped in Python on the stock exe (staging/coop/tools/prologue_sim.py): all four entry patterns unique on
//! disk, no relocated bytes in their windows, all detour kinds accepted, edits and body changes refused.
//! THIS FILE HAS NOT BEEN COMPILED: Rust is on JP4090Main.

use std::fs::File;
use std::io::{Read, Seek, SeekFrom};
use std::path::Path;

pub const WINDOW: usize = 48;
pub const DETOUR_MAX: usize = 16;

const JMP_RIP_ABS: [u8; 6] = [0xFF, 0x25, 0x00, 0x00, 0x00, 0x00];
const MOV_RAX: [u8; 2] = [0x48, 0xB8];
const JMP_RAX: [u8; 2] = [0xFF, 0xE0];
const MOV_R11: [u8; 2] = [0x49, 0xBB];
const JMP_R11: [u8; 3] = [0x41, 0xFF, 0xE3];
const MOV_RSP4: [u8; 4] = [0xC7, 0x44, 0x24, 0x04];

/// Known x64 detour encodings at a function entry: (length, description).
pub fn classify(mem: &[u8]) -> Option<(usize, &'static str)> {
    if mem.len() < DETOUR_MAX {
        return None;
    }
    if mem[0] == 0xE9 {
        return Some((5, "jmp rel32"));
    }
    if mem[..6] == JMP_RIP_ABS {
        return Some((14, "jmp [rip+0] abs64"));
    }
    if mem[..2] == MOV_RAX && mem[10..12] == JMP_RAX {
        return Some((12, "mov rax,imm64; jmp rax"));
    }
    if mem[..2] == MOV_R11 && mem[10..13] == JMP_R11 {
        return Some((13, "mov r11,imm64; jmp r11"));
    }
    if mem[0] == 0x68 && mem[5..9] == MOV_RSP4 && mem[13] == 0xC3 {
        return Some((14, "push imm32; mov [rsp+4],imm32; ret"));
    }
    None
}

/// Where the detour at `addr` jumps to (first hop only).
pub fn jump_target(addr: usize, mem: &[u8]) -> Option<usize> {
    let u64_at = |o: usize| u64::from_le_bytes(mem[o..o + 8].try_into().unwrap()) as usize;
    let u32_at = |o: usize| u32::from_le_bytes(mem[o..o + 4].try_into().unwrap()) as usize;
    match classify(mem)?.1 {
        "jmp rel32" => Some((addr as isize + 5 + i32::from_le_bytes(mem[1..5].try_into().unwrap()) as isize) as usize),
        "jmp [rip+0] abs64" => Some(u64_at(6)),
        "mov rax,imm64; jmp rax" | "mov r11,imm64; jmp r11" => Some(u64_at(2)),
        "push imm32; mov [rsp+4],imm32; ret" => Some(u32_at(1) | (u32_at(9) << 32)),
        _ => None,
    }
}

/// Accept the in-memory window only if it is the disk window with a known jump written over its entry.
pub fn verify(mem: &[u8], disk: &[u8]) -> Result<&'static str, String> {
    if mem.len() < WINDOW || disk.len() < WINDOW {
        return Err("window too short".into());
    }
    let (n, kind) = classify(mem).ok_or_else(|| "entry bytes are not a known jump".to_string())?;
    for i in n..DETOUR_MAX {
        if mem[i] != disk[i] && mem[i] != 0x90 && mem[i] != 0xCC {
            return Err(format!("byte +{i:#x} after the jump is neither original nor filler"));
        }
    }
    for i in DETOUR_MAX..WINDOW {
        if mem[i] != disk[i] {
            return Err(format!("function body differs from the exe on disk at +{i:#x}"));
        }
    }
    Ok(kind)
}

pub struct Headers {
    pub stamp: u32,
    pub image_size: u32,
    /// first `.text`: (virtual address, virtual size, raw pointer, raw size)
    pub text: (usize, usize, usize, usize),
}

/// PE32+ headers from the first bytes of an image or file.
pub fn parse_headers(h: &[u8]) -> Option<Headers> {
    let u16_at = |o: usize| h.get(o..o + 2).map(|b| u16::from_le_bytes(b.try_into().unwrap()) as usize);
    let u32_at = |o: usize| h.get(o..o + 4).map(|b| u32::from_le_bytes(b.try_into().unwrap()));
    let nt = u32_at(0x3C)? as usize;
    if h.get(nt..nt + 4)? != b"PE\0\0".as_slice() {
        return None;
    }
    let nsec = u16_at(nt + 6)?;
    let opt = u16_at(nt + 20)?;
    let stamp = u32_at(nt + 8)?;
    let image_size = u32_at(nt + 24 + 56)?;
    for i in 0..nsec {
        let s = nt + 24 + opt + i * 40;
        if h.get(s..s + 5)? == b".text".as_slice() {
            let f = |o: usize| u32_at(s + o).map(|v| v as usize);
            return Some(Headers { stamp, image_size, text: (f(12)?, f(8)?, f(20)?, f(16)?) });
        }
    }
    None
}

/// The first `.text` of the exe on disk, read once per resolve() and only when a strict scan failed.
pub struct DiskText {
    pub rva: usize,
    pub bytes: Vec<u8>,
}

impl DiskText {
    /// Read only. Refuses a file whose build stamp or image size differs from the running module's.
    pub fn load(path: &Path, mem: &Headers) -> Result<DiskText, String> {
        let mut f = File::open(path).map_err(|e| format!("open {}: {e}", path.display()))?;
        let mut head = vec![0u8; 0x1000];
        f.read_exact(&mut head).map_err(|e| format!("read headers: {e}"))?;
        let h = parse_headers(&head).ok_or("no PE32+ .text header on disk")?;
        if h.stamp != mem.stamp || h.image_size != mem.image_size {
            return Err(format!("exe on disk is another build (stamp {:#x}/{:#x}, image {:#x}/{:#x})",
                               h.stamp, mem.stamp, h.image_size, mem.image_size));
        }
        let (va, vsize, rptr, rsize) = h.text;
        if va != mem.text.0 {
            return Err(format!(".text rva {va:#x} on disk, {:#x} in memory", mem.text.0));
        }
        let len = vsize.min(rsize);
        let mut bytes = vec![0u8; len];
        f.seek(SeekFrom::Start(rptr as u64)).map_err(|e| format!("seek: {e}"))?;
        f.read_exact(&mut bytes).map_err(|e| format!("read .text: {e}"))?;
        Ok(DiskText { rva: va, bytes })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const ABS: u64 = 0x7FF8_1234_5678;
    const PUSH: [u8; 14] = [0x68, 0x78, 0x56, 0x34, 0x12, 0xC7, 0x44, 0x24, 0x04, 0xF8, 0x7F, 0x00, 0x00, 0xC3];

    // Any body works: the logic only compares mem with disk.
    fn body() -> Vec<u8> {
        (0..WINDOW as u8).map(|i| i.wrapping_mul(37).wrapping_add(0x41)).collect()
    }

    fn hooked(j: &[u8]) -> Vec<u8> {
        let mut m = body();
        m[..j.len()].copy_from_slice(j);
        m
    }

    fn abs_jmp() -> Vec<u8> {
        let mut v = JMP_RIP_ABS.to_vec();
        v.extend_from_slice(&ABS.to_le_bytes());
        v
    }

    #[test]
    fn unhooked_window_is_not_a_detour() {
        let d = body();
        assert!(verify(&d, &d).is_err());
    }

    #[test]
    fn known_detours_are_accepted() {
        let d = body();
        assert_eq!(verify(&hooked(&[0xE9, 0x10, 0x20, 0x30, 0x00]), &d), Ok("jmp rel32"));
        assert_eq!(verify(&hooked(&abs_jmp()), &d), Ok("jmp [rip+0] abs64"));
        let mut rax = MOV_RAX.to_vec();
        rax.extend_from_slice(&ABS.to_le_bytes());
        rax.extend_from_slice(&JMP_RAX);
        rax.extend_from_slice(&[0xCC, 0xCC]); // int3 filler up to the cut instruction
        assert_eq!(verify(&hooked(&rax), &d), Ok("mov rax,imm64; jmp rax"));
        assert_eq!(verify(&hooked(&PUSH), &d), Ok("push imm32; mov [rsp+4],imm32; ret"));
    }

    #[test]
    fn unknown_edit_or_changed_body_is_refused() {
        let d = body();
        let mut m = d.clone();
        m[0] ^= 0xFF;
        assert!(verify(&m, &d).is_err());
        let mut m = hooked(&[0xE9, 0, 0, 0, 0]);
        m[30] ^= 1;
        assert!(verify(&m, &d).is_err());
        let mut m = hooked(&[0xE9, 0, 0, 0, 0]);
        m[7] = 0x00; // not original, not filler
        assert!(verify(&m, &d).is_err());
    }

    #[test]
    fn jump_targets() {
        let m = hooked(&[0xE9, 0xFB, 0xFF, 0xFF, 0xFF]); // rel -5: jumps to itself
        assert_eq!(jump_target(0x1000, &m), Some(0x1000));
        assert_eq!(jump_target(0x1000, &hooked(&abs_jmp())), Some(ABS as usize));
        assert_eq!(jump_target(0x1000, &hooked(&PUSH)), Some(ABS as usize));
    }

    #[test]
    fn headers_from_a_minimal_image() {
        let mut h = vec![0u8; 0x400];
        let nt = 0x80usize;
        h[0x3C..0x40].copy_from_slice(&(nt as u32).to_le_bytes());
        h[nt..nt + 4].copy_from_slice(b"PE\0\0");
        h[nt + 6..nt + 8].copy_from_slice(&1u16.to_le_bytes()); // 1 section
        h[nt + 8..nt + 12].copy_from_slice(&0x69E0_DC2Au32.to_le_bytes()); // stamp
        h[nt + 20..nt + 22].copy_from_slice(&0xF0u16.to_le_bytes()); // optional header size
        h[nt + 80..nt + 84].copy_from_slice(&0x7C5_D600u32.to_le_bytes()); // SizeOfImage (optional header + 56)
        let s = nt + 24 + 0xF0;
        h[s..s + 5].copy_from_slice(b".text");
        h[s + 8..s + 12].copy_from_slice(&0x2BB_3C00u32.to_le_bytes()); // virtual size
        h[s + 12..s + 16].copy_from_slice(&0x1000u32.to_le_bytes()); // virtual address
        h[s + 16..s + 20].copy_from_slice(&0x2BB_3C00u32.to_le_bytes()); // raw size
        h[s + 20..s + 24].copy_from_slice(&0x400u32.to_le_bytes()); // raw pointer
        let p = parse_headers(&h).unwrap();
        assert_eq!((p.stamp, p.image_size, p.text), (0x69E0_DC2A, 0x7C5_D600, (0x1000, 0x2BB_3C00, 0x400, 0x2BB_3C00)));
        h[nt] = b'X';
        assert!(parse_headers(&h).is_none());
    }
}
