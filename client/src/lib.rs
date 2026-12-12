//! Nightreign Archipelago client â€” milestone 0: event-flag discovery.
//!
//! Loaded into nightreign.exe (via me3 as a "native"). It:
//!  * finds CSEventFlagMan and the game's own GetEventFlag / SetEventFlag by byte pattern,
//!  * polls configured flag ranges and logs every change (with names, if a names file exists),
//!  * serves a tiny localhost HTTP API for reading/setting flags and snapshot/diff discovery.
//!
//! No external crates. Everything lives next to the DLL:
//!   nr_ap_client.ini        optional config (port, poll_ms, allow_write, watch=ranges)
//!   nr_ap_flag_names.tsv    optional "id<TAB>name" list used to annotate the log
//!   nr_ap_client.log        output log

mod credit;
mod overlay;
mod trial_skills;
mod claw_contact;
mod family_slots;
mod cocktail_hud;
mod sword_motion;
mod trance_hit;
mod necromancy;
mod prologue;

use std::collections::HashMap;
use std::ffi::c_void;
use std::fs::{File, OpenOptions};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

// ---------------------------------------------------------------- Win32 bits

#[link(name = "kernel32")]
unsafe extern "system" {
    fn GetModuleHandleW(name: *const u16) -> *mut c_void;
    fn GetModuleFileNameW(module: *mut c_void, buf: *mut u16, size: u32) -> u32;
    fn GetModuleHandleExW(flags: u32, name: *const u16, module: *mut *mut c_void) -> i32;
    fn DisableThreadLibraryCalls(module: *mut c_void) -> i32;
    fn ReadProcessMemory(process: *mut c_void, base: *const c_void, buf: *mut c_void, size: usize, read: *mut usize) -> i32;
    fn GetCurrentProcess() -> *mut c_void;
    fn VirtualQuery(addr: *const c_void, info: *mut MemInfo, len: usize) -> usize;
    fn VirtualAlloc(addr: *mut c_void, size: usize, kind: u32, protect: u32) -> *mut c_void;
    fn WriteProcessMemory(process: *mut c_void, base: *mut c_void, buf: *const c_void, size: usize, written: *mut usize) -> i32;
    fn VirtualProtect(addr: *mut c_void, size: usize, new_protect: u32, old_protect: *mut u32) -> i32;
    fn FlushInstructionCache(process: *mut c_void, base: *const c_void, size: usize) -> i32;
}

/// Overwrite a few bytes of game code (first code patch in this DLL: Deep of Night offline, 2026-11-27).
/// Only writes when the current bytes equal `expect`; returns false otherwise.
fn patch_code(addr: usize, expect: &[u8], new: &[u8]) -> bool {
    if addr < 0x10000 || expect.len() != new.len() {
        return false;
    }
    let cur = unsafe { std::slice::from_raw_parts(addr as *const u8, new.len()) };
    if cur == new {
        return true;
    }
    if cur != expect {
        return false;
    }
    let mut old = 0u32;
    unsafe {
        if VirtualProtect(addr as *mut c_void, new.len(), 0x40, &mut old) == 0 {
            return false;
        }
        std::ptr::copy_nonoverlapping(new.as_ptr(), addr as *mut u8, new.len());
        let mut tmp = 0u32;
        VirtualProtect(addr as *mut c_void, new.len(), old, &mut tmp);
        FlushInstructionCache(GetCurrentProcess(), addr as *const c_void, new.len());
    }
    true
}

/// Fault-tolerant write into our own process (param tables live in writable heap memory).
fn wr_u32(addr: usize, value: u32) -> bool {
    if addr < 0x10000 {
        return false;
    }
    let bytes = value.to_le_bytes();
    let mut n = 0usize;
    let ok = unsafe {
        WriteProcessMemory(GetCurrentProcess(), addr as *mut c_void, bytes.as_ptr() as *const c_void, 4, &mut n)
    };
    ok != 0 && n == 4
}

const MAX_MEMORY_READ: usize = 1 << 20;

/// Fault-tolerant reads of our own process memory (returns None instead of crashing).
fn rd_bytes(addr: usize, len: usize) -> Option<Vec<u8>> {
    if addr < 0x10000 || len == 0 || len > MAX_MEMORY_READ {
        return None;
    }
    let mut buf = vec![0u8; len];
    let mut n = 0usize;
    let ok = unsafe {
        ReadProcessMemory(GetCurrentProcess(), addr as *const c_void, buf.as_mut_ptr() as *mut c_void, len, &mut n)
    };
    (ok != 0 && n == len).then_some(buf)
}

#[repr(C)]
struct MemInfo {
    base: usize,
    alloc_base: usize,
    alloc_protect: u32,
    partition: u16,
    size: usize,
    state: u32,
    protect: u32,
    kind: u32,
}

/// Is this u32 a plausible dormant-power choice id? Weapons are base ids (category 0, id % 10000 == 0),
/// talismans 0x2xxxxxxx, passives 0x4xxxxxxx with a PermanentBuff id (8,000,000-8,999,999). Live-verified layouts:
/// Sentry's Torch 24070000, Thorned Whip 20020000, Guardian's Swordspear 18110000, PermanentBuffs 0x40000000|8xxxxxx.
fn orb_id_kind(v: u32) -> Option<&'static str> {
    match v >> 28 {
        // base id + affinity * 100 (live 2026-11-22: Guardian's Sacred Swordspear = 18110000 + 700)
        0 if (1_000_000..70_000_000).contains(&v) && v % 100 == 0 && (v % 10000) / 100 <= 12 => Some("weapon"),
        2 if (1000..10_000).contains(&(v & 0x0FFF_FFFF)) && v % 10 == 0 => Some("talisman"),
        4 if (8_000_000..9_000_000).contains(&(v & 0x0FFF_FFFF)) => Some("passive"),
        // talismans also appear raw in the menu list (live 2026-11-22, castle chest orb: 4050 / 3000 / 5060)
        0 if (1000..10_000).contains(&v) && v % 10 == 0 => Some("talisman"),
        _ => None,
    }
}

/// Dormant-power choice lists: 2 or 3 choice ids exactly 0x118 bytes apart (one per option), each preceded by
/// 0xFFFFFFFF, in private RW heap. Scans committed PAGE_READWRITE private regions (<= 64 MiB each) via
/// ReadProcessMemory (safe if freed mid-scan). Returns (address of option 1's id, ids; 0 = no 3rd option).
/// Live-mapped 2026-11-21/22 (weapon, talisman, passive orbs; a 2-option weapon orb: Highland Axe + Hammer).
fn orb_scan(max_hits: usize) -> Vec<(usize, [u32; 3])> {
    const STRIDE: usize = 0x118;
    let mut hits = Vec::new();
    let mut addr = 0x10000usize;
    let mut info = MemInfo { base: 0, alloc_base: 0, alloc_protect: 0, partition: 0, size: 0, state: 0, protect: 0, kind: 0 };
    while addr < 0x7FFF_FFFF_0000 && hits.len() < max_hits {
        if unsafe { VirtualQuery(addr as *const c_void, &mut info, std::mem::size_of::<MemInfo>()) } == 0 {
            break;
        }
        let (base, size) = (info.base, info.size.max(0x1000));
        // no size cap: live 2026-11-22 the list sat in a 160 MB heap block (reads are chunked anyway)
        if info.state == 0x1000 && info.protect == 0x04 && info.kind == 0x20000 && size <= (8usize << 30) {
            let mut off = 0usize;
            while off < size && hits.len() < max_hits {
                let len = (size - off).min(MAX_MEMORY_READ);
                if let Some(buf) = rd_bytes(base + off, len) {
                    let rd = |o: usize| u32::from_le_bytes([buf[o], buf[o + 1], buf[o + 2], buf[o + 3]]);
                    let mut i = 4usize;
                    while i + 2 * STRIDE + 4 <= buf.len() {
                        let a = rd(i);
                        if orb_id_kind(a).is_some() && rd(i - 4) == u32::MAX {
                            let b = rd(i + STRIDE);
                            let c = rd(i + 2 * STRIDE);
                            let b_ok = orb_id_kind(b).is_some() && rd(i + STRIDE - 4) == u32::MAX && a != b;
                            let c_ok = orb_id_kind(c).is_some() && rd(i + 2 * STRIDE - 4) == u32::MAX && c != a && c != b;
                            let at = base + off + i;
                            // the same list appears again 0x5C later (a second copy): keep the first only
                            let dup = hits.iter().any(|(h, ids): &(usize, [u32; 3])| ids[0] == a && ids[1] == b && at.abs_diff(*h) < 0x200);
                            if b_ok && !dup {
                                hits.push((at, [a, b, if c_ok { c } else { 0 }]));
                                if hits.len() >= max_hits {
                                    break;
                                }
                            }
                        }
                        i += 4;
                    }
                }
                off += len.saturating_sub(2 * STRIDE + 4).max(4); // overlap so a list spanning chunks is found
            }
        }
        addr = base + size;
    }
    hits
}

// ---------------------------------------------------------------- FMG text (in-memory message tables)
// FMG v2 (msg/*.msgbnd): +0x02 version 2, +0x08 = 1, +0x0C group count, +0x10 string count, +0x18 i64 offset of the
// string-offset table (= 0x28 + 16 * groups); groups {i32 first index, i32 first id, i32 last id, i32 pad} from
// +0x28; each string offset is an i64 from the FMG start (0 = no text). A table is identified by (group count,
// string count), e.g. GoodsName 98/2773, GoodsInfo 98/2769, GoodsCaption 79/2343 (1.03 data). Setting a text points
// the entry's offset at our own leaked UTF-16 buffer, so any length works and the original bytes stay untouched.

static FMG_CACHE: Mutex<Vec<((u32, u32), Vec<usize>)>> = Mutex::new(Vec::new());
static FMG_ORIGINAL: Mutex<Vec<(usize, u64)>> = Mutex::new(Vec::new());

/// `at` = the header's address in memory. Live 2026-11-22: once loaded, the game turns the header's string-table
/// offset (+0x18) into an absolute pointer (base + 0x28 + 16 * groups); the string offsets stay base-relative.
fn fmg_header_ok(buf: &[u8], i: usize, gc: u32, sc: u32, at: usize) -> bool {
    let u32at = |o: usize| u32::from_le_bytes([buf[o], buf[o + 1], buf[o + 2], buf[o + 3]]);
    let table = u32at(i + 24) as u64 + ((u32at(i + 28) as u64) << 32);
    let rel = 0x28 + 16 * gc as u64;
    buf[i..i + 4] == [0, 0, 2, 0]
        && buf[i + 8..i + 12] == [1, 0, 0, 0]
        && u32at(i + 12) == gc
        && u32at(i + 16) == sc
        && (table == rel || table == at as u64 + rel)
}

/// Find every loaded FMG with this (group count, string count) in committed private memory. Cached per signature;
/// cached hits are re-validated (header bytes) before use.
fn fmg_find(gc: u32, sc: u32) -> Vec<usize> {
    if let Some((_, v)) = FMG_CACHE.lock().unwrap().iter().find(|(k, _)| *k == (gc, sc)) {
        let valid: Vec<usize> = v.iter().copied()
            .filter(|&b| rd_bytes(b, 0x20).is_some_and(|h| fmg_header_ok(&h, 0, gc, sc, b)))
            .collect();
        if !valid.is_empty() {
            return valid;
        }
    }
    // Miss: one pass collects EVERY loaded FMG (all signatures), so the other tables are cache hits afterwards
    // (2026-11-22: was one 1.6 GB pass per signature, ~8 passes before the Bazaar menu had all its text).
    // FMG_SCAN serializes passes: a request that waited on another pass re-checks the cache first.
    let _pass = FMG_SCAN.lock().unwrap();
    if let Some((_, v)) = FMG_CACHE.lock().unwrap().iter().find(|(k, _)| *k == (gc, sc)) {
        if v.iter().any(|&b| rd_bytes(b, 0x20).is_some_and(|h| fmg_header_ok(&h, 0, gc, sc, b))) {
            return v.clone();
        }
    }
    let t0 = std::time::Instant::now();
    let found = match fmg_from_hints() {
        Some(f) => {
            log(&format!("fmg hints: {} tables in {} ms (no scan)", f.len(), t0.elapsed().as_millis()));
            f
        }
        None => {
            let (f, scanned) = fmg_scan_all();
            log(&format!("fmg scan: {} tables in {} ms ({} MB scanned)", f.len(), t0.elapsed().as_millis(),
                         scanned >> 20));
            fmg_save_hints(&f);
            f
        }
    };
    let mut cache = FMG_CACHE.lock().unwrap();
    cache.clear();
    for (k, b) in found {
        match cache.iter_mut().find(|(c, _)| *c == k) {
            Some((_, v)) => { if v.len() < 8 { v.push(b) } }
            None => cache.push((k, vec![b])),
        }
    }
    cache.iter().find(|(k, _)| *k == (gc, sc)).map(|(_, v)| v.clone()).unwrap_or_default()
}

static FMG_SCAN: Mutex<()> = Mutex::new(());

/// One pass over committed private read/write memory: every loaded FMG header ((group count, string count), addr).
/// Only the loaded layout (+0x18 = absolute pointer to base + 0x28 + 16 * groups) counts, so a stray file copy or
/// random bytes can't match; the 4-byte prefix test keeps the pass at memory speed.
fn fmg_scan_all() -> (Vec<((u32, u32), usize)>, usize) {
    let mut hits = Vec::new();
    let mut scanned = 0usize;
    let mut addr = 0x10000usize;
    let mut info = MemInfo { base: 0, alloc_base: 0, alloc_protect: 0, partition: 0, size: 0, state: 0, protect: 0, kind: 0 };
    while addr < 0x7FFF_FFFF_0000 {
        if unsafe { VirtualQuery(addr as *const c_void, &mut info, std::mem::size_of::<MemInfo>()) } == 0 {
            break;
        }
        let (base, size) = (info.base, info.size.max(0x1000));
        // Skip PAGE_GUARD (0x100), PAGE_NOCACHE (0x200) and PAGE_WRITECOMBINE (0x400): GPU-mapped upload memory
        // is uncached, very slow to read and never holds message tables (perf audit 2026-11-26).
        let readable = matches!(info.protect & 0xFF, 0x02 | 0x04 | 0x08) && info.protect & 0x700 == 0;
        // the msg tables sit in one big private heap block (1.6 GB live), so no size cap here
        if info.state == 0x1000 && readable && info.kind == 0x20000 && size <= (8usize << 30) {
            let mut off = 0usize;
            while off < size {
                let len = (size - off).min(MAX_MEMORY_READ);
                if (scanned + len) >> 28 != scanned >> 28 {
                    // every 256 MB: give the loading game its memory bandwidth back for a moment
                    std::thread::sleep(Duration::from_millis(1));
                }
                scanned += len;
                if let Some(buf) = rd_bytes(base + off, len) {
                    let u32at = |o: usize| u32::from_le_bytes([buf[o], buf[o + 1], buf[o + 2], buf[o + 3]]);
                    let mut i = 0usize;
                    while i + 0x20 <= buf.len() {
                        if buf[i..i + 4] == [0, 0, 2, 0] && buf[i + 8..i + 12] == [1, 0, 0, 0] {
                            let (gc, sc) = (u32at(i + 12), u32at(i + 16));
                            let at = base + off + i;
                            let table = u32at(i + 24) as u64 + ((u32at(i + 28) as u64) << 32);
                            if (1..=0x10000).contains(&gc) && sc <= 0x100000
                                && table == at as u64 + 0x28 + 16 * gc as u64
                                && !hits.iter().any(|&(_, a)| a == at) {
                                hits.push(((gc, sc), at));
                            }
                        }
                        i += 4;
                    }
                }
                off += len.saturating_sub(0x20).max(4);
            }
        }
        addr = base + size;
    }
    (hits, scanned)
}

/// Allocations of committed private memory: allocation base -> total size (contiguous regions sharing the base).
fn private_allocations() -> Vec<(usize, usize)> {
    let mut out: Vec<(usize, usize)> = Vec::new();
    let mut addr = 0x10000usize;
    let mut info = MemInfo { base: 0, alloc_base: 0, alloc_protect: 0, partition: 0, size: 0, state: 0, protect: 0, kind: 0 };
    while addr < 0x7FFF_FFFF_0000 {
        if unsafe { VirtualQuery(addr as *const c_void, &mut info, std::mem::size_of::<MemInfo>()) } == 0 {
            break;
        }
        if info.kind == 0x20000 && info.state != 0x10000 {
            match out.last_mut() {
                Some(last) if last.0 == info.alloc_base => last.1 = info.base + info.size - info.alloc_base,
                _ => out.push((info.alloc_base, info.base + info.size - info.alloc_base)),
            }
        }
        addr = info.base + info.size.max(0x1000);
    }
    out
}

/// fmg_hints.txt (next to the DLL): where the tables sat last time, as offsets inside their memory allocation
/// (identified by its size). The full heap scan took ~43 s live (2026-11-22), so the menu labels arrived a minute
/// after boot; with hints the next launch finds the tables in milliseconds. Wrong hints (game patch, different load
/// order) fail the header check, and the full scan runs and rewrites the file.
fn fmg_save_hints(found: &[((u32, u32), usize)]) {
    let allocs = private_allocations();
    let mut lines = Vec::new();
    for &((gc, sc), at) in found {
        if let Some(&(ab, sz)) = allocs.iter().find(|&&(ab, sz)| ab <= at && at < ab + sz) {
            lines.push(format!("{sz} {} {gc} {sc}", at - ab));
        }
    }
    if !lines.is_empty() {
        let _ = std::fs::write(dll_dir().join("fmg_hints.txt"), lines.join("\n") + "\n");
    }
}

fn fmg_from_hints() -> Option<Vec<((u32, u32), usize)>> {
    let text = std::fs::read_to_string(dll_dir().join("fmg_hints.txt")).ok()?;
    let hints: Vec<(usize, usize, u32, u32)> = text
        .lines()
        .filter_map(|l| {
            let f: Vec<&str> = l.split_whitespace().collect();
            if f.len() != 4 {
                return None;
            }
            Some((f[0].parse().ok()?, f[1].parse().ok()?, f[2].parse().ok()?, f[3].parse().ok()?))
        })
        .collect();
    if hints.is_empty() {
        return None;
    }
    let allocs = private_allocations();
    let mut found = Vec::new();
    for &(sz, off, gc, sc) in &hints {
        for &(ab, _) in allocs.iter().filter(|a| a.1 == sz) {
            let at = ab + off;
            if rd_bytes(at, 0x20).is_some_and(|h| fmg_header_ok(&h, 0, gc, sc, at)) {
                found.push(((gc, sc), at));
                break;
            }
        }
    }
    // all (or nearly all) must check out, else the layout changed: do the full scan instead
    (found.len() * 10 >= hints.len() * 9).then_some(found)
}

/// The Bazaar menu's fixed texts, written by the DLL itself at boot (2026-11-22): the menu-entry flags are saved
/// with the game, so the entries show as soon as the save loads, often before the AP client has synced and written
/// its labels ("?EventTextForTalk?"). Only EMPTY slots are filled, so anything the client already wrote stays.
/// Keep in sync with apworld talkmenu.LABELS / TITLES and shopap.labels(None, ...).
fn fmg_boot_defaults() -> usize {
    const TEXTS: &[((u32, u32), i32, &str)] = &[
        ((35, 743), 26100001, "Archipelago Armory"), ((35, 743), 26100002, "Archipelago Shop"),
        ((35, 743), 26100003, "Change Nightfarer"), ((35, 743), 26100004, "Weapons"),
        ((35, 743), 26100005, "Talismans"), ((35, 743), 26100006, "Items"),
        ((172, 2919), 2012, "Archipelago Armory"), ((172, 2919), 2013, "Archipelago Shop"),
        ((172, 2919), 2014, "Armory: Weapons"), ((172, 2919), 2015, "Armory: Talismans"),
        ((172, 2919), 2016, "Armory: Items"),
    ];
    let mut n = 0;
    let mut put = |(gc, sc): (u32, u32), id: i32, text: &str| {
        for base in fmg_find(gc, sc) {
            if matches!(fmg_get(base, id), Some(None)) && fmg_set(base, id, Some(text)) {
                n += 1;
            }
        }
    };
    for &(sig, id, text) in TEXTS {
        put(sig, id, text);
    }
    // AP shop placeholder goods 60-69 (the client renames them per slot once it has scouted the items)
    for id in 60..70 {
        put((98, 2773), id, "Archipelago Item");
        put((98, 2769), id, "An item from the multiworld.");
        put((79, 2343), id, "An item from the Archipelago multiworld.\nBuy it to send the check.");
    }
    n
}

/// Boot prescan (background, once): wait until the message tables are loaded (GoodsName present), so the first
/// menu that needs our text finds it already cached. Retries every 15 s for up to ~10 minutes, then gives up
/// (a /text request still scans on demand).
fn fmg_prescan_thread() {
    std::thread::sleep(std::time::Duration::from_secs(5));
    for _ in 0..120 {
        if !fmg_find(98, 2773).is_empty() {
            let n = FMG_CACHE.lock().unwrap().len();
            let w = fmg_boot_defaults();
            log(&format!("fmg prescan: {n} message tables cached, {w} default menu texts written"));
            return;
        }
        std::thread::sleep(std::time::Duration::from_secs(15));
    }
}

/// Address of the i64 string-offset slot for message `id` in the FMG at `base`, if the id has a slot.
fn fmg_slot(base: usize, id: i32) -> Option<usize> {
    let gc = rd_u32(base + 0x0C)? as usize;
    let sc = rd_u32(base + 0x10)? as usize;
    let so = rd_u64(base + 0x18)?;
    if gc == 0 || gc > 0x10000 || sc > 0x100000 {
        return None;
    }
    // Only the two layouts we know (file: relative; loaded: absolute pointer). Anything else = the table changed
    // under us: never compute a slot from it (Astra review 2026-11-22).
    let rel = 0x28 + 16 * gc;
    if so != rel && so != base + rel {
        return None;
    }
    let groups = rd_bytes(base + 0x28, gc * 16)?;
    for g in groups.chunks(16) {
        let at = |o: usize| i32::from_le_bytes([g[o], g[o + 1], g[o + 2], g[o + 3]]);
        let (index, first, last) = (at(0), at(4), at(8));
        if first <= id && id <= last {
            let idx = index.checked_add(id.checked_sub(first)?)?;
            if idx < 0 || idx as usize >= sc {
                return None; // a malformed group must not point us at an unrelated word
            }
            return Some(base + rel + idx as usize * 8);
        }
    }
    None
}

fn fmg_get(base: usize, id: i32) -> Option<Option<String>> {
    let slot = fmg_slot(base, id)?;
    let off = rd_u64(slot)? as i64;
    Some(if off == 0 { None } else { rd_wstr((base as i64).wrapping_add(off) as usize, 1024) })
}

/// Verify the text that occupied this slot before the first AP replacement. This also lets a
/// restarted companion identify its own previous replacement without trusting its display text.
fn fmg_original_text(base: usize, id: i32) -> Option<String> {
    let slot = fmg_slot(base, id)?;
    let original = FMG_ORIGINAL.lock().unwrap().iter().find(|(addr, _)| *addr == slot).map(|(_, off)| *off);
    let offset = match original { Some(off) => off as usize, None => rd_u64(slot)? };
    if offset == 0 { return None }
    rd_wstr(base.wrapping_add(offset), 1024)
}

/// Point message `id` at `text` (None = restore the original). Atomic 8-byte store when the slot is aligned and
/// writable, so the game never reads a torn offset.
fn fmg_set(base: usize, id: i32, text: Option<&str>) -> bool {
    let Some(slot) = fmg_slot(base, id) else { return false };
    let Some(cur) = rd_u64(slot) else { return false };
    let new = {
        let mut orig = FMG_ORIGINAL.lock().unwrap();
        let first = orig.iter().find(|(a, _)| *a == slot).map(|(_, v)| *v);
        if first.is_none() {
            orig.push((slot, cur as u64));
        }
        match text {
            Some(t) => {
                let w: Vec<u16> = t.encode_utf16().chain(std::iter::once(0)).collect();
                match fmg_near_store(base, &w) {
                    Some(p) => (p - base) as u64,
                    None => {
                        // fallback (no free memory above the table): anywhere on the heap. GoodsName accepts this;
                        // the passive tables don't (live 2026-11-22: "?PermanentBuffName?").
                        let p = Box::leak(w.into_boxed_slice()).as_ptr() as i64;
                        p.wrapping_sub(base as i64) as u64
                    }
                }
            }
            None => first.unwrap_or(cur as u64),
        }
    };
    let mut info = MemInfo { base: 0, alloc_base: 0, alloc_protect: 0, partition: 0, size: 0, state: 0, protect: 0, kind: 0 };
    let rw = unsafe { VirtualQuery(slot as *const c_void, &mut info, std::mem::size_of::<MemInfo>()) } != 0
        && info.protect & 0xFF == 0x04;
    if rw && slot % 8 == 0 {
        unsafe { (*(slot as *const std::sync::atomic::AtomicU64)).store(new, Ordering::SeqCst) };
        true
    } else {
        let bytes = new.to_le_bytes();
        let mut n = 0usize;
        let ok = unsafe {
            WriteProcessMemory(GetCurrentProcess(), slot as *mut c_void, bytes.as_ptr() as *const c_void, 8, &mut n)
        };
        ok != 0 && n == 8
    }
}

/// Per-table text arena ABOVE the FMG (base, next free byte, end). Replacement strings go here so their offset is
/// positive and small, and the header's file size (+0x04) is raised to cover them: the passive name lookup showed
/// "?PermanentBuffName?" for strings stored far away on the heap (live 2026-11-22), presumably a bounds check.
static FMG_ARENA: Mutex<Vec<(usize, usize, usize)>> = Mutex::new(Vec::new());

fn fmg_near_store(base: usize, w: &[u16]) -> Option<usize> {
    let need = (w.len() * 2 + 15) & !15;
    let mut arenas = FMG_ARENA.lock().unwrap();
    let slot = arenas.iter().position(|a| a.0 == base && a.2 - a.1 >= need);
    let at = match slot {
        Some(i) => i,
        None => {
            // first free 64 KiB-aligned region above the table, within 1.5 GB (offsets stay well inside i32)
            let mut addr = (base + 0xFFFF) & !0xFFFF;
            let limit = base + 0x6000_0000;
            let mut info = MemInfo { base: 0, alloc_base: 0, alloc_protect: 0, partition: 0, size: 0, state: 0, protect: 0, kind: 0 };
            let mut got = 0usize;
            while addr < limit {
                if unsafe { VirtualQuery(addr as *const c_void, &mut info, std::mem::size_of::<MemInfo>()) } == 0 {
                    break;
                }
                let start = (info.base + 0xFFFF) & !0xFFFF;
                if info.state == 0x10000 && info.base + info.size >= start + 0x10000 {
                    let p = unsafe { VirtualAlloc(start as *mut c_void, 0x10000, 0x3000, 0x04) } as usize;
                    if p != 0 {
                        got = p;
                        break;
                    }
                }
                addr = info.base + info.size.max(0x1000);
            }
            if got == 0 {
                return None;
            }
            arenas.push((base, got, got + 0x10000));
            arenas.len() - 1
        }
    };
    let p = arenas[at].1;
    arenas[at].1 += need;
    drop(arenas);
    unsafe { std::ptr::copy_nonoverlapping(w.as_ptr(), p as *mut u16, w.len()) };
    // cover the string with the header's file size (i32 at +0x04), if that field looks like one
    let end = (p + need - base) as u64;
    if let Some(size) = rd_u32(base + 4) {
        if (0x28..0x4000_0000).contains(&size) && end > size as u64 && end < 0x7FFF_0000 {
            let bytes = (end as u32).to_le_bytes();
            let mut n = 0usize;
            unsafe { WriteProcessMemory(GetCurrentProcess(), (base + 4) as *mut c_void, bytes.as_ptr() as *const c_void, 4, &mut n) };
        }
    }
    Some(p)
}

/// %XX and '+' decoding for query values (UTF-8).
fn url_decode(s: &str) -> String {
    let b = s.as_bytes();
    let mut out = Vec::with_capacity(b.len());
    let mut i = 0;
    while i < b.len() {
        match b[i] {
            b'+' => out.push(b' '),
            b'%' if i + 2 < b.len() => {
                match u8::from_str_radix(std::str::from_utf8(&b[i + 1..i + 3]).unwrap_or("zz"), 16) {
                    Ok(v) => {
                        out.push(v);
                        i += 2;
                    }
                    Err(_) => out.push(b'%'),
                }
            }
            c => out.push(c),
        }
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

fn json_str(s: &str) -> String {
    let mut o = String::with_capacity(s.len() + 2);
    o.push('"');
    for c in s.chars() {
        match c {
            '"' => o.push_str("\\\""),
            '\\' => o.push_str("\\\\"),
            '\n' => o.push_str("\\n"),
            c if (c as u32) < 0x20 => o.push_str(&format!("\\u{:04x}", c as u32)),
            c => o.push(c),
        }
    }
    o.push('"');
    o
}

/// Read a PE section in bounded chunks and keep matches across chunk boundaries visible.
fn read_section(start: usize, size: usize) -> Option<Vec<u8>> {
    if size == 0 {
        return None;
    }
    let mut bytes = Vec::with_capacity(size);
    for offset in (0..size).step_by(MAX_MEMORY_READ) {
        let len = (size - offset).min(MAX_MEMORY_READ);
        bytes.extend(rd_bytes(start + offset, len)?);
    }
    Some(bytes)
}
fn rd_u64(addr: usize) -> Option<usize> {
    rd_bytes(addr, 8).map(|b| u64::from_le_bytes(b.try_into().unwrap()) as usize)
}
fn rd_u32(addr: usize) -> Option<u32> {
    rd_bytes(addr, 4).map(|b| u32::from_le_bytes(b.try_into().unwrap()))
}
fn rd_u16(addr: usize) -> Option<u16> {
    rd_bytes(addr, 2).map(|b| u16::from_le_bytes(b.try_into().unwrap()))
}
fn rd_wstr(addr: usize, max_chars: usize) -> Option<String> {
    let b = rd_bytes(addr, max_chars * 2)?;
    let w: Vec<u16> = b.chunks(2).map(|c| u16::from_le_bytes([c[0], c[1]])).take_while(|&c| c != 0).collect();
    Some(String::from_utf16_lossy(&w))
}

// ---------------------------------------------------------------- params (SoloParamRepository)
// Layout from the Hexinton table's ParamPatcher: repo + i*72 + 0x88 -> header; header+24 -> wide name;
// [[header+0x80]+0x80] -> table. Table: u16 row count at +0x0A; row i at +0x40 + 24*i = (u32 id, .., u64 data offset at +8).

struct ParamTable {
    name: String,
    table: usize,
    rows: usize,
    row_size: usize,
}

fn param_tables() -> Vec<ParamTable> {
    let Some(game) = GAME.get() else { return Vec::new() };
    let Some(repo) = rd_u64(game.param_repo_global) else { return Vec::new() };
    let mut out = Vec::new();
    for i in 0..400usize {
        let Some(hdr) = rd_u64(repo + i * 72 + 0x88) else { continue };
        let Some(name) = rd_u64(hdr + 24).and_then(|p| rd_wstr(p, 64)) else { continue };
        if name.len() < 4 || !name.chars().all(|c| c.is_ascii_alphanumeric() || c == '_') {
            continue;
        }
        let Some(table) = rd_u64(hdr + 0x80).and_then(|p| rd_u64(p + 0x80)) else { continue };
        let rows = rd_u16(table + 0x0A).unwrap_or(0) as usize;
        let off0 = rd_u64(table + 0x40 + 8).unwrap_or(0);
        let off1 = if rows > 1 { rd_u64(table + 0x40 + 24 + 8).unwrap_or(0) } else { 0 };
        let row_size = if off1 > off0 { off1 - off0 } else { 0 };
        out.push(ParamTable { name, table, rows, row_size });
    }
    out
}

// ---------------------------------------------------------------- RTTI singleton lookup (for CSFlipper)
// MSVC RTTI: TypeDescriptor = {vftable ptr, spare, ".?AV...@@"}; CompleteObjectLocator = {sig=1, off=0, cdOff,
// TD rva, CHD rva, self rva}; vtable[-1] = &COL. We find the class's vtable, then a global holding an instance.

fn sections(base: usize) -> Vec<(String, usize, usize)> {
    let mut out = Vec::new();
    let Some(e_lfanew) = rd_u32(base + 0x3C) else { return out };
    let nt = base + e_lfanew as usize;
    let nsec = rd_u16(nt + 6).unwrap_or(0) as usize;
    let opt = rd_u16(nt + 20).unwrap_or(0) as usize;
    for i in 0..nsec {
        let s = nt + 24 + opt + i * 40;
        let name = rd_bytes(s, 8).map(|b| String::from_utf8_lossy(&b).trim_end_matches('\0').to_string());
        if let (Some(name), Some(vsize), Some(vaddr)) = (name, rd_u32(s + 8), rd_u32(s + 12)) {
            out.push((name, base + vaddr as usize, vsize as usize));
        }
    }
    out
}

fn find_singleton(base: usize, type_name: &str) -> Option<(usize, usize)> {
    let secs = sections(base);
    let find_sec = |n: &str| secs.iter().filter(|s| s.0 == n).cloned().collect::<Vec<_>>();
    let needle = type_name.as_bytes();
    // 1. TypeDescriptor (name lives in .data)
    let mut td = None;
    for (_, start, size) in find_sec(".data") {
        let data = read_section(start, size).unwrap_or_default();
        if let Some(i) = data.windows(needle.len()).position(|w| w == needle) {
            td = Some(start + i - 0x10);
            break;
        }
    }
    let td_rva = (td? - base) as u32;
    // 2. Complete object locator in .rdata, 3. vtable = qword after a pointer to the COL
    let rdata = find_sec(".rdata");
    let (rstart, rsize) = rdata.first().map(|s| (s.1, s.2))?;
    let r = read_section(rstart, rsize)?;
    let u32_at = |i: usize| u32::from_le_bytes(r[i..i + 4].try_into().unwrap());
    let col = (0..r.len().saturating_sub(24)).step_by(4)
        .find(|&i| u32_at(i) == 1 && u32_at(i + 4) == 0 && u32_at(i + 12) == td_rva)
        .map(|i| rstart + i)?;
    let vtable = (0..r.len().saturating_sub(8)).step_by(8)
        .find(|&i| u64::from_le_bytes(r[i..i + 8].try_into().unwrap()) as usize == col)
        .map(|i| rstart + i + 8)?;
    // 4. A global in .data that points at an object whose first qword is the vtable
    for (_, start, size) in find_sec(".data") {
        let data = read_section(start, size).unwrap_or_default();
        for i in (0..data.len().saturating_sub(8)).step_by(8) {
            let p = u64::from_le_bytes(data[i..i + 8].try_into().unwrap()) as usize;
            if p > 0x10000 && p % 8 == 0 && p != vtable && rd_u64(p) == Some(vtable) {
                return Some((start + i, vtable));
            }
        }
    }
    None
}

/// Address of the local player's HP field (max HP is +4), per the Hexinton table:
/// [[[[WorldChrMan] + 0x174E8] + 0x1B8] + 0] + 0x140. None when no character is loaded.
fn player_hp_addr(game: &Game) -> Option<usize> {
    let wcm = rd_u64(game.world_chr_man_global)?;
    let player = rd_u64(wcm + 0x174E8)?;
    let modules = rd_u64(player + 0x1B8)?;
    let data = rd_u64(modules)?;
    (data > 0x10000).then_some(data + 0x140)
}

/// Character skill / ultimate art cooldowns (Hexinton table "[ Abilities"): module =
/// [[[[WorldChrMan] + 0x174E8] + 0x1B8] + 0x148]; floats +0x14 ult current, +0x18 ult max, +0x28 skill current,
/// +0x2C skill max; byte +0x20 "hasSkill?". Which end of "current" means ready is unverified, so a lock holds
/// current at 0 or at max (mode 1 / 2) and the AP client picks the mode once that's confirmed live.
fn ability_module(game: &Game) -> Option<usize> {
    let wcm = rd_u64(game.world_chr_man_global)?;
    let player = rd_u64(wcm + 0x174E8)?;
    let modules = rd_u64(player + 0x1B8)?;
    let m = rd_u64(modules + 0x148)?;
    (m > 0x10000).then_some(m)
}

static SKILL_LOCK: std::sync::atomic::AtomicU8 = std::sync::atomic::AtomicU8::new(0); // 0 off, 1 hold 0, 2 hold max
static ULT_LOCK: std::sync::atomic::AtomicU8 = std::sync::atomic::AtomicU8::new(0);

fn ability_lock_thread() {
    loop {
        let (s, u) = (SKILL_LOCK.load(Ordering::Relaxed), ULT_LOCK.load(Ordering::Relaxed));
        if s != 0 || u != 0 {
            if let Some(m) = GAME.get().and_then(ability_module) {
                for (mode, cur, max) in [(s, 0x28usize, 0x2Cusize), (u, 0x14, 0x18)] {
                    if mode == 0 {
                        continue;
                    }
                    if mode == 3 {
                        // "flag": hold the skill's ready byte (+0x20) at 0. Live-verified 2026-11-21 (Wylder): the
                        // cooldown loops forever and the skill never fires. (Holding the float at max does NOT.)
                        if cur == 0x28 {
                            wr_u8(m + 0x20, 0);
                        }
                        continue;
                    }
                    let target = if mode == 1 { 0.0f32 } else { rd_u32(m + max).map(f32::from_bits).unwrap_or(0.0) };
                    if target.is_finite() {
                        wr_u32(m + cur, target.to_bits());
                    }
                }
            }
        }
        std::thread::sleep(Duration::from_millis(50));
    }
}

/// Local player position. Live-verified 2026-11-21 (pattern 1 expedition, matched a ruins POI within 18 m):
/// local xyz = [[[WorldChrMan] + 0x174E8] + 0x1B8] + 0x68 (physics module) + 0x70, in tile-local metres;
/// the current map tile id is at player + 0x38, bytes [_, ZZ, XX, AA] (e.g. m60_44_38 = [00, 38, 44, 60]).
/// World position on the area-60 grid = XX*256 + x, ZZ*256 + z (same frame as SmallBaseAndSpotAttachPoint).
struct PlayerPos {
    local: [f32; 3],
    area: u8,
    grid_x: u8,
    grid_z: u8,
    lod: u8, // Raw map variant and tile detail byte. Keep the full value in /player and sample keys.
    /// The floating origin's offset (player + 0x80 x / + 0x88 z, live 2026-11-22): the local position resets
    /// towards 0 whenever it gets ~32 m from its origin, and this offset moves by the same amount (steps of 8 m),
    /// so local - origin is a smooth position in a frame fixed for the whole expedition (also inside POI
    /// interiors). None when unreadable.
    origin: Option<[f32; 2]>,
}

impl PlayerPos {
    fn is_full_size_tile(&self) -> bool {
        // The Crater reports 0x20/21/22 where base terrain reports 0x00/01/02.
        // Only the low nibble encodes tile detail. Coarse grid indices are divided by 2 or 4.
        self.area == 60 && self.lod & 0x0f == 0
    }

    /// True when this reading is on the open-world grid (area 60), i.e. a live position can be derived.
    fn world_xz(&self) -> Option<(f32, f32)> {
        (self.area == 60).then(|| (self.grid_x as f32 * 256.0 + self.local[0], self.grid_z as f32 * 256.0 + self.local[2]))
    }
}

/// Frame tracking for world_now (one lock: the overlay, the watcher and /player all call it).
struct Track {
    /// Last open-world (area 60) position. Inside a POI interior (church, ruins cellar, castle...) the player is on
    /// another map id; the last outside position (the entrance) stands in for it. Live 2026-11-21: church flask
    /// pickups logged "position unknown" for exactly this reason. Cleared in the Roundtable (area 10/11) so a
    /// stale position never carries into the next expedition.
    last: Option<(f32, f32)>,
    /// The tile the local position currently counts from.
    frame: Option<(u8, u8)>,
    /// The last distinct game sample (local position bits + map id), so repeated calls on one sample count once.
    sample: Option<([u32; 3], [u8; 4])>,
    /// A big jump nothing explains (respawn, warp): its tile and position, distinct samples seen, first seen, and
    /// whether it started with a teleport of the locals (then continuity waits until it's settled).
    pending: Option<((u8, u8), (f32, f32), u32, Instant, bool)>,
    /// The frame disagrees with a normal reported tile: since when, distinct samples since.
    disagree: Option<(Instant, u32, (u8, u8))>, // + the contrary tile it counts for (restart on change)
    /// The previous normal-id sample's local x/z (a sudden jump of the locals themselves = a teleport).
    prev_local: Option<(f32, f32)>,
}

const TRACK_NEW: Track = Track { last: None, frame: None, sample: None, pending: None, disagree: None, prev_local: None };
static TRACK: std::sync::Mutex<Track> = std::sync::Mutex::new(TRACK_NEW);

/// A loaded field/interior can lack a position until the tracker sees its first full-size tile.
#[derive(Clone, Copy)]
pub(crate) enum MapPlayer {
    Inactive,
    Unavailable,
    Locating,
    Located(f32, f32),
}

pub(crate) fn minimap_player() -> MapPlayer {
    let Some(p) = GAME.get().and_then(player_pos) else { return MapPlayer::Unavailable };
    match tracked_world(&p) {
        Some((x, z)) => MapPlayer::Located(x, z),
        None if matches!(p.area, 10 | 11) => MapPlayer::Inactive,
        None => MapPlayer::Locating,
    }
}

fn world_now(game: &Game) -> Option<(f32, f32)> {
    tracked_world(&player_pos(game)?)
}

fn tracked_world(p: &PlayerPos) -> Option<(f32, f32)> {
    let fallback = track_step(&mut TRACK.lock().unwrap(), p, Instant::now());
    anchor_step(&mut ANCHOR.lock().unwrap(), p).or(fallback)
}

/// The expedition frame's anchor tile (see PlayerPos::origin): world = anchor * 256 + (local - origin), the same
/// frame as SmallBaseAndSpotAttachPoint / map_data. Live 2026-11-22 (run9, 2 600 samples): the frame stayed
/// anchored to the tile the expedition started on, through tile crossings, a church interior and the spirit bird.
struct Anchor {
    tile: Option<(i32, i32)>,
    /// A different anchor seen in a row (distinct samples), in case the game ever re-anchors the frame.
    other: Option<((i32, i32), u32)>,
    sample: Option<[u32; 5]>,
}

static ANCHOR: std::sync::Mutex<Anchor> = std::sync::Mutex::new(Anchor { tile: None, other: None, sample: None });

/// Votes come from normal 256 m tile readings whose expedition-frame position is well inside a tile (the reported
/// id lags near borders): anchor = reported tile - round(frame position / 256).
fn anchor_step(a: &mut Anchor, p: &PlayerPos) -> Option<(f32, f32)> {
    if p.area == 10 || p.area == 11 {
        *a = Anchor { tile: None, other: None, sample: None };
        return None;
    }
    let o = p.origin?;
    let (fx, fz) = (p.local[0] - o[0], p.local[2] - o[1]);
    // the reported map is part of the sample: a coarse -> normal id change while standing still must still vote
    let map = u32::from_le_bytes([p.lod, p.grid_z, p.grid_x, p.area]);
    let key = [p.local[0].to_bits(), p.local[2].to_bits(), o[0].to_bits(), o[1].to_bits(), map];
    let fresh = a.sample != Some(key);
    a.sample = Some(key);
    if fresh && p.is_full_size_tile() {
        let (tx, tz) = (fx / 256.0, fz / 256.0);
        if (tx - tx.round()).abs() < 0.35 && (tz - tz.round()).abs() < 0.35 {
            let est = (p.grid_x as i32 - tx.round() as i32, p.grid_z as i32 - tz.round() as i32);
            match a.tile {
                None => a.tile = Some(est),
                Some(t) if t == est => a.other = None,
                Some(_) => {
                    let n = match a.other {
                        Some((e, n)) if e == est => n + 1,
                        _ => 1,
                    };
                    if n >= 10 {
                        a.tile = Some(est);
                        a.other = None;
                    } else {
                        a.other = Some((est, n));
                    }
                }
            }
        }
    }
    if a.other.is_some() {
        return None; // The full-size tile disagrees. Let the independent continuity tracker try while voting again.
    }
    let t = a.tile?;
    Some((t.0 as f32 * 256.0 + fx, t.1 as f32 * 256.0 + fz))
}

/// One reading of the player position -> the world position (pure; unit-tested below).
/// The reported tile (player + 0x38) and the frame of the local position don't always agree (live trace
/// 2026-11-22, 477 samples): the id flips to the next tile (or to a coarse id like m60_10_09_02) while the locals
/// still count from the previous tile; it catches up later. So the frame is tracked by continuity: of "last frame"
/// and "reported tile" (normal ids only), take whichever lands nearest the last position.
/// Two ways out of a wrong frame (live run9 2026-11-22: a wrong frame from the expedition start was kept all run,
/// so the mini-map marker sat far off and two church pickups were "away from any church"):
/// - a jump nothing explains (respawn, warp) is believed once it holds for 4 distinct samples or 1 s;
/// - a frame that keeps disagreeing with a normal reported tile while the player moves (5 s and 15 distinct
///   samples) gives way to the reported tile. The border lag the continuity rule exists for is short.
/// Repeated calls on one game sample don't count as new readings (Astra's review: several readers call this).
fn track_step(tr: &mut Track, p: &PlayerPos, now: Instant) -> Option<(f32, f32)> {
    if p.area == 10 || p.area == 11 {
        *tr = TRACK_NEW;
        return None;
    }
    if p.area != 60 {
        return if tr.pending.is_some() { None } else { tr.last }; // an established POI entrance only
    }
    let key = (p.local.map(f32::to_bits), [p.lod, p.grid_z, p.grid_x, p.area]);
    let fresh = tr.sample != Some(key);
    tr.sample = Some(key);
    let at = |g: (u8, u8)| (g.0 as f32 * 256.0 + p.local[0], g.1 as f32 * 256.0 + p.local[2]);
    let reported = p.is_full_size_tile().then_some((p.grid_x, p.grid_z));
    // Walking moves the locals smoothly, except a rebase onto the next tile (about +-256 m on an axis). Any other
    // big jump of the locals is a teleport (respawn, warp) even if the old frame happens to land near the last
    // position (Astra's review), so it goes through the confirmation path below instead of continuity.
    let mut teleport = false;
    if reported.is_some() {
        if let (Some(q), true) = (tr.prev_local, fresh) {
            let (dx, dz) = (p.local[0] - q.0, p.local[2] - q.1);
            let step_or_rebase = |d: f32| d.abs() < 80.0 || (d.abs() - 256.0).abs() < 80.0;
            teleport = dx.hypot(dz) > 80.0 && !(step_or_rebase(dx) && step_or_rebase(dz));
        }
        tr.prev_local = Some((p.local[0], p.local[2]));
    }
    // A border flip only ever reports a neighbouring tile; a reported tile 2+ tiles from the frame is a teleport.
    if let (Some(g), Some(f)) = (reported, tr.frame) {
        teleport |= (g.0 as i32 - f.0 as i32).abs() > 1 || (g.1 as i32 - f.1 as i32).abs() > 1;
    }
    let mut cands: Vec<(u8, u8)> = Vec::new();
    if let Some(f) = tr.frame {
        cands.push(f);
    }
    if let Some(g) = reported {
        cands.push(g);
    }
    if cands.is_empty() {
        return tr.last; // coarse id before any normal reading: no frame yet
    }
    let dist = |w: (f32, f32), l: (f32, f32)| (l.0 - w.0).hypot(l.1 - w.1);
    let best = match tr.last {
        Some(l) => *cands.iter().min_by(|x, y| dist(at(**x), l).total_cmp(&dist(at(**y), l))).unwrap(),
        None => *cands.last().unwrap(),
    };
    let w = at(best);
    let teleporting = teleport || tr.pending.is_some_and(|q| q.4);
    if tr.last.is_none_or(|l| dist(w, l) <= 150.0) && !teleporting {
        tr.pending = None;
        tr.frame = Some(best);
        tr.last = Some(w);
        match reported {
            Some(g) if g != best => {
                // count only consistent evidence for the SAME contrary tile (Astra's review: alternating
                // neighbours could promote whichever came last)
                let (since, n) = match tr.disagree {
                    Some((since, n, t)) if t == g => (since, n),
                    _ => (now, 0),
                };
                let n = n + fresh as u32;
                if n >= 15 && now.duration_since(since) >= Duration::from_secs(5) {
                    tr.disagree = None;
                    tr.frame = Some(g);
                    tr.last = Some(at(g));
                } else {
                    tr.disagree = Some((since, n, g));
                }
            }
            Some(_) => tr.disagree = None,
            None => {} // coarse id: no evidence either way
        }
        return tr.last;
    }
    let Some(g) = reported else {
        return None; // a far jump on a coarse id: wait for a full-size reading
    };
    let wg = at(g);
    let (n, since, tele) = match tr.pending {
        // same tile (or same spot) as the pending jump: one more confirmation
        Some((pg, q, n, since, tele)) if pg == g || dist(q, wg) < 30.0 => (n + fresh as u32, since, tele || teleport),
        _ => (1, now, teleport),
    };
    if n >= 4 || now.duration_since(since) >= Duration::from_secs(1) {
        tr.pending = None;
        tr.disagree = None;
        tr.frame = Some(g);
        tr.last = Some(wg); // a real warp / respawn
    } else {
        tr.pending = Some((g, wg, n, since, tele));
        return None; // never attribute a pickup after a warp to the departed site
    }
    tr.last
}

#[cfg(test)]
mod deepnight_tests {
    use super::*;

    #[test]
    fn card_patch_sits_on_the_jne_after_the_online_call() {
        let pat = parse_pattern(DON_CARD_PATTERN);
        assert_eq!(pat[0], Some(0xE8));
        assert_eq!(&pat[5..7], &[Some(0x84), Some(0xC0)]); // test al,al
        assert_eq!(&pat[DON_CARD_OFFSET..DON_CARD_OFFSET + 2], &[Some(0x75), Some(0x26)]); // jne show
        // The row-100 hide (cmp [rax+10h],100; jne; xor dl,dl) and the show/hide call follow.
        let tail = parse_pattern("83 78 10 64 75 04 32 D2 EB 02 B2 01 48 8D 8E 18 20 00 00 E8");
        assert!(pat.windows(tail.len()).any(|w| w == tail.as_slice()));
        // 0x9e889c + 7 + 2 + 0x26 = 0x9e88cb, the `mov dl,1` (show) in the static trace.
        assert_eq!(0x9e889c + DON_CARD_OFFSET + 2 + 0x26, 0x9e88cb);
    }

    #[test]
    fn nightlord_and_earth_tables_match_the_game_data() {
        assert_eq!(NIGHTLORD_NAMES[4], "Libra");
        assert_eq!(NIGHTLORD_NAMES[8], "Harmonia");
        assert_eq!(EARTH_FLAGS[1], (7602, "The Crater"));
        assert_eq!(EARTH_FLAGS[3], (7604, "Great Hollow"));
    }
}

#[cfg(test)]
mod track_tests {
    use super::*;

    fn pos(x: u8, z: u8, lod: u8, lx: f32, lz: f32) -> PlayerPos {
        PlayerPos { local: [lx, 0.0, lz], area: 60, grid_x: x, grid_z: z, lod, origin: None }
    }

    #[test]
    fn crater_track_and_anchor_survive_entry_to_a_church() {
        // Run19 approached pattern 29's Inner South church over m60_44_37_32 before entering m41_00_03_08.
        let now = Instant::now();
        let mut track = TRACK_NEW;
        let mut anchor = Anchor { tile: None, other: None, sample: None };
        let entrance = (11212.0, 9396.0);
        let mut sample = pos(44, 37, 32, entrance.0 - 44.0 * 256.0, entrance.1 - 37.0 * 256.0);
        sample.origin = Some([0.0, 0.0]);
        for coarse in [pos(22, 19, 33, 0.0, 0.0), pos(10, 9, 34, 0.0, 0.0)] {
            assert_eq!(track_step(&mut track, &coarse, now), None);
            assert_eq!(anchor_step(&mut anchor, &coarse), None);
        }
        assert_eq!(track_step(&mut track, &sample, now), Some(entrance));
        assert_eq!(anchor_step(&mut anchor, &sample), Some(entrance));
        sample.area = 41;
        sample.grid_x = 0;
        sample.grid_z = 3;
        sample.lod = 8;
        assert_eq!(track_step(&mut track, &sample, now), Some(entrance));
        assert_eq!(anchor_step(&mut anchor, &sample), Some(entrance));
    }

    #[test]
    fn walks_across_a_border_with_a_lagging_id() {
        let mut t = TRACK_NEW;
        let t0 = Instant::now();
        assert_eq!(track_step(&mut t, &pos(44, 38, 0, 250.0, 100.0), t0), Some((44.0 * 256.0 + 250.0, 38.0 * 256.0 + 100.0)));
        // id flips to 45 while the locals still count from 44 (x 258): continuity keeps 44
        let w = track_step(&mut t, &pos(45, 38, 0, 258.0, 100.0), t0).unwrap();
        assert!((w.0 - (44.0 * 256.0 + 258.0)).abs() < 0.1, "{w:?}");
        // locals rebase onto 45 (x 3): continuity picks 45
        let w = track_step(&mut t, &pos(45, 38, 0, 3.0, 100.0), t0).unwrap();
        assert!((w.0 - (45.0 * 256.0 + 3.0)).abs() < 0.1, "{w:?}");
    }

    #[test]
    fn a_wrong_start_frame_is_corrected_while_moving() {
        let mut t = TRACK_NEW;
        let t0 = Instant::now();
        // the first reading came with a wrong id (coarse transition at the drop): frame 41 instead of 43
        track_step(&mut t, &pos(41, 36, 0, 100.0, 100.0), t0);
        // from now on the id says 43, locals agree with 43, the player walks; the old code kept 41 forever
        let mut w = None;
        for i in 0..80 {
            let ti = t0 + Duration::from_millis(100 * i);
            w = track_step(&mut t, &pos(43, 36, 0, 100.0 + i as f32 * 0.5, 100.0), ti);
        }
        let w = w.unwrap();
        assert!((w.0 - (43.0 * 256.0 + 139.5)).abs() < 0.1, "not corrected: {w:?}");
    }

    #[test]
    fn a_wrong_neighbour_frame_is_corrected_after_a_few_seconds_of_walking() {
        let mut t = TRACK_NEW;
        let t0 = Instant::now();
        track_step(&mut t, &pos(42, 36, 0, 100.0, 100.0), t0); // wrong by one tile
        let mut w = None;
        for i in 0..40 {
            // 4 s of walking: not yet (the border lag window is short, but not this short)
            w = track_step(&mut t, &pos(43, 36, 0, 100.0 + i as f32, 100.0), t0 + Duration::from_millis(100 * i));
        }
        assert!((w.unwrap().0 - (42.0 * 256.0 + 139.0)).abs() < 0.1);
        for i in 40..70 {
            // interleaved coarse readings don't reset the evidence
            let lod = if i % 5 == 0 { 2 } else { 0 };
            w = track_step(&mut t, &pos(43, 36, lod, 100.0 + i as f32, 100.0), t0 + Duration::from_millis(100 * i));
        }
        assert!((w.unwrap().0 - (43.0 * 256.0 + 169.0)).abs() < 0.1, "{w:?}");
    }

    #[test]
    fn expedition_frame_from_the_floating_origin() {
        // run9 samples: start tile 43_37, local wraps while the origin moves; the world position stays smooth
        let mut a = Anchor { tile: None, other: None, sample: None };
        let s = |x: u8, z: u8, l: (f32, f32), o: (f32, f32)| PlayerPos {
            local: [l.0, 0.0, l.1], area: 60, grid_x: x, grid_z: z, lod: 0, origin: Some([o.0, o.1]) };
        assert!(anchor_step(&mut a, &s(43, 37, (-5.8, -4.45), (72.0, 88.0))).is_none()); // near a border: no vote yet
        anchor_step(&mut a, &s(43, 37, (10.0, 5.0), (0.0, 0.0))); // tile centre: votes 43_37
        let w = anchor_step(&mut a, &s(43, 37, (-5.8, -4.45), (72.0, 88.0))).unwrap();
        assert!((w.0 - (43.0 * 256.0 - 77.8)).abs() < 0.01 && (w.1 - (37.0 * 256.0 - 92.45)).abs() < 0.01, "{w:?}");
        let w = anchor_step(&mut a, &s(43, 37, (6.59, -1.57), (40.0, 88.0))).unwrap();
        assert!((w.0 - (43.0 * 256.0 - 33.41)).abs() < 0.01, "{w:?}");
        // later on tile 44_36, far from the start: same anchor
        let w = anchor_step(&mut a, &s(44, 36, (10.99, -12.41), (-200.0, 208.0))).unwrap();
        assert!((w.0 - (43.0 * 256.0 + 210.99)).abs() < 0.01 && (w.1 - (37.0 * 256.0 - 220.41)).abs() < 0.01, "{w:?}");
        assert_eq!(a.tile, Some((43, 37)));
        // a POI interior (other area) keeps the frame
        let mut inside = s(0, 3, (2.0, 2.0), (-224.0, 304.0));
        inside.area = 41;
        assert!(anchor_step(&mut a, &inside).is_some());
    }

    #[test]
    fn standing_still_at_a_border_does_not_switch() {
        let mut t = TRACK_NEW;
        let t0 = Instant::now();
        track_step(&mut t, &pos(44, 38, 0, 255.0, 100.0), t0);
        // id flips, player stands still for 30 s (one sample): no switch
        for i in 0..300 {
            track_step(&mut t, &pos(45, 38, 0, 257.0, 100.0), t0 + Duration::from_millis(100 * i));
        }
        assert_eq!(t.frame, Some((44, 38)));
    }

    #[test]
    fn a_respawn_is_believed_after_a_second_even_when_standing_still() {
        let mut t = TRACK_NEW;
        let t0 = Instant::now();
        track_step(&mut t, &pos(44, 38, 0, 100.0, 100.0), t0);
        let far = pos(40, 34, 0, 50.0, 60.0);
        // many readers in one frame: still one sample, not believed yet
        for _ in 0..10 {
            assert_eq!(track_step(&mut t, &far, t0 + Duration::from_millis(10)), None);
        }
        assert_eq!(t.frame, Some((44, 38)));
        let w = track_step(&mut t, &far, t0 + Duration::from_millis(1100)).unwrap();
        assert_eq!(w, (40.0 * 256.0 + 50.0, 34.0 * 256.0 + 60.0));
    }

    #[test]
    fn interiors_keep_the_entrance_and_the_roundtable_clears() {
        let mut t = TRACK_NEW;
        let t0 = Instant::now();
        let w = track_step(&mut t, &pos(44, 38, 0, 10.0, 20.0), t0);
        let mut inside = pos(0, 0, 0, 1.0, 1.0);
        inside.area = 41;
        assert_eq!(track_step(&mut t, &inside, t0), w);
        inside.area = 10;
        assert_eq!(track_step(&mut t, &inside, t0), None);
        assert!(t.last.is_none() && t.frame.is_none());
    }
}

/// The last /flask?take=1 operation id and its answer (idempotent retries).
static LAST_FLASK_OP: std::sync::Mutex<Option<(u32, String)>> = std::sync::Mutex::new(None);

/// The filled-flask goods entry in the inventory list (PlayerGameData + 0x3A0; layout from 0x1F6D80 / 0x1F5A80:
/// count = [+0x70] + 1, the first [+0x1C] entries at [+0x40], the rest at [+0x30], 20-byte entries: handle, item
/// id, quantity, index). Filled flasks are odd goods ids 1001..1025 and 50201..50299 (EquipParamGoods +0x6D = 1).
fn flask_entry(pgd: usize) -> Option<usize> {
    let list = pgd + 0x3A0;
    let count = rd_u32(list + 0x70)? as usize + 1;
    let split = rd_u32(list + 0x1C)? as usize;
    if count > 4096 || split > count {
        return None;
    }
    let (a, b) = (rd_u64(list + 0x40)?, rd_u64(list + 0x30)?);
    for i in 0..count {
        let e = if i < split { a + i * 20 } else { b + (i - split) * 20 };
        let Some(id) = rd_u32(e + 4) else { continue };
        if id >> 28 != 4 {
            continue;
        }
        let g = id & 0x0FFF_FFFF;
        if g % 2 == 1 && ((1001..=1025).contains(&g) || (50201..=50299).contains(&g)) {
            return Some(e);
        }
    }
    None
}

// ---------------------------------------------------------------- Armory goods (/give_goods)
// Live 2026-11-28 (.117/.118 card lab): Armory talismans reach the expedition, Armory goods (item_01..10 of the
// CharaInitParam kit) never do; re-selecting the Nightfarer packs them into the Hold pouch, and departure wipes
// them again. So the companion gives the picked goods itself once the expedition has loaded, with the add function
// the native kit reader uses (0x1F0160 = RelicAddInv, handle 0xB0000000 | id, static trace armory-item-repack).

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Place {
    Unknown,
    Hold,
    Run,
}

/// Expeditions seen by this game process. `seq` counts Hold (or unknown) -> expedition transitions, so the
/// companion can key "once per expedition" on (game session, seq) and survive its own restarts.
#[derive(Clone, Copy, Debug)]
struct Expedition {
    seq: u32,
    place: Place,
    run_since: Option<Instant>,
}

const EXPEDITION_NEW: Expedition = Expedition { seq: 0, place: Place::Unknown, run_since: None };
static EXPEDITION: Mutex<Expedition> = Mutex::new(EXPEDITION_NEW);

/// One main-loop sample. `area` = the player's map area byte (m10/m11 = Roundtable Hold); None or 0 = no character
/// (title, loading screen): nothing changes, so Hold -> loading -> field counts once and a load inside a run never.
fn expedition_step(e: &mut Expedition, area: Option<u8>, now: Instant) {
    match area {
        None | Some(0) => {}
        Some(10 | 11) => {
            e.place = Place::Hold;
            e.run_since = None;
        }
        Some(_) => {
            if e.place != Place::Run {
                e.seq = e.seq.wrapping_add(1);
                e.place = Place::Run;
                e.run_since = Some(now);
            }
        }
    }
}

/// /give_goods answers by op id (a lost reply + retry must never add twice). Oldest dropped past the cap.
static GOODS_OPS: Mutex<Vec<(String, String)>> = Mutex::new(Vec::new());
const GOODS_OPS_KEEP: usize = 256;

fn valid_op(op: &str) -> bool {
    (1..=64).contains(&op.len()) && op.bytes().all(|b| b.is_ascii_alphanumeric() || b"-_.:".contains(&b))
}

fn goods_op_get(op: &str) -> Option<String> {
    GOODS_OPS.lock().unwrap().iter().find(|(o, _)| o == op).map(|(_, b)| b.clone())
}

fn goods_op_put(ops: &mut Vec<(String, String)>, op: &str, body: &str) {
    ops.retain(|(o, _)| o != op);
    ops.push((op.to_string(), body.to_string()));
    if ops.len() > GOODS_OPS_KEEP {
        let extra = ops.len() - GOODS_OPS_KEEP;
        ops.drain(..extra);
    }
}

/// Request checks in order: goods row and quantity (terminal: retrying cannot help), then the place (not terminal:
/// the same op may succeed once the expedition has loaded). `max_num` = EquipParamGoods maxNum (s16 at +0x3A).
fn give_goods_check(goods_row: Option<i16>, qty: u32, place: Place, area_now: Option<u8>) -> Result<(), (bool, String)> {
    let Some(max_num) = goods_row else {
        return Err((true, "no EquipParamGoods row with that id".into()));
    };
    let max = max_num.max(1) as u32;
    if qty < 1 || qty > max {
        return Err((true, format!("qty must be 1..{max} (the item's stack)")));
    }
    match (place, area_now) {
        (Place::Run, Some(a)) if a != 0 && a != 10 && a != 11 => Ok(()),
        (_, Some(10 | 11)) | (Place::Hold, _) => Err((false, "not in an expedition (Roundtable Hold)".into())),
        _ => Err((false, "not in an expedition (title, loading screen or no character)".into())),
    }
}

/// Every 20-byte entry of the inventory list at PlayerGameData + 0x3A0 (layout as in flask_entry).
fn inventory_entries(pgd: usize) -> Option<Vec<usize>> {
    let list = pgd + 0x3A0;
    let count = rd_u32(list + 0x70)? as usize + 1;
    let split = rd_u32(list + 0x1C)? as usize;
    if count > 4096 || split > count {
        return None;
    }
    let (a, b) = (rd_u64(list + 0x40)?, rd_u64(list + 0x30)?);
    Some((0..count).map(|i| if i < split { a + i * 20 } else { b + (i - split) * 20 }).collect())
}

/// (total quantity, entries) of goods `id` in the inventory list (entry item id = 0x40000000 | id).
fn goods_count(pgd: usize, id: u32) -> Option<(u32, u32)> {
    let want = 0x4000_0000 | (id & 0x0FFF_FFFF);
    let mut total = 0u32;
    let mut entries = 0u32;
    for e in inventory_entries(pgd)? {
        if rd_u32(e + 4) == Some(want) {
            let q = rd_u32(e + 8).unwrap_or(0);
            if q > 0 && q < 10_000 {
                total += q;
                entries += 1;
            }
        }
    }
    Some((total, entries))
}

fn goods_max_num(id: u32) -> Option<i16> {
    let tables = param_tables();
    let t = tables.iter().find(|t| t.name == "EquipParamGoods")?;
    let row = param_row(t, id)?;
    rd_u16(row + 0x3A).map(|v| v as i16)
}

#[cfg(test)]
mod give_goods_tests {
    use super::*;

    #[test]
    fn hold_loading_and_field_count_one_expedition() {
        let t0 = Instant::now();
        let mut e = EXPEDITION_NEW;
        expedition_step(&mut e, None, t0); // title
        expedition_step(&mut e, Some(11), t0); // Hold
        assert_eq!((e.seq, e.place), (0, Place::Hold));
        expedition_step(&mut e, None, t0); // departure load
        expedition_step(&mut e, Some(60), t0);
        assert_eq!((e.seq, e.place), (1, Place::Run));
        // interiors, loads and the Nightlord arena inside the run do not count again
        for a in [Some(41), None, Some(0), Some(60), Some(12)] {
            expedition_step(&mut e, a, t0);
        }
        assert_eq!(e.seq, 1);
        expedition_step(&mut e, Some(10), t0); // back in the Hold
        assert!(e.run_since.is_none());
        // quit to title and Continue: Hold -> nothing -> Hold, still no new expedition
        expedition_step(&mut e, None, t0);
        expedition_step(&mut e, Some(11), t0);
        assert_eq!(e.seq, 1);
        expedition_step(&mut e, Some(60), t0);
        assert_eq!(e.seq, 2);
    }

    #[test]
    fn checks_refuse_bad_rows_quantities_and_the_hold() {
        assert!(give_goods_check(Some(2), 2, Place::Run, Some(60)).is_ok());
        assert!(give_goods_check(Some(2), 1, Place::Run, Some(41)).is_ok());
        assert_eq!(give_goods_check(None, 1, Place::Run, Some(60)).unwrap_err().0, true);
        assert_eq!(give_goods_check(Some(2), 3, Place::Run, Some(60)).unwrap_err().0, true);
        assert_eq!(give_goods_check(Some(2), 0, Place::Run, Some(60)).unwrap_err().0, true);
        assert!(give_goods_check(Some(0), 1, Place::Run, Some(60)).is_ok()); // maxNum 0 counts as a stack of 1
        let (terminal, msg) = give_goods_check(Some(2), 1, Place::Hold, Some(11)).unwrap_err();
        assert!(!terminal && msg.contains("Roundtable"));
        assert!(!give_goods_check(Some(2), 1, Place::Run, None).unwrap_err().0); // run, but a loading screen
        assert!(!give_goods_check(Some(2), 1, Place::Unknown, Some(60)).unwrap_err().0);
        assert!(give_goods_check(Some(2), 1, Place::Run, Some(10)).unwrap_err().1.contains("Roundtable"));
    }

    #[test]
    fn op_ids_are_short_safe_tokens_and_the_journal_is_bounded() {
        assert!(valid_op("test1") && valid_op("ag-1a2b3c4d5e-8-3510.r1:x_y"));
        assert!(!valid_op("") && !valid_op("a b") && !valid_op("a&b") && !valid_op(&"x".repeat(65)));
        let mut ops = Vec::new();
        goods_op_put(&mut ops, "a", "1");
        goods_op_put(&mut ops, "a", "2");
        assert_eq!(ops, vec![("a".to_string(), "2".to_string())]);
        for i in 0..(GOODS_OPS_KEEP + 10) {
            goods_op_put(&mut ops, &format!("op{i}"), "b");
        }
        assert_eq!(ops.len(), GOODS_OPS_KEEP);
        assert!(!ops.iter().any(|(o, _)| o == "a"));
    }

    #[test]
    fn pouch_cap_pattern_parses() {
        let p = parse_pattern(POUCH_CAP_PATTERN);
        assert_eq!(p.len(), 36);
        assert_eq!(p[35], Some(0x0E)); // movzx r8d, byte [rdx+0Eh]
    }
}

/// Research helper for /player?ids=1: "p+OFF=m60_XX_ZZ_LL" for every u32 in the player object (0..0x1000) and
/// "f+OFF=..." in its physics module (0..0x800) whose top byte is area 60 and whose grid bytes are plausible.
fn map_id_fields(game: &Game) -> String {
    let mut out = Vec::new();
    let Some(wcm) = rd_u64(game.world_chr_man_global) else { return String::new() };
    let Some(player) = rd_u64(wcm + 0x174E8) else { return String::new() };
    let phys = rd_u64(player + 0x1B8).and_then(|m| rd_u64(m + 0x68));
    let mut scan = |tag: &str, base: usize, len: usize| {
        if let Some(b) = rd_bytes(base, len) {
            for o in (0..len).step_by(4) {
                let (l, z, x, a) = (b[o], b[o + 1], b[o + 2], b[o + 3]);
                if a == 60 && (8..=60).contains(&x) && (8..=60).contains(&z) && l <= 4 {
                    out.push(format!("{tag}+{o:X}=m60_{x:02}_{z:02}_{l:02}"));
                }
            }
        }
    };
    scan("p", player, 0x1000);
    if let Some(f) = phys.filter(|&f| f > 0x10000) {
        scan("f", f, 0x800);
    }
    out.join(" ")
}

fn player_pos(game: &Game) -> Option<PlayerPos> {
    let wcm = rd_u64(game.world_chr_man_global)?;
    let player = rd_u64(wcm + 0x174E8)?;
    let modules = rd_u64(player + 0x1B8)?;
    let phys = rd_u64(modules + 0x68)?;
    if phys < 0x10000 {
        return None;
    }
    let f = |o: usize| rd_u32(phys + 0x70 + o).map(f32::from_bits);
    let local = [f(0)?, f(4)?, f(8)?];
    let id = rd_bytes(player + 0x38, 4)?;
    if !local.iter().all(|v| v.is_finite()) {
        return None;
    }
    let origin = (|| {
        let (ox, oz) = (f32::from_bits(rd_u32(player + 0x80)?), f32::from_bits(rd_u32(player + 0x88)?));
        (ox.is_finite() && oz.is_finite() && ox.abs() < 1e5 && oz.abs() < 1e5).then_some([ox, oz])
    })();
    Some(PlayerPos { local, area: id[3], grid_x: id[2], grid_z: id[1], lod: id[0], origin })
}

fn param_row(t: &ParamTable, id: u32) -> Option<usize> {
    (0..t.rows).find_map(|i| {
        let r = t.table + 0x40 + 24 * i;
        (rd_u32(r)? == id).then(|| rd_u64(r + 8).map(|off| t.table + off)).flatten()
    })
}

/// Row by position (ItemTableParam has many rows per id: one table = several weighted rows). Returns (id, address).
fn param_row_at(t: &ParamTable, idx: usize) -> Option<(u32, usize)> {
    if idx >= t.rows {
        return None;
    }
    let r = t.table + 0x40 + 24 * idx;
    Some((rd_u32(r)?, t.table + rd_u64(r + 8)?))
}

static SELF_MODULE: AtomicUsize = AtomicUsize::new(0);

#[unsafe(no_mangle)]
pub extern "system" fn DllMain(module: *mut c_void, reason: u32, _reserved: *mut c_void) -> i32 {
    const DLL_PROCESS_ATTACH: u32 = 1;
    if reason == DLL_PROCESS_ATTACH {
        SELF_MODULE.store(module as usize, Ordering::SeqCst);
        unsafe { DisableThreadLibraryCalls(module) };
        // Real work happens on our own thread, outside the loader lock.
        std::thread::spawn(main_thread);
    }
    1
}

// ---------------------------------------------------------------- state

type AddMurkFn = unsafe extern "system" fn(player_game_data: usize, amount: i32) -> u64;
type GetFlagFn = unsafe extern "system" fn(man: usize, flag: u32) -> u8;
// state MUST be 32-bit: the game tests the whole register (`test ebx, ebx` on r8d, disassembled 2026-11-22). As a u8
// the upper bytes were leftover junk, so "clear" (0) usually read as nonzero and SET the flag instead.
type SetFlagFn = unsafe extern "system" fn(man: usize, flag: u32, state: u32);

// Relic creation, ported from the Hexinton table's "Relic injected into backpack" (by 4shi_M, thanks ff_enjoy):
// create(CSGaitem, out, spec, 0) builds a relic gaitem from `spec` (id | 0x80000000, effects, curses) and writes
// its handle to `out`; add_inv(PlayerGameData + 0x1D8, out, 1, 0, 0, 0) puts it in the player's inventory.
type RelicCreateFn = unsafe extern "system" fn(cs_gaitem: usize, out: *mut u8, spec: *const u8, zero: u32) -> u64;
type RelicAddInvFn =
    unsafe extern "system" fn(inventory: usize, item: *const u8, quantity: u32, zero: u32, a5: u32, a6: u32) -> u32; // widened: see SetFlagFn

// Pouch capacity (static 2026-11-28, staging/armory-item-repack): 0x1F2370(inventory = PlayerGameData + 0x1D8)
// = min(min(P.f, S.d8 + S.d9 + P.e) + S.e4, 10), S = [inventory + 0x2F8]. The kit reader grants item_01..10 only
// while i < this value. Read-only.
type PouchCapFn = unsafe extern "system" fn(inventory: usize) -> i32;
type PouchSlotSetFn = unsafe extern "system" fn(inventory: usize, slot: i32, entry: i32);

fn pouch_indices(game: &Game, pgd: usize) -> Option<Vec<i32>> {
    if rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 8)) != Some(pgd)
        || rd_u64(pgd + 0x1D8 + 0x2F8)? <= 0x10000 {
        return None;
    }
    let cap = unsafe { (game.pouch_cap?)(pgd + 0x1D8) };
    if !(1..=10).contains(&cap) { return None; }
    (0..cap as usize).map(|i| rd_u32(pgd + 0x42C + 8 * i).map(|v| v as i32)).collect()
}

fn bind_granted_stack(game: &Game, pgd: usize, id: u32, qty: u32, index: i32) -> Option<usize> {
    let setter = game.pouch_set?;
    let entry = *inventory_entries(pgd)?.get(usize::try_from(index).ok()?)?;
    if rd_u32(entry + 4)? != (0x4000_0000 | id) || rd_u32(entry + 8)? < qty { return None; }
    let slots = pouch_indices(game, pgd)?;
    if let Some(slot) = slots.iter().position(|v| *v == index) { return Some(slot + 1); }
    let slot = slots.iter().position(|v| *v == -1)?;
    unsafe { setter(pgd + 0x1D8, 0x20 + slot as i32, index); }
    (pouch_indices(game, pgd)?.get(slot) == Some(&index)).then_some(slot + 1)
}
const POUCH_CAP_PATTERN: &str =
    "48 89 5C 24 10 57 48 83 EC 20 48 8B F9 48 8D 4C 24 30 E8 ?? ?? ?? ?? 48 8B 10 48 85 D2 74 07 44 0F B6 42 0E";

// Item drop, ported from the Hexinton table's "Spawn Item / Spawn as drop": TlsSetValue(<game TLS index>,
// base + 0x3C175F8) on the calling thread, then drop([MapItemMan], item, 0, 1). The TLS value is a fixed address in
// the game's uninitialized data with no code reference to pattern on, so this is only enabled on the exact game
// build it was taken from (PE TimeDateStamp below); any other build leaves item giving disabled.
const ITEM_DROP_BUILD: u32 = 0x69E0_DC2A;
const ITEM_DROP_TLS_VALUE_RVA: usize = 0x3C1_75F8;
type ItemDropFn = unsafe extern "system" fn(map_item_man: usize, item: *const u8, zero: u32, one: u32) -> u64;

struct ItemFns {
    drop: ItemDropFn,
    map_item_man_global: usize,
    tls_index: u32,
    tls_value: usize,
}

#[link(name = "kernel32")]
unsafe extern "system" {
    fn TlsSetValue(index: u32, value: *mut c_void) -> i32;
}

// Everdark Sovereign schedule (offline trace 2026-11-26, nightreign.exe 9545e873...). The expedition menu builder
// (rva 0x9e9330) adds NightBossMenuParam rows 0..9 itself, then row 10+b for each byte b of a list the server fills
// at login (setter rva 0xaff040, called from a network reply handler at 0xaefd00), then row 100. Offline the list is
// empty, so no Everdark row is offered whatever its unlockEventFlag says. The list lives at manager+0x30 as
// {allocator*, begin, end, capacity} of u8, followed by two u32 the setter also copies (+0x50 is read for Deep of
// Night rows >= 100). Each listed row still passes the menu's normal unlock check, so AP's 6000/6001 writes keep
// deciding which Everdark rows actually appear.
type EverdarkSetFn = unsafe extern "system" fn(manager: usize, src: *const EverdarkList) -> u64;

#[repr(C)]
struct EverdarkList {
    allocator: usize,
    begin: *const u8,
    end: *const u8,
    capacity: *const u8,
    extra_20: u32,
    extra_24: u32,
}

// Deep of Night offline (static trace 2026-11-27, staging/deep-of-night-offline/NOTES.md). The expedition menu
// refuses row 100 offline at three sites (select 0x9ec56a, confirm 0x9ed24e / 0x9eeda0: `call IsOnline; test al,al;
// jnz <ok>` where the online branch and the "row != 100" branch share <ok>), and greys it at a fourth (0x9efd8a).
// Bypass: jnz -> jmp at the three sites (`0F 85 rel32` -> `90 E9 rel32`, same target) and `75` -> `EB` at the
// fourth. Depth: the departure builder stores an offline depth from `mov edx, 1` (0xb67dd3); its immediate byte is
// the depth (keep 1..5: it indexes ChaosMatchingRankControlParam). The global IsOnline is left alone.
struct DeepNightSites {
    jumps: [usize; 3],  // address of the 0F 85 in each refusal site
    row_flag: usize,    // address of the 75 in the greying site
    depth_imm: usize,   // address of the imm8 of `mov edx, 1`
    depth_stock: u8,
    // Info card (staging/don-panel/NOTES.md). The Expeditions dialog update (0x9e81d0) hides the row card when
    // offline and row 100 is highlighted: `call IsOnline; test al,al; jne show` at 0x9e889c. `75` -> `EB` at +7
    // always takes the online "show" branch. Optional: None when the pattern is missing or its call is not the
    // IsOnline the refusal sites call; the rest of /deepnight still works.
    card: Option<usize>,
}

const DON_CARD_PATTERN: &str = "E8 ?? ?? ?? ?? 84 C0 75 26 48 8D 8E F0 0F 00 00 E8 ?? ?? ?? ?? 48 8D 8E A0 19 00 00 4C 8B 01 8B D0 41 FF 50 28 83 78 10 64 75 04 32 D2 EB 02 B2 01 48 8D 8E 18 20 00 00 E8";
const DON_CARD_OFFSET: usize = 7; // the `75` of `jne show`

/// Target of the rel32 `call` (E8) at `addr`.
fn call_target(addr: usize) -> usize {
    (addr as isize + 5 + unsafe { *((addr + 1) as *const i32) } as isize) as usize
}

/// NightBossMenuParam rows 0..9 (+10 = Everdark variant), as GameDataMan+0xDF stores the run's target.
const NIGHTLORD_NAMES: [&str; 10] =
    ["Gladius", "Adel", "Gnoster", "Maris", "Libra", "Fulghor", "Caligo", "Heolstor", "Harmonia", "Straghess"];
/// In-run terrain flags (CS::GameMan::SetupMapPatternInfo table at rdata 0x2c32510 = 7601..7606).
const EARTH_FLAGS: [(u32, &str); 6] = [(7601, "Mountaintop"), (7602, "The Crater"), (7603, "Rotted Woods"),
    (7604, "Great Hollow"), (7605, "Noklateo"), (7606, "unknown 7606")];

struct EverdarkFns {
    manager_global: usize, // address of the global pointer to the schedule manager
    set: EverdarkSetFn,
}

struct RelicFns {
    cs_gaitem_global: usize, // address of the global pointer to CSGaitem
    create: RelicCreateFn,
    add_inv: RelicAddInvFn,
}

struct Game {
    item: Option<ItemFns>,   // optional + build-gated: disables /give_item when missing
    relic: Option<RelicFns>, // optional: a missing pattern only disables /give_relic
    add_sigils: Option<AddMurkFn>, // optional: Sovereign Sigils (PlayerGameData + 0x5C), same signature as AddMurk
    everdark: Option<EverdarkFns>, // optional: offline Everdark schedule list (/everdark)
    deepnight: Option<DeepNightSites>, // optional: Deep of Night offline bypass + depth (/deepnight)
    pouch_cap: Option<PouchCapFn>, // optional, read-only: /kit/pouch_cap
    pouch_set: Option<PouchSlotSetFn>,
    base: usize,
    flag_man_global: usize, // address of the global pointer to CSEventFlagMan
    param_repo_global: usize, // address of the global pointer to SoloParamRepository
    layout_manager_global: Option<usize>, // live selected pattern and expedition seed
    game_data_man_global: usize, // address of the global pointer to GameDataMan
    world_chr_man_global: usize, // address of the global pointer to WorldChrMan
    add_murk: AddMurkFn,
    get_flag: GetFlagFn,
    set_flag: SetFlagFn,
}

impl Game {
    fn man(&self) -> usize {
        unsafe { std::ptr::read_volatile(self.flag_man_global as *const usize) }
    }
    fn get(&self, flag: u32) -> Option<bool> {
        let man = self.man();
        if man == 0 {
            return None;
        }
        Some(unsafe { (self.get_flag)(man, flag) } != 0)
    }
    fn set(&self, flag: u32, on: bool) -> bool {
        let man = self.man();
        if man == 0 {
            return false;
        }
        unsafe { (self.set_flag)(man, flag, on as u32) };
        true
    }
}

static FLIPPER_GLOBAL: AtomicUsize = AtomicUsize::new(0);
static SPEED_OFFSET: AtomicUsize = AtomicUsize::new(0x2D4); // Elden Ring's CSFlipper game-speed offset (verify!)

fn flipper() -> Option<usize> {
    let mut g = FLIPPER_GLOBAL.load(Ordering::SeqCst);
    if g == 0 {
        let base = GAME.get()?.base;
        let (global, vt) = find_singleton(base, ".?AVCSFlipperImp@CS@@")?;
        log(&format!("CSFlipper global at rva {:#x} (vtable rva {:#x})", global - base, vt - base));
        FLIPPER_GLOBAL.store(global, Ordering::SeqCst);
        g = global;
    }
    rd_u64(g).filter(|&p| p > 0x10000)
}

static WAVE_FLAG: AtomicUsize = AtomicUsize::new(0);

/// Hexinton "Stop Waves": `cmp byte [rip+X], 0; je; mov byte [rbx+0x130], 0` - a global byte that, when
/// non-zero, stops the night circle from advancing. Optional: a missing pattern only disables this part.
fn wave_flag() -> Option<usize> {
    let cached = WAVE_FLAG.load(Ordering::SeqCst);
    if cached != 0 {
        return Some(cached);
    }
    let base = GAME.get()?.base;
    let (start, size) = unsafe { text_section(base) };
    let text = read_section(start, size.min(1 << 27))?;
    let hits = find(&text, &parse_pattern("80 3D ?? ?? ?? ?? 00 74 07 C6 83 30 01 00 00 00"));
    if hits.len() != 1 {
        log(&format!("WaveFlag pattern: {} matches (need 1); night-timer freeze disabled", hits.len()));
        return None;
    }
    let insn = start + hits[0];
    let disp = i32::from_le_bytes(text[hits[0] + 2..hits[0] + 6].try_into().unwrap()) as isize;
    let addr = (insn as isize + 7 + disp) as usize;
    log(&format!("WaveFlag at rva {:#x}", addr - base));
    WAVE_FLAG.store(addr, Ordering::SeqCst);
    Some(addr)
}

// Level cap (Pain: Level Unlocks). The game's maximum level is PlayerCommonParam row 0 +0x6E (s16, stock 15;
// Smithbox calls it unknownByte_3/4). Offline trace 2026-11-27 (staging/level-cap-native/NOTES.md): the level-up
// menu's slider max (0xa3f680), confirm and at-max checks (0xa410d0, 0x826350), the HUD "can level" indicator
// (0x7cc01c) and talk GetMaxRuneLevel (id 300, 0xfdd14e) all re-read it, so writing the cap there stops the menu
// itself. Never written below the live level: a level-change clamp (0x670f80) could lower the player's level.
const PCP_MAX_LEVEL: usize = 0x6E;
static LEVEL_CAP: std::sync::atomic::AtomicI32 = std::sync::atomic::AtomicI32::new(0); // 0 = off (stock maximum)
static LEVEL_CAP_ORIG: std::sync::atomic::AtomicI32 = std::sync::atomic::AtomicI32::new(-1);

/// Returns (written max, stock max, live level or -1). None if the row isn't available yet.
fn apply_level_cap(game: &Game) -> Option<(i32, i32, i32)> {
    let t = param_tables().into_iter().find(|t| t.name == "PlayerCommonParam")?;
    let addr = param_row(&t, 0)? + PCP_MAX_LEVEL; // param_row ignores row_size (0 for single-row tables)
    let cur = rd_u16(addr)? as i16 as i32;
    if LEVEL_CAP_ORIG.load(Ordering::SeqCst) < 0 {
        if !(1..=99).contains(&cur) {
            return None; // not the expected field: refuse rather than write somewhere wrong
        }
        LEVEL_CAP_ORIG.store(cur, Ordering::SeqCst);
    }
    let orig = LEVEL_CAP_ORIG.load(Ordering::SeqCst);
    let level = rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 8)).filter(|&p| p > 0x10000)
        .and_then(|pgd| rd_u32(pgd + 0x68)).map(|v| v as i32).filter(|v| (1..=99).contains(v)).unwrap_or(-1);
    let mut want = match LEVEL_CAP.load(Ordering::SeqCst) { 0 => orig, n => n.clamp(1, orig) };
    want = want.max(level);
    if want != cur && wr_u8(addr, want as u8) {
        wr_u8(addr + 1, 0);
        log(&format!("level cap: max level {cur} -> {want} (stock {orig}, level {level})"));
    }
    Some((want, orig, level))
}

fn wr_u8(addr: usize, value: u8) -> bool {
    let mut n = 0usize;
    addr > 0x10000 && unsafe {
        WriteProcessMemory(GetCurrentProcess(), addr as *mut c_void, &value as *const u8 as *const c_void, 1, &mut n)
    } != 0 && n == 1
}

fn speed_addr() -> Option<usize> {
    flipper().map(|f| f + SPEED_OFFSET.load(Ordering::SeqCst))
}

fn read_f32(addr: usize) -> Option<f32> {
    rd_u32(addr).map(f32::from_bits)
}

/// Toggle the wave flag alone so expedition stage timing can be tested at normal speed.
fn toggle_waves() {
    let Some(addr) = wave_flag() else {
        log("F9: wave flag unavailable");
        return;
    };
    let Some(bytes) = rd_bytes(addr, 1) else {
        log("F9: could not read wave flag");
        return;
    };
    let previous = bytes[0];
    if previous > 1 {
        log(&format!("F9: unexpected wave flag {previous}, skipping toggle"));
        return;
    }
    let next = 1 - previous;
    let ok = wr_u8(addr, next);
    log(&format!("F9: wave flag {previous} -> {next} ok={ok}"));
}

/// A hotkey from the ini: a name (F1-F24, A-Z, 0-9, Insert, Delete, Home, End, PageUp, PageDown, Pause,
/// ScrollLock, NumPad0-9, Tab, Space), a hex virtual-key code (0x76) or a decimal one (118).
fn parse_key(v: &str) -> Option<i32> {
    let t = v.trim();
    if let Some(h) = t.strip_prefix("0x").or_else(|| t.strip_prefix("0X")) {
        return i32::from_str_radix(h, 16).ok();
    }
    let u = t.to_ascii_uppercase();
    if let Some(n) = u.strip_prefix('F').and_then(|n| n.parse::<i32>().ok()) {
        return (1..=24).contains(&n).then_some(0x6F + n); // F1 = 0x70
    }
    if let Some(n) = u.strip_prefix("NUMPAD").and_then(|n| n.parse::<i32>().ok()) {
        return (0..=9).contains(&n).then_some(0x60 + n);
    }
    if u.len() == 1 {
        let c = u.as_bytes()[0];
        if c.is_ascii_uppercase() || c.is_ascii_digit() {
            return Some(c as i32);
        }
    }
    match u.as_str() {
        "INSERT" => Some(0x2D),
        "DELETE" => Some(0x2E),
        "HOME" => Some(0x24),
        "END" => Some(0x23),
        "PAGEUP" => Some(0x21),
        "PAGEDOWN" => Some(0x22),
        "PAUSE" => Some(0x13),
        "SCROLLLOCK" => Some(0x91),
        "TAB" => Some(0x09),
        "SPACE" => Some(0x20),
        _ => t.parse().ok(),
    }
}

/// Allowed Nightfarers (bit n = hero n) and the one to switch to: set by the client (`/hero?allow=..&fallback=N`).
/// The guard rewrites a locked hero as soon as the save's value appears, hopefully before the Roundtable spawns the
/// character model (the client's own switch runs only once the save-loaded flag is up, too late for the model).
static HERO_ALLOW: AtomicUsize = AtomicUsize::new(0);
static HERO_FALLBACK: AtomicUsize = AtomicUsize::new(0);

fn hero_guard_thread() {
    let mut last_fix = 0u8;
    let mut last_row = -1i32;
    loop {
        std::thread::sleep(Duration::from_millis(20));
        let (mask, fb) = (HERO_ALLOW.load(Ordering::Relaxed), HERO_FALLBACK.load(Ordering::Relaxed));
        if mask == 0 || !(1..=10).contains(&fb) || mask & (1 << fb) == 0 {
            continue;
        }
        let Some(game) = GAME.get() else { continue };
        let Some(pgd) = rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 8)).filter(|&p| p > 0x10000) else {
            continue;
        };
        // Astra 0h: the Hold builds the model and gear from the effective CharaInitParam row (+0x868 when >= 0, else
        // +0xE8) and copies that row's heroId (+0xDE) into +0xC7, so fixing +0xC7 alone leaves the template's Wylder
        // row. When the effective row belongs to a locked Nightfarer, point it at the fallback's default row
        // (HeroMenuParam: Wylder 50000 .. Raider 50400 = 50000 + (hero - 1) * 100, checked against the row's heroId).
        let ovr = rd_u32(pgd + 0x868).map(|v| v as i32).unwrap_or(-1);
        let base_row = rd_u32(pgd + 0xE8).map(|v| v as i32).unwrap_or(-1);
        let (row_addr, row_id) = if ovr >= 0 { (pgd + 0x868, ovr) } else { (pgd + 0xE8, base_row) };
        if row_id > 0 && row_id != last_row {
            if let Some(t) = param_tables().into_iter().find(|t| t.name == "CharaInitParam") {
                last_row = row_id; // (params not loaded yet: try again next tick)
                let hero_of = |id: i32| param_row(&t, id as u32).and_then(|r| rd_bytes(r + 0xDE, 1)).map(|b| b[0]);
                if let Some(rh) = hero_of(row_id) {
                    if (1..=10).contains(&rh) && mask & (1 << rh) == 0 {
                        let target = 50000 + (fb as i32 - 1) * 100;
                        if hero_of(target) == Some(fb as u8) {
                            let ok = wr_u32(row_addr, target as u32);
                            last_row = target;
                            log(&format!("hero guard: CharaInit row {row_id} (Nightfarer {rh}) is locked -> {target} (ok={ok})"));
                        } else {
                            log(&format!("hero guard: no default row {target} for Nightfarer {fb}; row left alone"));
                        }
                    }
                }
            }
        }
        let Some(h) = rd_bytes(pgd + 0xC7, 1).map(|b| b[0]) else { continue };
        if (1..=10).contains(&h) && mask & (1 << h) == 0 {
            let ok = wr_u8(pgd + 0xC7, fb as u8);
            if h != last_fix {
                log(&format!("hero guard: Nightfarer {h} is locked -> {fb} (ok={ok})"));
                last_fix = h;
            }
        }
    }
}

fn hotkey_thread() {
    #[link(name = "user32")]
    unsafe extern "system" {
        fn GetAsyncKeyState(vk: i32) -> i16;
        fn GetForegroundWindow() -> *mut c_void;
        fn GetWindowThreadProcessId(hwnd: *mut c_void, pid: *mut u32) -> u32;
    }
    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn GetCurrentProcessId() -> u32;
    }
    const VK_F9: i32 = 0x78;
    let mut was_down = false;
    loop {
        std::thread::sleep(Duration::from_millis(30));
        let down = unsafe { GetAsyncKeyState(VK_F9) } as u16 & 0x8000 != 0;
        if down && !was_down {
            let mut pid = 0u32;
            let focused = unsafe {
                GetWindowThreadProcessId(GetForegroundWindow(), &mut pid);
                pid == GetCurrentProcessId()
            };
            if focused {
                toggle_waves();
            }
        }
        was_down = down;
    }
}

struct Config {
    port: u16,
    poll_ms: u64,
    allow_write: bool,
    pause_hotkey: bool, // our own F9 (night-timer freeze); off by default since nrpause provides a real pause
    watch: Vec<(u32, u32)>, // inclusive ranges
    overlay: bool,       // in-game ImGui overlay (DX12 hook); off = no hook installed at all
    overlay_key: i32,    // virtual-key code that toggles it (default F8 = 0x77)
    overlay_scale: f32,  // ImGui font scale
    overlay_alpha: f32,  // background opacity 0..1
    overlay_pos: (i32, i32),
    overlay_width: u32,
    overlay_lines: u32,
    overlay_fade: u32,   // seconds before a message disappears (0 = never)
    overlay_progress: bool,
    overlay_minimap: bool,
    overlay_minimap_size: u32,
    overlay_minimap_key: i32,
    overlay_options_key: i32, // opens the in-overlay options window (default F5 = 0x74)
    overlay_minimap_detail: u32,
    overlay_minimap_zoom: u32,
    overlay_minimap_zoom_key: i32,
    overlay_minimap_alpha: f32,
    item_drop: bool,     // /give_item (crashed the game in run4 §5f): off unless item_drop = 1
}

struct Change {
    seq: u64,
    ms: u128,
    flag: u32,
    value: bool,
    world: Option<(f32, f32)>, // player world x/z when the change was seen (attributes kills to a map spot)
}

struct Shared {
    watch: Vec<(u32, u32)>,
    last: HashMap<u32, bool>,
    changes: Vec<Change>, // ring-ish buffer, capped
    seq: u64,
    snapshot: Option<Vec<(u32, u32, Vec<u8>)>>, // [(from, to, bitset)]
}

static GAME: OnceLock<Game> = OnceLock::new();
static SHARED: OnceLock<Mutex<Shared>> = OnceLock::new();
static NAMES: OnceLock<HashMap<u32, String>> = OnceLock::new();
static LOG: OnceLock<Mutex<File>> = OnceLock::new();
static START: OnceLock<Instant> = OnceLock::new();

fn dll_dir() -> PathBuf {
    let mut buf = [0u16; 1024];
    let n = unsafe {
        GetModuleFileNameW(SELF_MODULE.load(Ordering::SeqCst) as *mut c_void, buf.as_mut_ptr(), 1024)
    };
    let p = PathBuf::from(String::from_utf16_lossy(&buf[..n as usize]));
    p.parent().map(|d| d.to_path_buf()).unwrap_or_default()
}

/// boot_params.txt (next to the DLL, written by the AP client before /launch): "ParamName rowId byteOffset u32value"
/// per line. Applied the moment those param rows exist, during boot, because some systems (the map-layout lottery,
/// live-tested 2026-11-21) read their params once at startup and ignore later edits.
/// The talk mod's "Archipelago Shop" page opens ShopLineupParam 600000-600999: Elden Ring leftover rows no vanilla
/// menu opens. The AP client hides them (release flag 6000 = always off) and borrows a few, but only after its first
/// sync, so the page could show the leftovers right after loading. Hide them here as soon as the params exist.
fn hide_ap_page_rows() {
    let start = Instant::now();
    while start.elapsed() < Duration::from_secs(300) {
        let tables = param_tables();
        if let Some(t) = tables.iter().find(|t| t.name == "ShopLineupParam") {
            if t.row_size >= 24 && param_row(t, 600000).is_some() {
                let mut n = 0;
                for i in 0..t.rows {
                    if let Some((id, row)) = param_row_at(t, i) {
                        if (600000..601000).contains(&id) && rd_u32(row + 20) != Some(6000) && wr_u32(row + 20, 6000) {
                            n += 1;
                        }
                    }
                }
                log(&format!("AP shop page: {n} leftover rows hidden at boot"));
                return;
            }
        }
        std::thread::sleep(Duration::from_millis(200));
    }
}

fn apply_boot_params() {
    let Ok(text) = std::fs::read_to_string(dll_dir().join("boot_params.txt")) else { return };
    let lines: Vec<(String, u32, usize, u32)> = text
        .lines()
        .filter_map(|l| {
            let f: Vec<&str> = l.split_whitespace().collect();
            if f.len() != 4 || f[0].starts_with('#') {
                return None;
            }
            Some((f[0].to_string(), f[1].parse().ok()?, f[2].parse().ok()?, f[3].parse().ok()?))
        })
        .collect();
    if lines.is_empty() {
        return;
    }
    let start = Instant::now();
    while start.elapsed() < Duration::from_secs(180) {
        let tables = param_tables();
        let ready = lines.iter().all(|(n, id, _, _)| {
            tables.iter().find(|t| &t.name == n).and_then(|t| param_row(t, *id)).is_some()
        });
        if ready {
            let mut ok = 0;
            for (n, id, off, v) in &lines {
                if let Some(t) = tables.iter().find(|t| &t.name == n) {
                    if *off + 4 <= t.row_size {
                        if let Some(row) = param_row(t, *id) {
                            if wr_u32(row + off, *v) {
                                ok += 1;
                            }
                        }
                    }
                }
            }
            log(&format!("boot_params: applied {ok}/{} writes {} ms after start", lines.len(),
                         START.get().map(|s| s.elapsed().as_millis()).unwrap_or(0)));
            return;
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    log("boot_params: params never became ready (180 s); nothing applied");
}

fn log(msg: &str) {
    let t = START.get().map(|s| s.elapsed().as_millis()).unwrap_or(0);
    if let Some(f) = LOG.get() {
        if let Ok(mut f) = f.lock() {
            let _ = writeln!(f, "[{:>9}ms] {}", t, msg);
            let _ = f.flush();
        }
    }
}

fn flag_label(flag: u32) -> String {
    match NAMES.get().and_then(|n| n.get(&flag)) {
        Some(name) => format!("{flag} ({name})"),
        None => flag.to_string(),
    }
}

// ---------------------------------------------------------------- config / names

fn parse_ranges(s: &str) -> Vec<(u32, u32)> {
    s.split(',')
        .filter_map(|part| {
            let part = part.trim();
            if part.is_empty() {
                return None;
            }
            match part.split_once('-') {
                Some((a, b)) => Some((a.trim().parse().ok()?, b.trim().parse().ok()?)),
                None => {
                    let v = part.parse().ok()?;
                    Some((v, v))
                }
            }
        })
        .collect()
}

fn load_config(dir: &PathBuf) -> Config {
    // Defaults: the flag families documented in FLAGS.md.
    let mut cfg = Config {
        port: 38301,
        poll_ms: 250,
        allow_write: false,
        pause_hotkey: false,
        watch: parse_ranges(
            "0-999,6000-6299,7500-7699,8000-8299,9000-9399,60000-70999,90000-90299,1009000-1009999",
        ),
        overlay: true,
        overlay_key: 0x77,
        overlay_scale: 1.3,
        overlay_alpha: 0.55,
        overlay_pos: (12, 12),
        overlay_width: 560,
        overlay_lines: 10,
        overlay_fade: 0,
        overlay_progress: true,
        overlay_minimap: true,
        overlay_minimap_size: 260,
        overlay_minimap_key: 0x76,
        overlay_options_key: 0x74,
        overlay_minimap_detail: 3,
        overlay_minimap_zoom: 1,
        overlay_minimap_zoom_key: 0x75,
        overlay_minimap_alpha: -1.0,
        item_drop: false,
    };
    if let Ok(text) = std::fs::read_to_string(dir.join("nr_ap_client.ini")) {
        for line in text.lines() {
            let line = line.trim();
            if line.starts_with('#') || line.starts_with(';') {
                continue;
            }
            if let Some((k, v)) = line.split_once('=') {
                let v = v.trim();
                match k.trim() {
                    "port" => cfg.port = v.parse().unwrap_or(cfg.port),
                    "poll_ms" => cfg.poll_ms = v.parse().unwrap_or(cfg.poll_ms).max(50),
                    "allow_write" => cfg.allow_write = v == "1" || v.eq_ignore_ascii_case("true"),
                    "pause_hotkey" => cfg.pause_hotkey = v == "1" || v.eq_ignore_ascii_case("true"),
                    "overlay" => cfg.overlay = v == "1" || v.eq_ignore_ascii_case("true"),
                    "overlay_key" => {
                        if let Some(k) = parse_key(v) {
                            cfg.overlay_key = k;
                        }
                    }
                    "overlay_scale" => cfg.overlay_scale = v.parse().unwrap_or(cfg.overlay_scale),
                    "overlay_alpha" => cfg.overlay_alpha = v.parse().unwrap_or(cfg.overlay_alpha),
                    "overlay_x" => cfg.overlay_pos.0 = v.parse().unwrap_or(cfg.overlay_pos.0),
                    "overlay_y" => cfg.overlay_pos.1 = v.parse().unwrap_or(cfg.overlay_pos.1),
                    "overlay_width" => cfg.overlay_width = v.parse().unwrap_or(cfg.overlay_width),
                    "overlay_lines" => cfg.overlay_lines = v.parse().unwrap_or(cfg.overlay_lines),
                    "overlay_fade" => cfg.overlay_fade = v.parse().unwrap_or(cfg.overlay_fade),
                    "overlay_progress" => cfg.overlay_progress = v == "1" || v.eq_ignore_ascii_case("true"),
                    "overlay_minimap" => cfg.overlay_minimap = v == "1" || v.eq_ignore_ascii_case("true"),
                    "overlay_minimap_size" => cfg.overlay_minimap_size = v.parse().unwrap_or(cfg.overlay_minimap_size),
                    "overlay_minimap_key" => {
                        if let Some(k) = parse_key(v) {
                            cfg.overlay_minimap_key = k;
                        }
                    }
                    "overlay_options_key" => {
                        if let Some(k) = parse_key(v) {
                            cfg.overlay_options_key = k;
                        }
                    }
                    "overlay_minimap_zoom_key" => {
                        if let Some(k) = parse_key(v) {
                            cfg.overlay_minimap_zoom_key = k;
                        }
                    }
                    "overlay_minimap_detail" => cfg.overlay_minimap_detail = v.parse().unwrap_or(cfg.overlay_minimap_detail),
                    "overlay_minimap_zoom" => cfg.overlay_minimap_zoom = v.parse().unwrap_or(cfg.overlay_minimap_zoom),
                    "overlay_minimap_alpha" => cfg.overlay_minimap_alpha = v.parse().unwrap_or(cfg.overlay_minimap_alpha),
                    "item_drop" => cfg.item_drop = v == "1" || v.eq_ignore_ascii_case("true"),
                    "watch" => cfg.watch = parse_ranges(v),
                    "watch_add" => cfg.watch.extend(parse_ranges(v)),
                    "game_speed_offset" => {
                        let parsed = v.strip_prefix("0x").map(|h| usize::from_str_radix(h, 16).ok())
                            .unwrap_or_else(|| v.parse().ok());
                        if let Some(o) = parsed {
                            SPEED_OFFSET.store(o, Ordering::SeqCst);
                        }
                    }
                    _ => {}
                }
            }
        }
    }
    cfg
}

fn load_names(dir: &PathBuf) -> HashMap<u32, String> {
    let mut names = HashMap::new();
    if let Ok(f) = File::open(dir.join("nr_ap_flag_names.tsv")) {
        for line in BufReader::new(f).lines().map_while(Result::ok) {
            if let Some((id, name)) = line.split_once('\t') {
                if let Ok(id) = id.trim().parse::<u32>() {
                    names.entry(id).or_insert_with(|| name.trim().to_string());
                }
            }
        }
    }
    names
}

// ---------------------------------------------------------------- pattern scanning

fn parse_pattern(p: &str) -> Vec<Option<u8>> {
    p.split_whitespace()
        .map(|t| if t.starts_with('?') { None } else { u8::from_str_radix(t, 16).ok() })
        .collect()
}

/// The first `.text` section of the main module (where the patterns live; the later
/// executable section is the protector's).
unsafe fn text_section(base: usize) -> (usize, usize) {
    unsafe {
        let e_lfanew = *((base + 0x3C) as *const u32) as usize;
        let nt = base + e_lfanew;
        let nsec = *((nt + 6) as *const u16) as usize;
        let opt = *((nt + 20) as *const u16) as usize;
        let sec = nt + 24 + opt;
        for i in 0..nsec {
            let s = sec + i * 40;
            let name = std::slice::from_raw_parts(s as *const u8, 8);
            if name.starts_with(b".text") {
                let vsize = *((s + 8) as *const u32) as usize;
                let vaddr = *((s + 12) as *const u32) as usize;
                return (base + vaddr, vsize);
            }
        }
        (0, 0)
    }
}

fn find(hay: &[u8], pat: &[Option<u8>]) -> Vec<usize> {
    let mut hits = Vec::new();
    if pat.is_empty() || hay.len() < pat.len() {
        return hits;
    }
    let first = pat[0];
    'outer: for i in 0..=hay.len() - pat.len() {
        if let Some(b) = first {
            if hay[i] != b {
                continue;
            }
        }
        for (j, p) in pat.iter().enumerate() {
            if let Some(b) = p {
                if hay[i + j] != *b {
                    continue 'outer;
                }
            }
        }
        hits.push(i);
        if hits.len() > 4 {
            break;
        }
    }
    hits
}

/// Entry points whose prologue another DLL had detoured when we resolved them ("Name:owner.dll"), for /status.
static HOOKED: Mutex<Vec<String>> = Mutex::new(Vec::new());

fn exe_path() -> PathBuf {
    let mut buf = [0u16; 1024];
    let n = unsafe { GetModuleFileNameW(std::ptr::null_mut(), buf.as_mut_ptr(), 1024) } as usize;
    PathBuf::from(String::from_utf16_lossy(&buf[..n]))
}

/// File name (no path) of the module containing `addr`, or None for private (VirtualAlloc'd) memory.
fn module_owner(addr: usize) -> Option<String> {
    let mut h: *mut c_void = std::ptr::null_mut();
    // GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS (4) | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT (2)
    if unsafe { GetModuleHandleExW(0x4 | 0x2, addr as *const u16, &mut h) } == 0 || h.is_null() {
        return None;
    }
    let mut buf = [0u16; 512];
    let n = unsafe { GetModuleFileNameW(h, buf.as_mut_ptr(), 512) } as usize;
    let p = String::from_utf16_lossy(&buf[..n]);
    p.rsplit(['\\', '/']).next().map(|s| s.to_string())
}

/// Who a detour at `addr` leads to: the target's module, or one more hop through a relay stub (MinHook style).
fn detour_owner(addr: usize, mem: &[u8]) -> String {
    let Some(t) = prologue::jump_target(addr, mem) else { return "?".into() };
    if let Some(m) = module_owner(t) {
        return m;
    }
    rd_bytes(t, prologue::DETOUR_MAX)
        .and_then(|b| prologue::jump_target(t, &b))
        .and_then(module_owner)
        .map(|m| format!("{m} (via relay)"))
        .unwrap_or_else(|| format!("private memory {t:#x}"))
}

fn resolve() -> Result<Game, String> {
    let base = unsafe { GetModuleHandleW(std::ptr::null()) } as usize;
    let (start, size) = unsafe { text_section(base) };
    if start == 0 {
        return Err("no .text section".into());
    }
    HOOKED.lock().unwrap().clear(); // resolve() is retried; only the successful attempt's list counts
    let text = unsafe { std::slice::from_raw_parts(start as *const u8, size) };
    let one = |name: &str, pat: &str| -> Result<usize, String> {
        let hits = find(text, &parse_pattern(pat));
        match hits.len() {
            1 => {
                log(&format!("pattern {name}: rva {:#x}", start + hits[0] - base));
                Ok(start + hits[0])
            }
            n => Err(format!("pattern {name}: {n} matches (need exactly 1)")),
        }
    };
    // Patterns that start at a function entry: same strict scan, then the hooked-prologue fallback (prologue.rs)
    // when it finds 0 matches. Only reached after EventFlagMan resolved strictly, so .text is unpacked by then.
    let disk: std::cell::OnceCell<Result<prologue::DiskText, String>> = std::cell::OnceCell::new();
    let entry = |name: &str, pat: &str| -> Result<usize, String> {
        let p = parse_pattern(pat);
        let hits = find(text, &p);
        match hits.len() {
            1 => {
                log(&format!("pattern {name}: rva {:#x}", start + hits[0] - base));
                return Ok(start + hits[0]);
            }
            0 => {}
            n => return Err(format!("pattern {name}: {n} matches (need exactly 1)")),
        }
        let d = disk.get_or_init(|| {
            let head = unsafe { std::slice::from_raw_parts(base as *const u8, 0x1000) };
            let h = prologue::parse_headers(head).ok_or_else(|| "no PE32+ header in memory".to_string())?;
            let d = prologue::DiskText::load(&exe_path(), &h);
            if let Ok(d) = &d {
                log(&format!("hooked-prologue fallback: read {} MB of .text from the exe on disk", d.bytes.len() >> 20));
            }
            d
        });
        let d = d.as_ref().map_err(|e| format!("pattern {name}: 0 matches in memory; exe on disk not usable: {e}"))?;
        let dh = find(&d.bytes, &p);
        if dh.len() != 1 {
            return Err(format!("pattern {name}: 0 matches in memory, {} on disk (need exactly 1)", dh.len()));
        }
        let rva = d.rva + dh[0];
        let addr = base + rva;
        if addr + prologue::WINDOW > start + size || dh[0] + prologue::WINDOW > d.bytes.len() {
            return Err(format!("pattern {name}: disk match at rva {rva:#x} is too close to the end of .text"));
        }
        let mem = unsafe { std::slice::from_raw_parts(addr as *const u8, prologue::WINDOW) };
        match prologue::verify(mem, &d.bytes[dh[0]..dh[0] + prologue::WINDOW]) {
            Ok(kind) => {
                let owner = detour_owner(addr, mem);
                log(&format!("pattern {name}: rva {rva:#x} (0 matches in memory, found on disk; entry detoured by \
                              {owner} via {kind}; our calls go through that detour like the game's own)"));
                HOOKED.lock().unwrap().push(format!("{name}:{owner}"));
                Ok(addr)
            }
            Err(why) => Err(format!("pattern {name}: 0 matches in memory; disk rva {rva:#x} rejected: {why}")),
        }
    };
    // From the Hexinton cheat table; verified unique against nightreign.exe on disk.
    let flag_man_insn = one("EventFlagMan", "48 8B 1D ?? ?? ?? ?? 49 8B F0 48 8B F9")?;
    let set_flag = entry("SetEventFlag", "48 89 5C 24 08 44 8B 49 1C 44")?;
    // Elden Ring's CSEventFlagMan::GetEventFlag shape; unique, starts a function, sits beside the setter.
    let get_flag = entry("GetEventFlag", "44 8B 41 1C 44 8B DA 33 D2 41 8B C3 41 F7 F0")?;
    let disp = unsafe { *((flag_man_insn + 3) as *const i32) } as isize;
    let flag_man_global = (flag_man_insn as isize + 7 + disp) as usize;
    log(&format!("EventFlagMan global at rva {:#x}", flag_man_global - base));
    let repo_insn = one("SoloParamRepository", "48 8B ?? ?? ?? ?? ?? 48 85 ?? 75 ?? 48 8D ?? ?? ?? ?? ?? E8 ?? ?? ?? ?? 4C 8B ?? 4C 8D ?? ?? ?? ?? ?? BA ?? ?? ?? ?? 48 8D ?? ?? ?? ?? ?? E8 ?? ?? ?? ?? 48 8B ?? ?? ?? ?? ?? 45 33 ?? 41 8D ?? ?? E8 ?? ?? ?? ?? 48 85 ?? 0F 84 ?? ?? ?? ?? 48 8B ?? ?? ?? ?? ?? 48 8B ?? ?? ?? ?? ?? 48 8D ?? ?? ?? ?? ?? 48 89 ?? ?? 48 89")?;
    let rdisp = unsafe { *((repo_insn + 3) as *const i32) } as isize;
    let param_repo_global = (repo_insn as isize + 7 + rdisp) as usize;
    log(&format!("SoloParamRepository global at rva {:#x}", param_repo_global - base));
    let gdm_insn = one("GameDataMan", "48 8B 0D ?? ?? ?? ?? F3 48 0F 2C C0")?;
    let gdisp = unsafe { *((gdm_insn + 3) as *const i32) } as isize;
    let game_data_man_global = (gdm_insn as isize + 7 + gdisp) as usize;
    // Hexinton table: AddSoul(..., target=1) calls this with (PlayerGameData, amount).
    let add_murk = entry("AddMurk", "?? 8b 81 d0 00 00 00 ?? 8b d1 b9")?;
    let wcm_insn = one("WorldChrMan", "48 8B 05 ?? ?? ?? ?? 0F 28 F1 48 85 C0")?;
    let wdisp = unsafe { *((wcm_insn + 3) as *const i32) } as isize;
    let world_chr_man_global = (wcm_insn as isize + 7 + wdisp) as usize;
    // Optional features: log and carry on if a pattern is missing (e.g. after a game patch).
    let relic = (|| -> Result<RelicFns, String> {
        let gaitem = one("CSGaitem", "48 8D 44 24 40 48 89 44 24 50 8B 02 89 44 24 40 48 8B 0D ?? ?? ?? ?? 48 85 C9")? + 16;
        let gdisp = unsafe { *((gaitem + 3) as *const i32) } as isize;
        let create = one("RelicCreate", "45 0F B6 E1 4D 8B F0 48 8B DA 48 8B F1 33 FF")? - 0x1E;
        let add_inv = one("RelicAddInv", "45 0F B6 F1 45 8B F8 4C 8B E2 48 8B D9 33 F6")? - 0x24;
        Ok(RelicFns {
            cs_gaitem_global: (gaitem as isize + 7 + gdisp) as usize,
            create: unsafe { std::mem::transmute::<usize, RelicCreateFn>(create) },
            add_inv: unsafe { std::mem::transmute::<usize, RelicAddInvFn>(add_inv) },
        })
    })();
    // Hexinton table: AddSoul(..., target=2) = Sovereign Sigils; reads [PlayerGameData + 0x5C].
    let add_sigils = match one("AddSigils", "?? 8b 41 5c ?? 8b d1") {
        Ok(a) => Some(unsafe { std::mem::transmute::<usize, AddMurkFn>(a) }),
        Err(e) => {
            log(&format!("sigil giving disabled: {e}"));
            None
        }
    };
    let everdark = (|| -> Result<EverdarkFns, String> {
        // Menu builder: mov rcx,[manager]; call get_list (lea rax,[rcx+30h]; ret); mov rdx,rax; lea rcx,[rsp+48h];
        // call copy; ... the loop then reads each byte as `movsx edx,byte [rbx]; add edx,0Ah` (row 10 + b).
        let insn = one("EverdarkMenuLoop", "48 8B 0D ?? ?? ?? ?? E8 ?? ?? ?? ?? 48 8B D0 48 8D 4C 24 48 E8 ?? ?? ?? ?? 90 48 8B 5C 24 50 48 8B 7C 24 58 48 3B DF 0F 84")?;
        let disp = unsafe { *((insn + 3) as *const i32) } as isize;
        let manager_global = (insn as isize + 7 + disp) as usize;
        let get = (insn as isize + 12 + unsafe { *((insn + 8) as *const i32) } as isize) as usize;
        let get_bytes = unsafe { std::slice::from_raw_parts(get as *const u8, 5) };
        if get_bytes != [0x48, 0x8D, 0x41, 0x30, 0xC3] {
            return Err(format!("Everdark list getter at rva {:#x} is not `lea rax,[rcx+30h]; ret`", get - base));
        }
        let set = entry("EverdarkListSet", "48 89 5C 24 10 57 48 83 EC 20 48 8D 79 30 48 8B DA 48 3B FA 74 ?? 4C 8B 42 10 48 8B CF 48 8B 52 08 44 0F B6 4C 24 30 E8 ?? ?? ?? ?? 8B 43 20 89 47 20 8B 43 24")?;
        log(&format!("Everdark schedule manager global at rva {:#x}", manager_global - base));
        Ok(EverdarkFns { manager_global, set: unsafe { std::mem::transmute::<usize, EverdarkSetFn>(set) } })
    })();
    let everdark = match everdark {
        Ok(e) => Some(e),
        Err(e) => {
            log(&format!("offline Everdark list disabled: {e}"));
            None
        }
    };
    let deepnight = (|| -> Result<DeepNightSites, String> {
        let a = one("DoN_OfflineSelect", "E8 ?? ?? ?? ?? 84 C0 0F 85 ?? ?? ?? ?? 48 8D 8B F0 0F 00 00 E8")? + 7;
        let b = one("DoN_OfflineConfirmB", "E8 ?? ?? ?? ?? 84 C0 0F 85 ?? ?? ?? ?? 48 8B 86 C8 0F 00 00 48 8B 48 60 48 39 48 58 0F 84 ?? ?? ?? ?? 83 79 FC 64")? + 7;
        let c = one("DoN_OfflineConfirmC", "E8 ?? ?? ?? ?? 84 C0 0F 85 ?? ?? ?? ?? 49 8B 86 C8 0F 00 00 48 8B 48 60 48 39 48 58 0F 84 ?? ?? ?? ?? 83 79 FC 64")? + 7;
        let row_flag = one("DoN_OfflineRowFlag", "E8 ?? ?? ?? ?? 84 C0 75 0A 83 7D 10 64 75 04 C6 45 23 01")? + 7;
        let depth_imm = one("DoN_OfflineDepthImm", "41 0F B6 57 6D FF 90 08 01 00 00 49 8B 4F 08 48 8B 01 BA 01 00 00 00 FF 90 B8 00 00 00")? + 19;
        let depth_stock = unsafe { *(depth_imm as *const u8) };
        let is_online = call_target(a - 7);
        let card = match one("DoN_OfflineCardHide", DON_CARD_PATTERN) {
            Ok(m) if call_target(m) == is_online => Some(m + DON_CARD_OFFSET),
            Ok(m) => {
                log(&format!("Deep of Night info card patch disabled: call at rva {:#x} targets rva {:#x}, not IsOnline rva {:#x}",
                    m - base, call_target(m) - base, is_online - base));
                None
            }
            Err(e) => {
                log(&format!("Deep of Night info card patch disabled: {e}"));
                None
            }
        };
        Ok(DeepNightSites { jumps: [a, b, c], row_flag, depth_imm, depth_stock, card })
    })();
    let deepnight = match deepnight {
        Ok(d) => Some(d),
        Err(e) => {
            log(&format!("Deep of Night offline bypass disabled: {e}"));
            None
        }
    };
    let relic = match relic {
        Ok(r) => Some(r),
        Err(e) => {
            log(&format!("relic giving disabled: {e}"));
            None
        }
    };
    let item = (|| -> Result<ItemFns, String> {
        let stamp = unsafe {
            let pe = *((base + 0x3C) as *const u32) as usize;
            *((base + pe + 8) as *const u32)
        };
        if stamp != ITEM_DROP_BUILD {
            return Err(format!("game build {stamp:#x} != {ITEM_DROP_BUILD:#x} (fixed TLS address not verified)"));
        }
        let drop = one("ItemDrop", "41 0f b6 e9 41 0f b6 f8 48 8b da 48 8b f1 33 c0 48 89 44 24 30")? - 0x27;
        let fetch = one("TLSSlotFetcherItem", "8D 41 0F 03 C2 83 E0 F0 41 89 00 8B 0D")? + 0xD;
        let tls_index_addr = (fetch as isize + 4 + unsafe { *(fetch as *const i32) } as isize) as usize;
        let mim = one("MapItemMan", "48 8b c8 e8 ?? ?? ?? ?? 0f 28 00 66 0f 7f 44 24 50")? + 0x11;
        let mdisp = unsafe { *((mim + 3) as *const i32) } as isize;
        Ok(ItemFns {
            drop: unsafe { std::mem::transmute::<usize, ItemDropFn>(drop) },
            map_item_man_global: (mim as isize + 7 + mdisp) as usize,
            tls_index: unsafe { *(tls_index_addr as *const u32) },
            tls_value: base + ITEM_DROP_TLS_VALUE_RVA,
        })
    })();
    let item = match item {
        Ok(i) => Some(i),
        Err(e) => {
            log(&format!("item giving disabled: {e}"));
            None
        }
    };
    let pouch_cap = match one("PouchCapacity", POUCH_CAP_PATTERN) {
        Ok(a) => Some(unsafe { std::mem::transmute::<usize, PouchCapFn>(a) }),
        Err(e) => {
            log(&format!("pouch capacity probe disabled: {e}"));
            None
        }
    };
    // Stock game reads both words together. A missing signature disables this optional map hint.
    let layout_manager_global = one("CurrentLayoutRead",
        "48 8B 05 ?? ?? ?? ?? 44 8B B0 48 0B 00 00 8B 88 54 0B 00 00")
        .ok().and_then(|a| rd_u32(a + 3).map(|disp| ((a + 7) as isize + disp as i32 as isize) as usize));
    Ok(Game {
        item,
        relic,
        pouch_cap,
        pouch_set: one("PouchSlotSet", "40 53 48 83 EC 20 48 8B D9 48 81 C1 48 02 00 00 E8 ?? ?? ?? ?? 48 8B CB 48 83 C4 20 5B E9 ?? ?? ?? ?? 48 8D 04 89")
            .ok().map(|p| unsafe { std::mem::transmute::<usize, PouchSlotSetFn>(p) }),
        layout_manager_global,
        base,
        flag_man_global,
        param_repo_global,
        game_data_man_global,
        world_chr_man_global,
        add_murk: unsafe { std::mem::transmute::<usize, AddMurkFn>(add_murk) },
        add_sigils,
        everdark,
        deepnight,
        get_flag: unsafe { std::mem::transmute::<usize, GetFlagFn>(get_flag) },
        set_flag: unsafe { std::mem::transmute::<usize, SetFlagFn>(set_flag) },
    })
}

// ---------------------------------------------------------------- main loop

fn main_thread() {
    START.get_or_init(Instant::now);
    let dir = dll_dir();
    if let Ok(f) = OpenOptions::new().create(true).append(true).open(dir.join("nr_ap_client.log")) {
        let _ = LOG.set(Mutex::new(f));
    }
    log("---- nr_ap_client milestone 0 starting ----");
    let cfg = load_config(&dir);
    let names = load_names(&dir);
    log(&format!("config: port={} poll_ms={} allow_write={} watch={:?} names={}",
        cfg.port, cfg.poll_ms, cfg.allow_write, cfg.watch, names.len()));
    let _ = NAMES.set(names);

    // Patterns are in the unpacked .text; retry briefly in case the protector is still unpacking.
    let mut game = None;
    for attempt in 0..60 {
        match resolve() {
            Ok(g) => {
                game = Some(g);
                break;
            }
            Err(e) => {
                if attempt % 10 == 0 {
                    log(&format!("resolve failed (attempt {attempt}): {e}"));
                }
                std::thread::sleep(Duration::from_secs(1));
            }
        }
    }
    let Some(game) = game else {
        log("giving up: could not resolve game functions");
        return;
    };
    let _ = GAME.set(game);
    let game = GAME.get().unwrap();

    let _ = SHARED.set(Mutex::new(Shared {
        watch: cfg.watch.clone(),
        last: HashMap::new(),
        changes: Vec::new(),
        seq: 0,
        snapshot: None,
    }));

    let port = cfg.port;
    let allow_write = cfg.allow_write;
    if allow_write && trial_skills::is_trial(&std::env::var("NIGHTREIGN_AP_HERO_TRIAL_NONCE").unwrap_or_default()) {
        std::thread::spawn(trial_skills::apply_at_boot);
    }
    ITEM_DROP_ON.store(cfg.item_drop, Ordering::SeqCst);
    std::thread::spawn(move || http_server(port, allow_write));
    if allow_write {
        std::thread::spawn(ability_lock_thread); // idle unless the AP client sets a skill/ult lock
    }
    if allow_write && cfg.pause_hotkey {
        std::thread::spawn(hotkey_thread);
        std::thread::spawn(hero_guard_thread);
    }

    if allow_write {
        std::thread::spawn(apply_boot_params); // pinned layouts etc.: must land before the game caches them
        std::thread::spawn(fmg_prescan_thread); // message tables cached before the Bazaar menu needs them
        std::thread::spawn(hide_ap_page_rows);  // no leftover rows on the AP Shop page before the client syncs
    }

    // Wait for the flag manager to exist (it's created during game boot).
    while game.man() == 0 {
        std::thread::sleep(Duration::from_millis(500));
    }
    log(&format!("CSEventFlagMan ready at {:#x}", game.man()));

    // In-game overlay: hook DX12 only once the game has booted (its swapchain exists by then).
    if cfg.overlay {
        let (module, key, scale) = (SELF_MODULE.load(Ordering::SeqCst), cfg.overlay_key, cfg.overlay_scale);
        overlay::ALPHA_X100.store((cfg.overlay_alpha.clamp(0.0, 1.0) * 100.0) as u32, Ordering::Relaxed);
        overlay::POS_X.store(cfg.overlay_pos.0, Ordering::Relaxed);
        overlay::POS_Y.store(cfg.overlay_pos.1, Ordering::Relaxed);
        overlay::WIDTH.store(cfg.overlay_width, Ordering::Relaxed);
        overlay::LAYOUT_GEN.fetch_add(1, Ordering::Relaxed);
        overlay::MAX_LINES.store(cfg.overlay_lines, Ordering::Relaxed);
        overlay::FADE_S.store(cfg.overlay_fade, Ordering::Relaxed);
        overlay::SHOW_PROGRESS.store(cfg.overlay_progress, Ordering::Relaxed);
        overlay::MINIMAP_ON.store(cfg.overlay_minimap, Ordering::Relaxed);
        overlay::MINIMAP_SIZE.store(cfg.overlay_minimap_size, Ordering::Relaxed);
        overlay::set_minimap_key(cfg.overlay_minimap_key);
        overlay::set_options_key(cfg.overlay_options_key);
        overlay::MINIMAP_DETAIL.store(cfg.overlay_minimap_detail.min(4), Ordering::Relaxed);
        overlay::MINIMAP_ZOOM.store(cfg.overlay_minimap_zoom.clamp(1, 8), Ordering::Relaxed);
        overlay::set_minimap_zoom_key(cfg.overlay_minimap_zoom_key);
        // the map window's opacity follows overlay_alpha unless overlay_minimap_alpha is set
        let map_alpha = if cfg.overlay_minimap_alpha >= 0.0 { cfg.overlay_minimap_alpha.min(1.0) * 100.0 }
                        else { overlay::ALPHA_X100.load(Ordering::Relaxed) as f32 };
        overlay::MAP_ALPHA_X100.store(map_alpha as u32, Ordering::Relaxed);
        // Last session's window positions/sizes (overlay_layout.txt: "main x y w h" / "map x y w h").
        let layout_file = dll_dir().join("overlay_layout.txt");
        if let Ok(text) = std::fs::read_to_string(&layout_file) {
            for line in text.lines() {
                let v: Vec<f32> = line.split_whitespace().skip(1).filter_map(|x| x.parse().ok()).collect();
                if v.len() == 4 && v[2] >= 100.0 && v[3] >= 50.0 {
                    let r = Some([v[0], v[1], v[2], v[3]]);
                    match line.split_whitespace().next() {
                        Some("main") => *overlay::SAVED_MAIN.lock().unwrap() = r,
                        Some("map") => *overlay::SAVED_MAP.lock().unwrap() = r,
                        _ => {}
                    }
                }
                // in-overlay options ("opt <name> <value>"): last session's choices win over the ini
                let w: Vec<&str> = line.split_whitespace().collect();
                if w.len() == 3 && w[0] == "opt" {
                    if let Ok(v) = w[2].parse::<u32>() {
                        overlay::apply_option(w[1], v);
                    }
                }
            }
        }
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_secs(3));
            overlay::start(module, key, scale);
            // save the layout whenever it changes (checked every 2 s)
            let mut saved = String::new();
            loop {
                std::thread::sleep(Duration::from_secs(2));
                let fmt = |n: &str, r: Option<[f32; 4]>| r.map(|r| format!("{n} {:.0} {:.0} {:.0} {:.0}\n", r[0], r[1], r[2], r[3])).unwrap_or_default();
                let now = fmt("main", *overlay::CUR_MAIN.lock().unwrap()) + &fmt("map", *overlay::CUR_MAP.lock().unwrap())
                    + &overlay::options_text();
                if !now.is_empty() && now != saved {
                    if std::fs::write(&layout_file, &now).is_ok() {
                        saved = now;
                    }
                }
            }
        });
    } else {
        log("overlay: disabled in nr_ap_client.ini");
    }

    let mut first_pass = true;
    let mut tick: u64 = 0;
    loop {
        let _ = world_now(&game); // keep the last open-world position fresh (POI interiors have no world xz)
        {
            let area = player_hp_addr(&game).and(player_pos(&game)).map(|p| p.area);
            let mut e = EXPEDITION.lock().unwrap();
            let before = (e.seq, e.place);
            expedition_step(&mut e, area, Instant::now());
            if (e.seq, e.place) != before {
                log(&format!("expedition: {:?} (seq {})", e.place, e.seq));
            }
        }
        let ranges = SHARED.get().unwrap().lock().unwrap().watch.clone();
        let mut found = Vec::new();
        for (a, b) in ranges {
            for flag in a..=b {
                if let Some(v) = game.get(flag) {
                    found.push((flag, v));
                }
            }
        }
        {
            let mut sh = SHARED.get().unwrap().lock().unwrap();
            let ms = START.get().unwrap().elapsed().as_millis();
            let mut on_count = 0;
            let mut world: Option<Option<(f32, f32)>> = None; // read lazily, once per pass, only if needed
            for (flag, v) in found {
                if v {
                    on_count += 1;
                }
                let prev = sh.last.insert(flag, v);
                if !first_pass && prev != Some(v) && !(prev.is_none() && !v) {
                    sh.seq += 1;
                    let seq = sh.seq;
                    let w = *world.get_or_insert_with(|| world_now(&game));
                    sh.changes.push(Change { seq, ms, flag, value: v, world: w });
                    if sh.changes.len() > 5000 {
                        sh.changes.drain(..1000);
                    }
                    log(&format!("FLAG {} -> {}", flag_label(flag), v as u8));
                }
            }
            if first_pass {
                log(&format!("initial pass: {} watched flags, {} ON", sh.last.len(), on_count));
            }
        }
        first_pass = false;
        // Level cap: re-apply about once a second while one is set (param reloads, a new character, a level-up
        // that raised the floor).
        tick = tick.wrapping_add(1);
        if LEVEL_CAP.load(Ordering::Relaxed) != 0 && tick % (1000 / cfg.poll_ms.max(50)).max(1) == 0 {
            let _ = apply_level_cap(&game);
        }
        std::thread::sleep(Duration::from_millis(cfg.poll_ms));
    }
}

// ---------------------------------------------------------------- HTTP API

static ITEM_DROP_ON: AtomicBool = AtomicBool::new(false);

fn http_server(port: u16, allow_write: bool) {
    let listener = match TcpListener::bind(("127.0.0.1", port)) {
        Ok(l) => l,
        Err(e) => {
            log(&format!("HTTP bind 127.0.0.1:{port} failed: {e}"));
            return;
        }
    };
    log(&format!("HTTP API on http://127.0.0.1:{port}/ (allow_write={allow_write})"));
    for stream in listener.incoming().flatten() {
        let _ = handle(stream, allow_write);
    }
}

fn query(q: &str, key: &str) -> Option<String> {
    q.split('&').find_map(|kv| {
        let (k, v) = kv.split_once('=')?;
        (k == key).then(|| v.to_string())
    })
}

fn handle(mut s: TcpStream, allow_write: bool) -> std::io::Result<()> {
    s.set_read_timeout(Some(Duration::from_secs(2)))?;
    // Read until the end of the request head (batched /paramsetmany URLs can be long); 64 KiB cap.
    let mut buf = vec![0u8; 65536];
    let mut n = 0usize;
    loop {
        let got = s.read(&mut buf[n..])?;
        n += got;
        if got == 0 || n == buf.len() || buf[..n].windows(4).any(|w| w == b"\r\n\r\n") {
            break;
        }
    }
    let req = String::from_utf8_lossy(&buf[..n]);
    let target = req.split_whitespace().nth(1).unwrap_or("/");
    let (path, q) = target.split_once('?').unwrap_or((target, ""));
    if path == "/flags" {
        // the AP client's sync loop polls flags every couple of seconds: the overlay uses this to say when it's gone
        overlay::CLIENT_SEEN_MS.store(overlay::now_ms(), Ordering::Relaxed);
    }
    let game = GAME.get().unwrap();
    let num = |k: &str| query(q, k).and_then(|v| v.parse::<u32>().ok());

    let (code, body) = match path {
        "/" | "/help" => (200, HELP.to_string()),
        "/herotrial" => {
            // An explicit /launch hero-trial passes a fresh nonce through the child process environment.
            // Echo only the expected format. This identifies a process, not a successful in-game action.
            let nonce = std::env::var("NIGHTREIGN_AP_HERO_TRIAL_NONCE").unwrap_or_default();
            let valid = nonce.len() == 64 && nonce.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c));
            (200, if valid { nonce } else { String::new() })
        }
        "/status" => {
            let sh = SHARED.get().unwrap().lock().unwrap();
            (200, format!(
                "{{\"flag_man\":\"{:#x}\",\"flag_man_global_rva\":\"{:#x}\",\"watch\":\"{:?}\",\"watched\":{},\"changes\":{},\"allow_write\":{},\"credit_session\":\"{}\",\"credit_scope\":\"{}\",\"hooked\":{:?}}}",
                game.man(), game.flag_man_global - game.base, sh.watch, sh.last.len(), sh.seq, allow_write,
                credit::session(), credit::scope(), *HOOKED.lock().unwrap()))
        }
        "/apcredit" => {
            let kind = query(q, "kind").unwrap_or_default();
            let amount = num("amount").unwrap_or(0);
            let index = num("index").unwrap_or(0);
            let valid_amount = match kind.as_str() {
                "murk" => (1..=1_000_000).contains(&amount),
                "earth" | "sigil" => (1..=999).contains(&amount),
                _ => false,
            };
            if credit::scope().is_empty() || query(q, "scope").as_deref() != Some(credit::scope())
                || query(q, "session").as_deref() != Some(credit::session()) {
                (409, "game session or seed changed".into())
            } else if !valid_amount || index == 0 {
                (400, "unknown credit or invalid amount/index".into())
            } else {
                let result = credit::apply(&kind, index, amount, || {
                    if !allow_write || game.get(6001) != Some(true) { return false; }
                    let Some(pgd) = rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 8))
                        .filter(|p| *p > 0x10000) else { return false; };
                    let give = if kind == "murk" { Some(game.add_murk) } else { game.add_sigils };
                    let Some(give) = give else { return false; };
                    unsafe { give(pgd, amount as i32) };
                    log(&format!("AP credit {kind} #{index} +{amount}"));
                    true
                });
                match result {
                    Some(paid) => (200, format!("{{\"credited\":{paid}}}")),
                    None => (409, "receipt conflict".into()),
                }
            }
        }
        "/flag" => match num("id") {
            Some(id) => match game.get(id) {
                Some(v) => (200, format!("{{\"id\":{id},\"value\":{}}}", v as u8)),
                None => (503, "flag manager not ready".into()),
            },
            None => (400, "need ?id=".into()),
        },
        "/set" => {
            if !allow_write {
                (403, "writes disabled: set allow_write=1 in nr_ap_client.ini".into())
            } else {
                match (num("id"), num("v")) {
                    (Some(id), Some(v)) => {
                        let ok = game.set(id, v != 0);
                        log(&format!("API set {} = {} (ok={ok})", flag_label(id), v));
                        (200, format!("{{\"id\":{id},\"set\":{},\"ok\":{ok}}}", v != 0))
                    }
                    _ => (400, "need ?id=&v=".into()),
                }
            }
        }
        "/changes" => {
            let since = query(q, "since").and_then(|v| v.parse::<u64>().ok()).unwrap_or(0);
            let sh = SHARED.get().unwrap().lock().unwrap();
            let mut out = String::from("seq\tms\tflag\tvalue\tname\tworld_x\tworld_z\n");
            for c in sh.changes.iter().filter(|c| c.seq > since) {
                let name = NAMES.get().and_then(|n| n.get(&c.flag)).map(String::as_str).unwrap_or("");
                let (wx, wz) = c.world.map(|(x, z)| (format!("{x:.1}"), format!("{z:.1}"))).unwrap_or_default();
                out.push_str(&format!("{}\t{}\t{}\t{}\t{}\t{}\t{}\n", c.seq, c.ms, c.flag, c.value as u8, name, wx, wz));
            }
            (200, out)
        }
        "/watch" => match query(q, "add") {
            Some(r) => {
                let ranges = parse_ranges(&r.replace("%2C", ","));
                let mut sh = SHARED.get().unwrap().lock().unwrap();
                sh.watch.extend(ranges.iter().copied());
                log(&format!("API watch add {ranges:?}"));
                (200, format!("watching {:?}", sh.watch))
            }
            None => (400, "need ?add=a-b".into()),
        },
        "/snap" => {
            // ?from=A&to=B, or ?ranges=a-b,c-d (several ranges, 150M flags in total) for discovery diffs.
            let ranges: Vec<(u32, u32)> = match (num("from"), num("to"), query(q, "ranges")) {
                (Some(a), Some(b), _) => vec![(a, b)],
                (_, _, Some(r)) => parse_ranges(&r.replace("%2C", ",")),
                _ => Vec::new(),
            };
            let total: u64 = ranges.iter().map(|&(a, b)| (b.saturating_sub(a)) as u64 + 1).sum();
            if ranges.is_empty() || ranges.iter().any(|&(a, b)| b < a) || total > 150_000_000 {
                (400, "need ?from=&to= or ?ranges=a-b,c-d (150M flags max in total)".into())
            } else {
                let mut snaps = Vec::new();
                let mut on = 0;
                for &(a, b) in &ranges {
                    let mut bits = vec![0u8; ((b - a) as usize / 8) + 1];
                    for f in a..=b {
                        if game.get(f) == Some(true) {
                            let i = (f - a) as usize;
                            bits[i / 8] |= 1 << (i % 8);
                            on += 1;
                        }
                    }
                    snaps.push((a, b, bits));
                }
                SHARED.get().unwrap().lock().unwrap().snapshot = Some(snaps);
                log(&format!("API snapshot {ranges:?}: {on} ON"));
                (200, format!("snapshot {ranges:?}: {on} flags ON"))
            }
        }
        "/diff" => {
            let snap = SHARED.get().unwrap().lock().unwrap().snapshot.clone();
            match snap {
                Some(snaps) => {
                    let mut out = String::from("flag\tbefore\tafter\tname\n");
                    let mut n = 0;
                    for (a, b, bits) in snaps {
                        for f in a..=b {
                            let i = (f - a) as usize;
                            let before = bits[i / 8] & (1 << (i % 8)) != 0;
                            let after = game.get(f) == Some(true);
                            if before != after {
                                n += 1;
                                let name = NAMES.get().and_then(|m| m.get(&f)).map(String::as_str).unwrap_or("");
                                out.push_str(&format!("{f}\t{}\t{}\t{name}\n", before as u8, after as u8));
                            }
                        }
                    }
                    log(&format!("API diff: {n} changed"));
                    (200, out)
                }
                None => (400, "no snapshot: call /snap first".into()),
            }
        }
        "/flags" => match query(q, "ids") {
            // Batch read: ?ids=150,151,1009101  ->  "150=1,151=0,..."  (empty values when not ready)
            Some(ids) => {
                let ready = game.man() != 0;
                let out: Vec<String> = ids
                    .replace("%2C", ",")
                    .split(',')
                    .filter_map(|s| s.trim().parse::<u32>().ok())
                    .map(|id| match game.get(id) {
                        Some(v) if ready => format!("{id}={}", v as u8),
                        _ => format!("{id}="),
                    })
                    .collect();
                (200, out.join(","))
            }
            None => (400, "need ?ids=a,b,c".into()),
        },
        "/paramsetmany" => {
            // Many writes to one param table in one request: ?name=X&w=ROW.OFF.KIND.VALUE;... (KIND w = u32, b = u8).
            // Stops at the first failure and reports how many were applied (the client resends the rest).
            if !allow_write {
                (403, "writes disabled".into())
            } else if let (Some(name), Some(list)) = (query(q, "name"), query(q, "w")) {
                match param_tables().into_iter().find(|t| t.name == name) {
                    Some(t) => {
                        let mut done = 0usize;
                        let mut err = String::new();
                        for item in list.split(';').filter(|x| !x.is_empty()) {
                            let f: Vec<&str> = item.split('.').collect();
                            // ROW = a row id, or "#N" = the N-th row (tables with duplicate ids, e.g. ItemTableParam)
                            // "#N" or "pN" (URL-safe: clients may treat the text after a '#' as a fragment and drop it)
                            let row_of = |r: &str| match r.strip_prefix('#').or_else(|| r.strip_prefix('p')) {
                                Some(n) => n.parse::<usize>().ok().and_then(|n| param_row_at(&t, n)).map(|(_, a)| a),
                                None => r.parse::<u32>().ok().and_then(|id| param_row(&t, id)),
                            };
                            let parsed = (f.len() == 4).then(|| (row_of(f[0]), f[1].parse::<usize>(), f[2], f[3].parse::<u32>()));
                            let ok = match parsed {
                                Some((addr, Ok(off), kind, Ok(v))) => match addr {
                                    Some(row) if kind == "w" && off + 4 <= t.row_size => wr_u32(row + off, v),
                                    Some(row) if kind == "b" && off < t.row_size && v <= 0xFF => wr_u8(row + off, v as u8),
                                    _ => false,
                                },
                                _ => false,
                            };
                            if !ok {
                                err = item.to_string();
                                break;
                            }
                            done += 1;
                        }
                        if err.is_empty() {
                            (200, format!("{{\"ok\":true,\"done\":{done}}}"))
                        } else {
                            (200, format!("{{\"ok\":false,\"done\":{done},\"failed\":\"{err}\"}}"))
                        }
                    }
                    None => (404, format!("param {name} not found (game data loaded yet?)")),
                }
            } else {
                (400, "need ?name=&w=ROW.OFF.KIND.VALUE;...".into())
            }
        }
        "/paramset" => {
            // Write one u32 field: ?name=HeroParam&id=1&off=20&u32=6000   (off is a byte offset, decimal)
            // or one byte: ?name=CharaInitParam&id=50000&off=191&u8=2
            if !allow_write {
                (403, "writes disabled: set allow_write=1 in nr_ap_client.ini".into())
            } else if let (Some(name), Some(id), Some(off), Some(v)) = (query(q, "name"), num("id"), num("off"), num("u8")) {
                match param_tables().into_iter().find(|t| t.name == name) {
                    Some(t) if (off as usize) < t.row_size && v <= 0xFF => match param_row(&t, id) {
                        Some(row) => {
                            let before = rd_u32(row + off as usize).map(|b| b & 0xFF);
                            let ok = wr_u8(row + off as usize, v as u8);
                            if before != Some(v) {
                                log(&format!("API paramset {name}[{id}]+{off:#x} (u8): {before:?} -> {v} (ok={ok})"));
                            }
                            (200, format!("{{\"ok\":{ok},\"before\":{}}}", before.map(|b| b as i64).unwrap_or(-1)))
                        }
                        None => (404, format!("row {id} not found in {name}")),
                    },
                    Some(_) => (400, "offset outside row (or u8 > 255)".into()),
                    None => (404, format!("param {name} not found (game data loaded yet?)")),
                }
            } else {
                match (query(q, "name"), num("id"), num("off"), num("u32")) {
                    (Some(name), Some(id), Some(off), Some(v)) => {
                        match param_tables().into_iter().find(|t| t.name == name) {
                            Some(t) if (off as usize) + 4 <= t.row_size => match param_row(&t, id) {
                                Some(row) => {
                                    let before = rd_u32(row + off as usize);
                                    let ok = wr_u32(row + off as usize, v);
                                    if before != Some(v) {
                                        log(&format!("API paramset {name}[{id}]+{off:#x}: {before:?} -> {v} (ok={ok})"));
                                    }
                                    (200, format!("{{\"ok\":{ok},\"before\":{}}}", before.map(|b| b as i64).unwrap_or(-1)))
                                }
                                None => (404, format!("row {id} not found in {name}")),
                            },
                            Some(_) => (400, "offset outside row".into()),
                            None => (404, format!("param {name} not found (game data loaded yet?)")),
                        }
                    }
                    _ => (400, "need ?name=&id=&off=&u32=".into()),
                }
            }
        }
        "/tips" => {
            // Tutorial popups (Astra task 20, static): options object = [[GameDataMan] + 0x98]; byte +0x2E: 1 = show
            // ordinary automatic tutorial popups (factory default), 0 = don't (forced prompts can still appear).
            // ?set=0 (allow_write=1) writes 0 once if it's 1. Anything other than 0 / 1 there is left alone.
            match rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 0x98)).filter(|&o| o > 0x10000) {
                None => (409, "{\"ok\":false,\"error\":\"options not loaded\"}".into()),
                Some(opt) => {
                    let before = rd_bytes(opt + 0x2E, 1).map(|b| b[0]).unwrap_or(255);
                    let want = num("set") == Some(0);
                    if before > 1 {
                        (409, format!("{{\"ok\":false,\"error\":\"unexpected tutorial byte {before}\"}}"))
                    } else if want && before == 1 && !allow_write {
                        (403, "writes disabled: set allow_write=1 in nr_ap_client.ini".into())
                    } else {
                        if want && before == 1 {
                            wr_u8(opt + 0x2E, 0);
                        }
                        let after = rd_bytes(opt + 0x2E, 1).map(|b| b[0]).unwrap_or(255);
                        (200, format!("{{\"ok\":{},\"before\":{before},\"tips\":{after}}}", !want || after == 0))
                    }
                }
            }
        }
        "/solo" => {
            // Expeditions -> Number of Players (Astra 0g, static): menu save data owner = [[GameDataMan] + 0xA8];
            // its child at +0x1028 is CSMenuSimpleSaveDataChunk<0x11, MENU_MATCHING_SETTINGS_SAVEDATA> (vtable RVA
            // 0x2C433C0); payload at +0x1030, number of players = its last byte (+0x104F): 0 Three, 1 Two, 2 One. The
            // menu copies it into the dialog when it opens. ?set=1 (allow_write=1) writes One once if it isn't already.
            const MATCH_CHUNK_VT: usize = 0x2C433C0;
            match rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 0xA8)).filter(|&o| o > 0x10000) {
                None => (409, "{\"ok\":false,\"error\":\"menu save data not loaded\"}".into()),
                Some(owner) => {
                    let vt = rd_u64(owner + 0x1028).unwrap_or(0);
                    if vt != game.base + MATCH_CHUNK_VT {
                        (409, format!("{{\"ok\":false,\"error\":\"unexpected menu chunk vtable {:#x}\"}}", vt))
                    } else {
                        let before = rd_bytes(owner + 0x104F, 1).map(|b| b[0]).unwrap_or(255);
                        let want = num("set") == Some(1);
                        if want && before != 2 && !allow_write {
                            (403, "writes disabled: set allow_write=1 in nr_ap_client.ini".into())
                        } else {
                            if want && before != 2 {
                                wr_u8(owner + 0x104F, 2);
                            }
                            let after = rd_bytes(owner + 0x104F, 1).map(|b| b[0]).unwrap_or(255);
                            (200, format!("{{\"ok\":{},\"before\":{},\"players\":{}}}", after == 2 || !want,
                                          before, after))
                        }
                    }
                }
            }
        }
        "/flask" => {
            // Flask charges (live + static 2026-11-23): max = PlayerGameData + 0xFF (u8; the church pickup routine
            // 0x5FDAD0 raises it via SetMaxFlasks 0x20D9D0, which also clamps the current count); current = the
            // quantity (+0x08) of the filled-flask goods entry (odd ids 1001..1025 / 50201.., EquipParamGoods +0x6D
            // = 1) in the inventory list at PlayerGameData + 0x3A0. ?take=1 (allow_write=1): church_flask_reward
            // "replace" - the church's charge becomes the AP item: max - 1 and current - 1 (current never set to 0
            // here: an emptied flask is swapped to its "empty" goods id by the game, which we don't emulate).
            match rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 8)).filter(|&p| p > 0x10000) {
                Some(pgd) => {
                    let entry = flask_entry(pgd);
                    let max = rd_bytes(pgd + 0xFF, 1).map(|b| b[0]).unwrap_or(0);
                    let cur = entry.and_then(|e| rd_u32(e + 8));
                    if num("take") == Some(1) {
                        // Idempotent per op id (Astra's review: a lost reply + retry took a second charge): the
                        // same op returns the first answer. Terminal refusals are HTTP 200 + ok:false so the
                        // client can tell them from a transport failure. Minimums: max and current stay >= 1.
                        let op = num("op");
                        let mut last = LAST_FLASK_OP.lock().unwrap();
                        match (op, last.as_ref()) {
                            (Some(o), Some((lo, body))) if *lo == o => (200, body.clone()),
                            _ if !allow_write => (403, "writes disabled".into()),
                            _ => {
                                let body = if entry.is_none() || cur.is_none() {
                                    "{\"ok\":false,\"terminal\":true,\"error\":\"no flask in the inventory\"}".to_string()
                                } else if max <= 1 {
                                    format!("{{\"ok\":false,\"terminal\":true,\"error\":\"max flasks at the minimum\",\"max\":{max}}}")
                                } else {
                                    let (e, c) = (entry.unwrap(), cur.unwrap());
                                    let ok_max = wr_u8(pgd + 0xFF, max - 1);
                                    let want_cur = if c > 1 { c - 1 } else { c };
                                    let ok_cur = want_cur == c || wr_u32(e + 8, want_cur);
                                    let (max2, cur2) = (rd_bytes(pgd + 0xFF, 1).map(|b| b[0]).unwrap_or(0), rd_u32(e + 8));
                                    let verified = ok_max && ok_cur && max2 == max - 1 && cur2 == Some(want_cur);
                                    format!("{{\"ok\":{verified},\"max\":{max2},\"current\":{},\"took_current\":{},\"before\":[{max},{c}]}}",
                                            cur2.map(|c| c as i64).unwrap_or(-1), want_cur != c)
                                };
                                if let Some(o) = op {
                                    *last = Some((o, body.clone()));
                                }
                                (200, body)
                            }
                        }
                    } else {
                        (200, format!("{{\"ok\":true,\"max\":{max},\"current\":{},\"entry\":\"{:#x}\"}}",
                                      cur.map(|c| c as i64).unwrap_or(-1), entry.unwrap_or(0)))
                    }
                }
                None => (503, "no character loaded".into()),
            }
        }
        "/mem" => {
            // Research, read-only: hex dump of the player object (base=p), its module table (m), physics module (f),
            // WorldChrMan (w), or a pointer followed from one of them (&deref=OFF: base = *(base+OFF)).
            // ?base=p&off=0&len=4096 (len <= 16384).
            let root = (|| {
                let wcm = rd_u64(game.world_chr_man_global)?;
                let player = rd_u64(wcm + 0x174E8)?;
                let modules = rd_u64(player + 0x1B8)?;
                Some(match query(q, "base").as_deref() {
                    Some("w") => wcm,
                    Some("g") => rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 8))?, // PlayerGameData
                    Some("m") => modules,
                    Some("f") => rd_u64(modules + 0x68)?,
                    _ => player,
                })
            })();
            let parse = |k: &str| query(q, k).and_then(|v| {
                let v = v.trim_start_matches("0x");
                usize::from_str_radix(v, if query(q, k).is_some_and(|s| s.starts_with("0x")) { 16 } else { 10 }).ok()
            });
            let base = match (root, parse("deref")) {
                (Some(b), Some(d)) => rd_u64(b + d),
                (b, None) => b,
                _ => None,
            };
            let (off, len) = (parse("off").unwrap_or(0), parse("len").unwrap_or(0x1000).min(0x4000));
            match base.filter(|&b| b > 0x10000).and_then(|b| rd_bytes(b + off, len).map(|v| (b, v))) {
                Some((b, v)) => (200, format!("{:#x}\n{}", b + off, v.iter().map(|x| format!("{x:02x}")).collect::<String>())),
                None => (503, "unreadable".into()),
            }
        }
        "/flipper" => match flipper() {
            // Dump plausible floats in CSFlipper (0.05..20.0) to locate the game-speed field.
            Some(f) => {
                let mut out = format!("CSFlipper at {f:#x}; speed offset {:#x}\noffset\tvalue\n",
                                      SPEED_OFFSET.load(Ordering::SeqCst));
                for off in (0..0x800usize).step_by(4) {
                    if let Some(v) = read_f32(f + off) {
                        if (0.05..=20.0).contains(&v) {
                            out.push_str(&format!("{off:#06x}\t{v}\n"));
                        }
                    }
                }
                (200, out)
            }
            None => (503, "CSFlipper not found".into()),
        },
        "/speed" => match speed_addr() {
            Some(a) => match query(q, "v").and_then(|v| v.parse::<f32>().ok()) {
                Some(v) if allow_write && (0.0..=10.0).contains(&v) => {
                    let ok = wr_u32(a, v.to_bits());
                    log(&format!("API speed -> {v} (ok={ok})"));
                    (200, format!("{{\"speed\":{v},\"ok\":{ok}}}"))
                }
                Some(_) => (403, "needs allow_write=1 and 0 <= v <= 10".into()),
                None => (200, format!("{{\"speed\":{}}}", read_f32(a).unwrap_or(-1.0))),
            },
            None => (503, "CSFlipper not found".into()),
        },
        "/waves" => match wave_flag() {
            // ?v=1 freezes the night circle, ?v=0 resumes; no v = read
            Some(w) => match num("v") {
                Some(v) if allow_write => {
                    let ok = wr_u8(w, (v != 0) as u8);
                    log(&format!("API waves frozen={} ok={ok}", v != 0));
                    (200, format!("{{\"frozen\":{},\"ok\":{ok}}}", v != 0))
                }
                Some(_) => (403, "needs allow_write=1".into()),
                None => (200, format!("{{\"flag\":{}}}", rd_bytes(w, 1).map(|b| b[0] as i32).unwrap_or(-1))),
            },
            None => (503, "WaveFlag not found".into()),
        },
        "/player" => match player_hp_addr(game) {
            Some(a) => match (rd_u32(a), rd_u32(a + 4)) {
                (Some(hp), Some(max)) => {
                    let mut out = format!("{{\"hp\":{},\"max_hp\":{}", hp as i32, max as i32);
                    if let Some(snapshot) = game.layout_manager_global.and_then(rd_u64)
                        .filter(|&ptr| ptr > 0x10000).and_then(|ptr| rd_bytes(ptr + 0xb48, 16)) {
                        let pattern = i32::from_le_bytes(snapshot[..4].try_into().unwrap());
                        let seed = u32::from_le_bytes(snapshot[12..16].try_into().unwrap());
                        if pattern >= 0 && seed != 0 {
                            out.push_str(&format!(",\"layout_pattern\":{pattern},\"layout_seed\":{seed}"));
                        }
                    }
                    if let Some(p) = player_pos(game) {
                        out.push_str(&format!(
                            ",\"local\":[{:.2},{:.2},{:.2}],\"map\":\"m{:02}_{:02}_{:02}_{:02}\"",
                            p.local[0], p.local[1], p.local[2], p.area, p.grid_x, p.grid_z, p.lod
                        ));
                        if let Some((x, z)) = tracked_world(&p) {
                            // outside: live position; in a POI interior: the last outside position
                            out.push_str(&format!(",\"world\":[{x:.1},{z:.1}],\"world_live\":{}", p.world_xz().is_some()));
                        }
                        if query(q, "ids").is_some() {
                            // Research (?ids=1): every u32 that looks like an open-world map id (m60_XX_ZZ_LL) in the
                            // player object and its physics module, to find the field the local position counts from.
                            out.push_str(&format!(",\"ids\":\"{}\"", map_id_fields(game)));
                        }
                    }
                    out.push('}');
                    (200, out)
                }
                _ => (503, "no character loaded".into()),
            },
            None => (503, "no character loaded".into()),
        },
        "/abilities" => {
            // Read skill/ult cooldowns; ?skill_lock=off|zero|max&ult_lock=off|zero|max sets the hold (allow_write=1).
            let mode = |v: &str| match v {
                "zero" => Some(1u8),
                "max" => Some(2u8),
                "flag" => Some(3u8),
                "off" => Some(0u8),
                _ => None,
            };
            let mut set_err = false;
            for (key, lock) in [("skill_lock", &SKILL_LOCK), ("ult_lock", &ULT_LOCK)] {
                if let Some(v) = query(q, key) {
                    match (allow_write, mode(&v)) {
                        (true, Some(m)) => lock.store(m, Ordering::Relaxed),
                        _ => set_err = true,
                    }
                }
            }
            let names = ["off", "zero", "max", "flag"];
            let (s, u) = (SKILL_LOCK.load(Ordering::Relaxed) as usize, ULT_LOCK.load(Ordering::Relaxed) as usize);
            match ability_module(game) {
                Some(m) => {
                    let f = |o: usize| rd_u32(m + o).map(f32::from_bits).unwrap_or(f32::NAN);
                    let has = rd_bytes(m + 0x20, 1).map(|b| b[0] as i32).unwrap_or(-1);
                    (if set_err { 400 } else { 200 }, format!(
                        "{{\"ok\":{},\"skill\":[{:.2},{:.2}],\"ult\":[{:.2},{:.2}],\"has_skill\":{has},\"skill_lock\":\"{}\",\"ult_lock\":\"{}\"}}",
                        !set_err, f(0x28), f(0x2C), f(0x14), f(0x18), names[s.min(3)], names[u.min(3)]))
                }
                None => (if set_err { 400 } else { 200 }, format!(
                    "{{\"ok\":{},\"player\":false,\"skill_lock\":\"{}\",\"ult_lock\":\"{}\"}}",
                    !set_err, names[s.min(3)], names[u.min(3)])),
            }
        }
        "/murk" => {
            // Current Murk = PlayerGameData + 0xD0 (the AddMurk function this client already uses opens with
            // `mov eax, [rcx+0xD0]` on PlayerGameData). ?spend=N subtracts N if affordable (allow_write=1).
            // EXPERIMENTAL: offset inferred from the AddMurk code, verify live.
            match rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 8)) {
                Some(pgd) if pgd > 0x10000 => {
                    let bal = rd_u32(pgd + 0xD0).unwrap_or(0);
                    match num("spend") {
                        None => (200, format!("{{\"ok\":true,\"murk\":{bal}}}")),
                        Some(_) if !allow_write => (403, "writes disabled: set allow_write=1 in nr_ap_client.ini".into()),
                        Some(n) if n > bal => (200, format!("{{\"ok\":false,\"murk\":{bal},\"error\":\"not enough Murk\"}}")),
                        Some(n) => {
                            let ok = wr_u32(pgd + 0xD0, bal - n);
                            log(&format!("API murk spend {n}: {bal} -> {} ok={ok}", bal - n));
                            (200, format!("{{\"ok\":{ok},\"murk\":{}}}", bal - n))
                        }
                    }
                }
                _ => (503, "no character loaded".into()),
            }
        }
        "/give_item" if !ITEM_DROP_ON.load(Ordering::SeqCst) => {
            (403, "item drop is off: it crashed the game in testing (set item_drop = 1 in nr_ap_client.ini to retry)".into())
        }
        "/give_item" => {
            // ?id=FULLID[&qty=N] drops an item at the player (Hexinton "Spawn as drop"). FULLID includes the category:
            // weapon 0x0xxxxxxx, protector 0x1.., accessory (talisman) 0x2.., goods 0x4.. (qty 1-8 for goods only).
            // EXPERIMENTAL, build-gated (see ITEM_DROP_BUILD), needs a loaded character and allow_write=1.
            match (allow_write, &game.item, num("id")) {
                (false, _, _) => (403, "writes disabled: set allow_write=1 in nr_ap_client.ini".into()),
                (_, None, _) => (503, "item giving not available on this game build".into()),
                (_, _, None) => (400, "need ?id=FULLID[&qty=N]".into()),
                (true, Some(f), Some(id)) => match rd_u64(f.map_item_man_global) {
                    Some(mim) if mim > 0x10000 => {
                        let qty = if id >> 28 == 4 { num("qty").unwrap_or(1).clamp(1, 8) } else { 1 } as u8;
                        // The table's ItemData template (9 qwords; CE's alloc is zeroed past it), then the fields.
                        let template: [u64; 9] = [
                            u64::MAX, u64::MAX, u64::MAX, 0x0000_0000_FFFF_FFFF, 0,
                            u64::MAX, u64::MAX, 0x0000_0000_FFFF_FFFF, 0x0000_0000_FFFF_0001,
                        ];
                        let mut buf = [0u8; 0x60];
                        for (i, q) in template.iter().enumerate() {
                            buf[i * 8..i * 8 + 8].copy_from_slice(&q.to_le_bytes());
                        }
                        buf[0..4].copy_from_slice(&id.to_le_bytes());
                        buf[0x48] = qty;
                        unsafe {
                            TlsSetValue(f.tls_index, f.tls_value as *mut c_void);
                            (f.drop)(mim, buf.as_ptr(), 0, 1);
                        }
                        log(&format!("API give_item {id:#x} x{qty}"));
                        (200, format!("{{\"ok\":true,\"id\":\"{id:#x}\",\"qty\":{qty}}}"))
                    }
                    _ => (503, "MapItemMan not ready (load into the game first)".into()),
                },
            }
        }
        "/expedition" => {
            // Read-only: expeditions seen by this game process (seq), where the player is and for how long.
            let e = *EXPEDITION.lock().unwrap();
            let area = player_hp_addr(game).and(player_pos(game)).map(|p| p.area as i32).unwrap_or(-1);
            let place = match e.place { Place::Unknown => "unknown", Place::Hold => "hold", Place::Run => "run" };
            let run_ms = e.run_since.map(|t| t.elapsed().as_millis() as u64).unwrap_or(0);
            (200, format!("{{\"ok\":true,\"seq\":{},\"place\":\"{place}\",\"run_ms\":{run_ms},\"area\":{area},\"give_goods\":{}}}",
                          e.seq, game.relic.is_some()))
        }
        "/goods" => {
            // Read-only: ?id=N -> total quantity and entries of goods N in the inventory list (PGD + 0x3A0).
            match (num("id"), rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 8)).filter(|&p| p > 0x10000)) {
                (None, _) => (400, "need ?id=GOODS".into()),
                (_, None) => (503, "no character loaded".into()),
                (Some(id), Some(pgd)) => match goods_count(pgd, id) {
                    Some((count, entries)) => (200, format!("{{\"ok\":true,\"id\":{id},\"count\":{count},\"entries\":{entries}}}")),
                    None => (200, format!("{{\"ok\":false,\"id\":{id},\"error\":\"inventory list unreadable\"}}")),
                },
            }
        }
        "/kit/pouch_cap" => {
            // Read-only probe (armory-item-repack): the kit reader's pouch capacity 0x1F2370(PGD + 0x1D8).
            match (game.pouch_cap, rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 8)).filter(|&p| p > 0x10000)) {
                (None, _) => (503, "pouch capacity function not found in this game version".into()),
                (_, None) => (503, "no character loaded".into()),
                (Some(f), Some(pgd)) => {
                    let inv = pgd + 0x1D8;
                    match rd_u64(inv + 0x2F8).filter(|&s| s > 0x10000) {
                        None => (200, "{\"ok\":false,\"error\":\"pouch state not ready\"}".into()),
                        Some(s) => {
                            let cap = unsafe { f(inv) };
                            let b = |o: usize| rd_bytes(s + o, 1).map(|v| v[0] as i32).unwrap_or(-1);
                            let e = *EXPEDITION.lock().unwrap();
                            (200, format!("{{\"ok\":true,\"pouch_cap\":{cap},\"s_d8\":{},\"s_d9\":{},\"s_e4\":{},\"place\":\"{:?}\"}}",
                                          b(0xD8), b(0xD9), b(0xE4), e.place))
                        }
                    }
                }
            }
        }
        "/give_goods" => {
            // ?id=N&qty=Q&op=OPID (allow_write=1): add Q of goods N to the inventory with the native kit reader's add
            // function (0x1F0160(PGD + 0x1D8, 0xB0000000 | id, Q, 0, 0, 0)), only during an expedition. Idempotent
            // per op: the same op returns the first answer and never adds twice. Refusals are HTTP 200 + ok:false
            // (terminal:true = retrying cannot help; terminal:false = not in an expedition yet, not remembered).
            let op = query(q, "op").unwrap_or_default();
            if !valid_op(&op) {
                (400, "need ?id=GOODS&qty=N&op=OPID (op: 1-64 of A-Z a-z 0-9 - _ . :)".into())
            } else if let Some(body) = goods_op_get(&op) {
                (200, body)
            } else if !allow_write {
                (403, "writes disabled: set allow_write=1 in nr_ap_client.ini".into())
            } else {
                match (&game.relic, num("id"), num("qty").or(if query(q, "qty").is_none() { Some(1) } else { None })) {
                    (None, _, _) => (200, "{\"ok\":false,\"terminal\":true,\"error\":\"add function not found in this game version\"}".into()),
                    (_, None, _) | (_, _, None) => (400, "need ?id=GOODS&qty=N&op=OPID".into()),
                    (Some(rf), Some(id), Some(qty)) => {
                        let pgd = rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 8)).filter(|&p| p > 0x10000);
                        let area = player_hp_addr(game).and(player_pos(game)).map(|p| p.area);
                        let e = *EXPEDITION.lock().unwrap();
                        let check = if id == 0 || id > 0x7F_FFFF {
                            Err((true, "goods id out of range".to_string()))
                        } else {
                            give_goods_check(goods_max_num(id), qty, e.place, area)
                        };
                        match (check, pgd) {
                            (Err((terminal, msg)), _) => {
                                let body = format!("{{\"ok\":false,\"terminal\":{terminal},\"error\":\"{msg}\",\"expedition\":{}}}", e.seq);
                                log(&format!("API give_goods op={op} id={id} qty={qty}: refused ({msg})"));
                                if terminal {
                                    goods_op_put(&mut GOODS_OPS.lock().unwrap(), &op, &body);
                                }
                                (200, body)
                            }
                            (Ok(()), None) => (200, "{\"ok\":false,\"terminal\":false,\"error\":\"no character loaded\"}".into()),
                            (Ok(()), Some(pgd)) => {
                                // Hold the journal across the add so a parallel retry of this op waits for it.
                                let mut ops = GOODS_OPS.lock().unwrap();
                                if let Some(body) = ops.iter().find(|(o, _)| *o == op).map(|(_, b)| b.clone()) {
                                    (200, body)
                                } else if game.pouch_set.is_none() || !pouch_indices(game, pgd).is_some_and(|slots| slots.contains(&-1)) {
                                    let body = r#"{"ok":false,"terminal":true,"error":"no usable empty pouch slot"}"#.to_owned();
                                    goods_op_put(&mut ops, &op, &body);
                                    (200, body)
                                } else {
                                    let before = goods_count(pgd, id).map(|c| c.0);
                                    let add = |n: u32| {
                                        let handle = (0xB000_0000u32 | (id & 0x7F_FFFF)).to_le_bytes();
                                        let mut buf = [0u8; 8];
                                        buf[..4].copy_from_slice(&handle);
                                        unsafe { (rf.add_inv)(pgd + 0x1D8, buf.as_ptr(), n, 0, 0, 0) as i32 }
                                    };
                                    let index = add(qty);
                                    let mut after = goods_count(pgd, id).map(|c| c.0);
                                    // Live: a kit stack of 2 arrived as 1 after a Nightfarer re-select. If one add
                                    // fell short but did add something, top up the rest once (verified by count).
                                    let mut top_up = 0;
                                    if let (Some(b), Some(a)) = (before, after) {
                                        if a > b && a - b < qty {
                                            top_up = qty - (a - b);
                                            let _ = add(top_up);
                                            after = goods_count(pgd, id).map(|c| c.0);
                                        }
                                    }
                                    let added = match (before, after) {
                                        (Some(b), Some(a)) => a as i64 - b as i64,
                                        _ => -1,
                                    };
                                    let pouch_slot = if added == i64::from(qty) {
                                        bind_granted_stack(game, pgd, id, qty, index)
                                    } else { None };
                                    let ok = pouch_slot.is_some();
                                    let n = |v: Option<u32>| v.map(|v| v as i64).unwrap_or(-1);
                                    let body = format!(
                                        "{{\"ok\":{ok},\"terminal\":true,\"id\":{id},\"qty\":{qty},\"index\":{index},\"before\":{},\"after\":{},\"added\":{added},\"top_up\":{top_up},\"verified\":{},\"expedition\":{},\"op\":\"{op}\"}}",
                                        n(before), n(after), added >= qty as i64, e.seq);
                                    log(&format!("API give_goods op={op} id={id} qty={qty} index={index} before={} after={} top_up={top_up} seq={}",
                                                 n(before), n(after), e.seq));
                                    let body = if let Some(slot) = pouch_slot {
                                        log(&format!("Armory bound goods {id} entry {index} to pouch slot {slot}"));
                                        format!("{},\"pouch_slot\":{slot}}}", body.trim_end_matches('}'))
                                    } else {
                                        r#"{"ok":false,"terminal":true,"error":"could not confirm granted stack in pouch"}"#.to_owned()
                                    };
                                    goods_op_put(&mut ops, &op, &body);
                                    (200, body)
                                }
                            }
                        }
                    }
                }
            }
        }
        "/give_relic" => {
            // ?id=RELIC&e=E1,E2,E3&c=C1,C2,C3 (effect / curse ids from AttachEffectParam; -1 or omitted = empty).
            // Creates a relic with those effects and puts it in the player's inventory. EXPERIMENTAL (needs a
            // loaded character and allow_write=1). Returns the new gaitem handle and the effects read back.
            let ids = |key: &str| -> [i32; 3] {
                let mut out = [-1i32; 3];
                if let Some(v) = query(q, key) {
                    for (i, p) in v.replace("%2C", ",").split(',').take(3).enumerate() {
                        out[i] = p.trim().parse().unwrap_or(-1);
                    }
                }
                out
            };
            match (allow_write, &game.relic, num("id")) {
                (false, _, _) => (403, "writes disabled: set allow_write=1 in nr_ap_client.ini".into()),
                (_, None, _) => (503, "relic functions not found in this game version".into()),
                (_, _, None) => (400, "need ?id=RELIC[&e=a,b,c][&c=x,y,z]".into()),
                (true, Some(rf), Some(id)) => {
                    let (e, c) = (ids("e"), ids("c"));
                    match (rd_u64(rf.cs_gaitem_global), rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 8))) {
                        (Some(gaitem), Some(pgd)) if gaitem > 0x10000 && pgd > 0x10000 => {
                            // Same buffer the table uses: out at +0x00, spec at +0x20 (unset fields = -1 / 0).
                            let mut buf = [0u8; 0x118];
                            let put = |b: &mut [u8; 0x118], off: usize, v: u32| b[off..off + 4].copy_from_slice(&v.to_le_bytes());
                            for off in [0x24, 0x28, 0x2C, 0x30, 0x34, 0x38, 0x48, 0x4C, 0x50, 0x54, 0x58] {
                                put(&mut buf, off, u32::MAX);
                            }
                            put(&mut buf, 0x20, id | 0x8000_0000);
                            for i in 0..3 {
                                put(&mut buf, 0x28 + 4 * i, e[i] as u32);
                                put(&mut buf, 0x50 + 4 * i, c[i] as u32);
                            }
                            let spec = buf[0x20..].as_ptr();
                            unsafe { (rf.create)(gaitem, buf.as_mut_ptr(), spec, 0) };
                            let added = unsafe { (rf.add_inv)(pgd + 0x1D8, buf.as_ptr(), 1, 0, 0, 0) };
                            let handle = u32::from_le_bytes(buf[0..4].try_into().unwrap());
                            // Read the effects back from the gaitem slot (table: [[CSGaitem]+8+8*idx] +0x18.. / +0x40..).
                            let slot = rd_u64(gaitem + 8 + 8 * (handle & 0xFFFF) as usize).unwrap_or(0);
                            let rd = |o: usize| if slot > 0x10000 { rd_u32(slot + o).map(|v| v as i32).unwrap_or(-2) } else { -2 };
                            log(&format!("API give_relic id={id} e={e:?} c={c:?} handle={handle:#x} add={added}"));
                            (200, format!(
                                "{{\"ok\":true,\"handle\":\"{handle:#x}\",\"add_result\":{added},\"read_back\":{{\"effects\":[{},{},{}],\"curses\":[{},{},{}]}}}}",
                                rd(0x18), rd(0x1C), rd(0x20), rd(0x40), rd(0x44), rd(0x48)
                            ))
                        }
                        _ => (503, "no character loaded".into()),
                    }
                }
            }
        }
        "/overlay" => {
            // ?text=...&kind=item|found|hint|goal|info  adds a line; ?status=...  sets the title status;
            // ?progress=...  sets the progress line; ?show=0|1  shows/hides. Values are URL-encoded.
            if let Some(t) = query(q, "text") {
                overlay::push(overlay::pct_decode(&t), query(q, "kind").unwrap_or_else(|| "info".into()));
            }
            if let Some(s) = query(q, "status") {
                overlay::STATE.lock().unwrap().status = overlay::pct_decode(&s);
            }
            if let Some(purchases) = query(q, "merchantchecks") {
                overlay::STATE.lock().unwrap().merchant_checks = overlay::pct_decode(&purchases);
            }
            if let Some(rows) = query(q, "resulthistory") {
                overlay::STATE.lock().unwrap().result_history = overlay::pct_decode(&rows);
            }
            if let Some(p) = query(q, "progress") {
                overlay::STATE.lock().unwrap().progress = overlay::pct_decode(&p);
            }
            if let Some(v) = query(q, "show") {
                overlay::VISIBLE.store(v == "1", Ordering::SeqCst);
            }
            // Live display settings (same names as the ini keys without "overlay_"):
            // alpha=0.0..1.0, x=, y=, width=, lines=, fade= (seconds, 0 = never), showprogress=0|1.
            if let Some(v) = query(q, "alpha").and_then(|v| v.parse::<f32>().ok()) {
                overlay::ALPHA_X100.store((v.clamp(0.0, 1.0) * 100.0) as u32, Ordering::Relaxed);
            }
            if let Some(v) = query(q, "x").and_then(|v| v.parse::<i32>().ok()) {
                overlay::POS_X.store(v, Ordering::Relaxed);
            }
            if let Some(v) = query(q, "y").and_then(|v| v.parse::<i32>().ok()) {
                overlay::POS_Y.store(v, Ordering::Relaxed);
            }
            for (key, slot) in [("width", &overlay::WIDTH), ("lines", &overlay::MAX_LINES), ("fade", &overlay::FADE_S)] {
                if let Some(v) = num(key) {
                    slot.store(v, Ordering::Relaxed);
                }
            }
            if ["x", "y", "width"].iter().any(|k| query(q, k).is_some()) {
                overlay::LAYOUT_GEN.fetch_add(1, Ordering::Relaxed); // move/size the window there once
            }
            if let Some(m) = query(q, "markers") {
                let mut mm = overlay::MINIMAP.lock().unwrap();
                mm.markers = overlay::parse_markers(&overlay::pct_decode(&m));
                overlay::MARKER_GEN.fetch_add(1, Ordering::Relaxed); // invalidates the cached map layout
                if let Some(b) = query(q, "bounds") {
                    let v: Vec<f32> = overlay::pct_decode(&b).split(',').filter_map(|x| x.parse().ok()).collect();
                    if v.len() == 4 {
                        mm.bounds = [v[0], v[1], v[2], v[3]];
                    }
                }
            }
            if let Some(v) = query(q, "minimap").filter(|v| v == "0" || v == "1") {
                overlay::MINIMAP_ON.store(v == "1", Ordering::Relaxed);
            }
            if let Some(v) = num("mapdetail") {
                overlay::MINIMAP_DETAIL.store(v.min(4), Ordering::Relaxed);
            }
            if let Some(v) = num("mapzoom") {
                overlay::MINIMAP_ZOOM.store(v.clamp(1, 8), Ordering::Relaxed);
            }
            if let Some(v) = query(q, "mapalpha").and_then(|v| v.parse::<f32>().ok()) {
                overlay::MAP_ALPHA_X100.store((v.clamp(0.0, 1.0) * 100.0) as u32, Ordering::Relaxed);
            }
            if let Some(v) = num("mapsize") {
                overlay::MINIMAP_SIZE.store(v, Ordering::Relaxed);
            }
            if let Some(v) = query(q, "showprogress").filter(|v| v == "0" || v == "1") {
                overlay::SHOW_PROGRESS.store(v == "1", Ordering::Relaxed);
            }
            let active = overlay::ACTIVE.load(Ordering::SeqCst);
            let lines = overlay::STATE.lock().unwrap().lines.len();
            (200, format!("{{\"ok\":true,\"active\":{active},\"lines\":{lines}}}"))
        }
        "/kill" => {
            if !allow_write {
                (403, "writes disabled: set allow_write=1 in nr_ap_client.ini".into())
            } else {
                match player_hp_addr(game) {
                    Some(a) if rd_u32(a + 4).unwrap_or(0) > 0 => {
                        let ok = wr_u32(a, 0);
                        log(&format!("API kill (DeathLink) ok={ok}"));
                        (200, format!("{{\"ok\":{ok}}}"))
                    }
                    _ => (503, "no character loaded".into()),
                }
            }
        }
        "/give_murk" => {
            if !allow_write {
                (403, "writes disabled: set allow_write=1 in nr_ap_client.ini".into())
            } else {
                match num("n") {
                    Some(n) if n > 0 && n <= 1_000_000 => {
                        // PlayerGameData = [[GameDataMan] + 8]; only exists while a character is loaded.
                        match rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 8)) {
                            Some(pgd) if pgd > 0x10000 => {
                                unsafe { (game.add_murk)(pgd, n as i32) };
                                log(&format!("API give_murk {n}"));
                                (200, format!("{{\"ok\":true,\"murk\":{n}}}"))
                            }
                            _ => (503, "no character loaded".into()),
                        }
                    }
                    _ => (400, "need ?n=1..1000000".into()),
                }
            }
        }
        "/text" => {
            // In-memory FMG text. ?gc=G&sc=S&id=N reads; &set=URLENCODED points it at new text; &reset=1 restores.
            // G/S = the table's group/string counts (GoodsName 98/2773). Applies to every loaded copy, or only to
            // copy #N with &tidx=N (memory order, as listed in "texts"): PermanentBuffName and PermanentBuffInfo
            // share one signature (110/270), so a passive's name and description are copy 0 / copy 1 (or 1 / 0).
            let id = query(q, "id").and_then(|v| v.parse::<i32>().ok());
            let tidx = num("tidx").map(|v| v as usize);
            match (num("gc"), num("sc"), id) {
                (Some(gc), Some(sc), Some(id)) => {
                    let bases = fmg_find(gc, sc);
                    let set = query(q, "set").map(|v| url_decode(&v));
                    let reset = num("reset") == Some(1);
                    if bases.is_empty() {
                        (404, format!("no FMG with {gc} groups / {sc} strings in memory"))
                    } else if (set.is_some() || reset) && !allow_write {
                        (403, "writes disabled".into())
                    } else if query(q, "original").is_some_and(|v|
                        bases.len() != 1 || fmg_original_text(bases[0], id).as_deref() != Some(url_decode(&v).as_str())) {
                        (409, "expected a unique FMG with the specified original text".into())
                    } else {
                        let mut ok = true;
                        let targets: Vec<usize> = match tidx {
                            Some(i) => bases.get(i).copied().into_iter().collect(),
                            None => bases.clone(),
                        };
                        ok &= !targets.is_empty();
                        if set.is_some() || reset {
                            for &b in &targets {
                                ok &= fmg_set(b, id, if reset { None } else { set.as_deref() });
                            }
                            log(&format!("API text {gc}/{sc}[{id}] -> {:?} (ok={ok}, {} table(s))",
                                         if reset { None } else { set.as_deref() }, bases.len()));
                        }
                        let show = |t: Option<String>| t.map(|t| json_str(&t)).unwrap_or_else(|| "null".into());
                        let all: Vec<String> = bases.iter().map(|&b| show(fmg_get(b, id).flatten())).collect();
                        match fmg_get(*targets.first().unwrap_or(&bases[0]), id) {
                            Some(t) => (200, format!("{{\"ok\":{ok},\"original_guard\":true,\"tables\":{},\"text\":{},\"texts\":[{}]}}",
                                                     bases.len(), show(t), all.join(","))),
                            None => (404, format!("id {id} has no slot in that FMG")),
                        }
                    }
                }
                _ => (400, "need ?gc=&sc=&id=[&set=TEXT|&reset=1]".into()),
            }
        }
        "/orbscan" => {
            // Dormant-power choice lists in memory (open an orb menu first). ?set=ADDRHEX,INDEX,ID rewrites option
            // INDEX (0-2) of the list at ADDR (as returned) to ID (needs allow_write). EXPERIMENTAL.
            if let Some(spec) = query(q, "set") {
                let parts: Vec<&str> = spec.split(',').collect();
                let parsed = (parts.len() == 3).then(|| (
                    usize::from_str_radix(parts[0].trim_start_matches("0x"), 16).ok(),
                    parts[1].parse::<usize>().ok(),
                    parts[2].parse::<u32>().ok(),
                ));
                match (allow_write, parsed) {
                    (false, _) => (403, "writes disabled".into()),
                    (true, Some((Some(a), Some(i), Some(id)))) if i < 3 && orb_id_kind(id).is_some()
                        && rd_u32(a).and_then(orb_id_kind).is_some() => {
                        let ok = wr_u32(a + i * 0x118, id);
                        log(&format!("API orbscan set {a:#x}[{i}] = {id} (ok={ok})"));
                        (200, format!("{{\"ok\":{ok}}}"))
                    }
                    _ => (400, "need set=ADDRHEX,0..2,ID (ADDR from /orbscan, ID a valid choice id)".into()),
                }
            } else {
                let hits = orb_scan(16);
                let mut out = String::from("{\"ok\":true,\"lists\":[");
                for (n, (a, ids)) in hits.iter().enumerate() {
                    if n > 0 {
                        out.push(',');
                    }
                    let n_opt = if ids[2] != 0 { 3 } else { 2 };
                    let id_list: Vec<String> = ids[..n_opt].iter().map(|v| v.to_string()).collect();
                    let kinds: Vec<String> = ids[..n_opt].iter().map(|&v| format!("\"{}\"", orb_id_kind(v).unwrap_or("?"))).collect();
                    out.push_str(&format!("{{\"addr\":\"{a:#x}\",\"ids\":[{}],\"kinds\":[{}]}}",
                                          id_list.join(","), kinds.join(",")));
                }
                out.push_str("]}");
                (200, out)
            }
        }
        "/hero" => {
            // Current Nightfarer (1 Wylder .. 10 Undertaker, HeroParam row order) at PlayerGameData + 0xC7 (u8).
            // Live-verified 2026-11-21 (Raider 5 -> Duchess 4 -> Raider 5 via Character Selection).
            // ?set=N writes it (EXPERIMENTAL: whether the game re-applies model/stats from it is untested).
            // The hero guard's allow list must be accepted BEFORE a character exists: the client sends it at the
            // title screen so the guard can act the moment the save's values appear (live 2026-11-23: it used to be
            // ignored until the save had loaded, so the guard never ran and the Hold kept the template's Wylder).
            let mut guard_set = false;
            if let (Some(list), Some(fb)) = (query(q, "allow"), num("fallback")) {
                // the hero guard (see hero_guard_thread); allow=1,4,7&fallback=4 (allow= empty disables it)
                let mask = list.split(',').filter_map(|x| x.parse::<usize>().ok()).filter(|n| (1..=10).contains(n))
                    .fold(0usize, |m, n| m | (1 << n));
                if allow_write {
                    HERO_ALLOW.store(mask, Ordering::Relaxed);
                    HERO_FALLBACK.store(fb as usize, Ordering::Relaxed);
                    guard_set = true;
                    log(&format!("hero guard armed: allow mask {mask:#x}, fallback {fb}"));
                }
            }
            match rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 8)) {
                Some(pgd) if pgd > 0x10000 => {
                    let mut msg = String::new();
                    if let Some(n) = num("set") {
                        if !allow_write {
                            msg = ",\"error\":\"writes disabled\"".into();
                        } else if (1..=10).contains(&n) {
                            let ok = wr_u8(pgd + 0xC7, n as u8);
                            log(&format!("API hero set {n} (ok={ok})"));
                        } else {
                            msg = ",\"error\":\"need set=1..10\"".into();
                        }
                    }
                    let cur = rd_bytes(pgd + 0xC7, 1).map(|b| b[0] as i64).unwrap_or(-1);
                    (200, format!("{{\"ok\":{},\"hero\":{cur}{msg}}}", msg.is_empty()))
                }
                _ if guard_set => (200, "{\"ok\":true,\"hero\":-1,\"guard\":true}".into()),
                _ => (503, "no character loaded".into()),
            }
        }
        "/deepnight" => {
            // ?bypass=1|0 patches/restores the offline refusal; ?depth=1..5 sets the offline depth (stock 1).
            // Both need allow_write. Apply in the Hold before opening the expedition table.
            match game.deepnight.as_ref() {
                None => (503, "{\"ok\":false,\"error\":\"Deep of Night bypass disabled (pattern not found)\"}".into()),
                Some(d) => {
                    let mut msg = String::new();
                    let mut card_warn = String::new(); // the info card is optional: its failure never fails the bypass
                    let jump_on: [u8; 2] = [0x90, 0xE9];
                    let jump_off: [u8; 2] = [0x0F, 0x85];
                    if let Some(v) = num("bypass") {
                        if !allow_write {
                            msg = ",\"error\":\"writes disabled\"".into();
                        } else {
                            let on = v == 1;
                            let (from, to) = if on { (jump_off, jump_on) } else { (jump_on, jump_off) };
                            let mut ok = d.jumps.iter().all(|&a| patch_code(a, &from, &to));
                            ok &= patch_code(d.row_flag, if on { &[0x75] } else { &[0xEB] }, if on { &[0xEB] } else { &[0x75] });
                            if let Some(s) = d.card {
                                if !patch_code(s, if on { &[0x75] } else { &[0xEB] }, if on { &[0xEB] } else { &[0x75] }) {
                                    log("API deepnight bypass: unexpected bytes at the info card site; card left alone");
                                    card_warn = ",\"card_warning\":\"unexpected bytes at the info card site\"".into();
                                }
                            }
                            log(&format!("API deepnight bypass={} ok={ok}", on as u8));
                            if !ok {
                                msg = ",\"error\":\"unexpected bytes at a patch site; nothing further written\"".into();
                            }
                        }
                    }
                    if let Some(v) = num("card") {
                        // Info card alone (A/B test); bypass=1|0 also sets it.
                        if !allow_write {
                            msg = ",\"error\":\"writes disabled\"".into();
                        } else if let Some(s) = d.card {
                            let on = v == 1;
                            let ok = patch_code(s, if on { &[0x75] } else { &[0xEB] }, if on { &[0xEB] } else { &[0x75] });
                            log(&format!("API deepnight card={} ok={ok}", on as u8));
                            if !ok {
                                msg = ",\"error\":\"unexpected bytes at the info card site\"".into();
                            }
                        } else {
                            msg = ",\"error\":\"info card patch disabled (pattern not found)\"".into();
                        }
                    }
                    if let Some(n) = num("depth") {
                        if !allow_write {
                            msg = ",\"error\":\"writes disabled\"".into();
                        } else if (1..=5).contains(&n) {
                            let cur = unsafe { *(d.depth_imm as *const u8) };
                            let ok = patch_code(d.depth_imm, &[cur], &[n as u8]);
                            log(&format!("API deepnight depth={n} ok={ok}"));
                        } else {
                            msg = ",\"error\":\"depth takes 1..5\"".into();
                        }
                    }
                    let bypass: Vec<bool> = d.jumps.iter()
                        .map(|&a| unsafe { std::slice::from_raw_parts(a as *const u8, 2) } == jump_on).collect();
                    let greyed_off = unsafe { *(d.row_flag as *const u8) } == 0xEB;
                    let depth = unsafe { *(d.depth_imm as *const u8) };
                    // "shown" = patched, "stock" = original, "disabled" = pattern missing, "other" = unknown byte.
                    let card = match d.card {
                        None => "disabled",
                        Some(s) => match unsafe { *(s as *const u8) } {
                            0xEB => "shown",
                            0x75 => "stock",
                            _ => "other",
                        },
                    };
                    (200, format!(
                        "{{\"ok\":{},\"bypass\":{},\"sites\":{:?},\"row_unlocked\":{greyed_off},\"depth\":{depth},\"depth_stock\":{},\
                         \"card\":\"{card}\"{card_warn}{msg}}}",
                        !msg.contains("error"), bypass.iter().all(|&b| b), bypass, d.depth_stock))
                }
            }
        }
        "/levelcap" => {
            // ?set=N (1..99, 0 = stock) needs allow_write. Reports the written max, stock max and live level.
            let mut msg = String::new();
            if let Some(n) = num("set") {
                if !allow_write {
                    msg = ",\"error\":\"writes disabled\"".into();
                } else if n <= 99 {
                    LEVEL_CAP.store(n as i32, Ordering::SeqCst);
                    log(&format!("API levelcap set {n}"));
                } else {
                    msg = ",\"error\":\"set takes 0..99\"".into();
                }
            }
            match apply_level_cap(game) {
                Some((max, orig, level)) => (200, format!(
                    "{{\"ok\":{},\"cap\":{},\"max_level\":{max},\"stock\":{orig},\"level\":{level}{msg}}}",
                    msg.is_empty(), LEVEL_CAP.load(Ordering::SeqCst))),
                None => (503, "{\"ok\":false,\"error\":\"PlayerCommonParam row 0 not available\"}".into()),
            }
        }
        "/level" => {
            // Read-only: in-run level (PlayerGameData+0x68, signed; 1..15 during an expedition, traced 2026-11-24
            // in HANDOFF "Player level") and held runes (+0x6C, falls when levels or shop items are bought).
            match rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 8)) {
                Some(pgd) if pgd > 0x10000 => {
                    let level = rd_u32(pgd + 0x68).map(|v| v as i32 as i64).unwrap_or(-1);
                    let runes = rd_u32(pgd + 0x6C).map(|v| v as i64).unwrap_or(-1);
                    (200, format!("{{\"ok\":true,\"level\":{level},\"runes\":{runes}}}"))
                }
                _ => (503, "no character loaded".into()),
            }
        }
        "/stats" => {
            // Read-only expedition statistics (live-verified 2026-11-27, seeds/level-cap-lab/options-lab/TEST.md).
            // S = [GDM+0x40] is the per-expedition session: +0x40 Enemies felled, +0x44 Great enemies felled (both
            // match the results screen), +0x3c nonzero = won, +0x3d == 2 = Deep of Night run, +0x54 = the run's depth.
            // GDM+0x16c total expeditions, +0x170 wins, +0x1b0 / +0x250 lifetime Enemies felled (normal / Depths).
            // 0.0.116 (staging/don-results/NOTES.md, seen live Nov 27 in the options lab): target Nightlord and map.
            match rd_u64(game.game_data_man_global) {
                Some(g) if g > 0x10000 => {
                    let n = |a: usize| rd_u32(a).map(|v| v as i64).unwrap_or(-1);
                    let b = |a: usize| rd_bytes(a, 1).map(|v| v[0] as i64).unwrap_or(-1);
                    let (mut kills, mut great, mut won, mut mode) = (-1i64, -1i64, -1i64, -1i64);
                    let (mut s_target, mut s_depth, mut s_rating) = (-1i64, -1i64, -1i64);
                    if let Some(s) = rd_u64(g + 0x40).filter(|&s| s > 0x10000) {
                        kills = n(s + 0x40);
                        great = n(s + 0x44);
                        won = b(s + 0x3c);
                        mode = b(s + 0x3d);
                        // 0x211350 -> 0xbe5890: S+0x3e = GDM+0xDF at session start,
                        // S+0x54 = depth byte | rating << 8 (Deep of Night only).
                        s_target = b(s + 0x3e);
                        if let Some(v) = rd_u32(s + 0x54) {
                            s_depth = (v & 0xff) as i64;
                            s_rating = (v >> 8) as i64;
                        }
                    }
                    // Target Nightlord rolled at departure (session setup 0xb5c010 -> 0x202340 / 0x202180):
                    // GDM+0xDF = boss index 0..9 (0xFF = none), GDM+0xE0 = Everdark variant (row + 10).
                    // GDM+0xDA is the mode byte later copied to S+0x3d (2 = Deep of Night).
                    let tb = b(g + 0xdf);
                    let ev = b(g + 0xe0);
                    let (target, target_row, target_name) = match tb {
                        0..=9 => {
                            let row = tb + if ev > 0 { 10 } else { 0 };
                            (tb, row, format!("\"{}{}\"", NIGHTLORD_NAMES[tb as usize], if ev > 0 { " (Everdark)" } else { "" }))
                        }
                        _ => (-1, -1, "null".to_string()),
                    };
                    // Shifting Earth of the current run from its terrain flag (only meaningful in an expedition).
                    let earth: Vec<&str> = EARTH_FLAGS.iter()
                        .filter(|(f, _)| game.get(*f) == Some(true)).map(|(_, name)| *name).collect();
                    let map = match earth.as_slice() {
                        [] => "null".to_string(),
                        [one] => format!("\"{one}\""),
                        many => format!("\"{}\"", many.join("+")),
                    };
                    (200, format!(
                        "{{\"ok\":true,\"kills\":{kills},\"great_kills\":{great},\"session_won\":{won},\
                         \"session_mode\":{mode},\"expeditions\":{},\"wins\":{},\"life_kills\":{},\
                         \"life_kills_depths\":{},\"target\":{target},\"target_row\":{target_row},\
                         \"target_name\":{target_name},\"gdm_mode\":{},\"session_target\":{s_target},\
                         \"session_depth\":{s_depth},\"session_rating\":{s_rating},\"map\":{map}}}",
                        n(g + 0x16c), n(g + 0x170), n(g + 0x1b0), n(g + 0x250), b(g + 0xda)))
                }
                _ => (503, "{\"ok\":false,\"error\":\"GameDataMan not available\"}".into()),
            }
        }
        "/everdark" => {
            // Reports the Everdark schedule list. ?set=0,1,2 (indices 0..9 = NightBossMenuParam rows 10..19) replaces
            // it through the game's own setter, only while the list is empty, so a server-supplied
            // schedule is never overwritten by accident. Unlock flags still decide what the menu shows.
            match game.everdark.as_ref() {
                None => (503, "{\"ok\":false,\"error\":\"offline Everdark list disabled (pattern not found)\"}".into()),
                Some(ev) => match rd_u64(ev.manager_global) {
                    Some(m) if m > 0x10000 => {
                        let read = || -> Option<(usize, Vec<u8>, u32, u32)> {
                            let alloc = rd_u64(m + 0x30)?;
                            let (b, e) = (rd_u64(m + 0x38)?, rd_u64(m + 0x40)?);
                            let n = e.checked_sub(b).filter(|&n| n <= 64)?;
                            let list = if n == 0 { Vec::new() } else { rd_bytes(b, n)? };
                            Some((alloc, list, rd_u32(m + 0x50)?, rd_u32(m + 0x54)?))
                        };
                        let mut msg = String::new();
                        if let Some(spec) = query(q, "set") {
                            let idx: Option<Vec<u8>> = spec
                                .split(',')
                                .filter(|s| !s.is_empty())
                                .map(|s| s.parse::<u8>().ok().filter(|&v| v <= 9))
                                .collect();
                            match (allow_write, idx, read()) {
                                (false, _, _) => msg = ",\"error\":\"writes disabled\"".into(),
                                (_, None, _) => msg = ",\"error\":\"set takes comma-separated indices 0..9\"".into(),
                                (_, _, None) => msg = ",\"error\":\"list unreadable\"".into(),
                                (true, Some(_), Some((_, cur, _, _))) if !cur.is_empty() => {
                                    msg = ",\"skipped\":\"list already populated\"".into()
                                }
                                (true, Some(v), Some((alloc, _, x20, x24))) => {
                                    let src = EverdarkList {
                                        allocator: alloc,
                                        begin: v.as_ptr(),
                                        end: unsafe { v.as_ptr().add(v.len()) },
                                        capacity: unsafe { v.as_ptr().add(v.len()) },
                                        extra_20: x20,
                                        extra_24: x24,
                                    };
                                    unsafe { (ev.set)(m, &src) };
                                    log(&format!("API everdark set {v:?}"));
                                }
                            }
                        }
                        match read() {
                            Some((_, list, x20, x24)) => {
                                let s: Vec<String> = list.iter().map(|b| b.to_string()).collect();
                                (200, format!("{{\"ok\":{},\"list\":[{}],\"x50\":{x20},\"x54\":{x24}{msg}}}",
                                    !msg.contains("error"), s.join(",")))
                            }
                            None => (503, "{\"ok\":false,\"error\":\"list unreadable\"}".into()),
                        }
                    }
                    _ => (503, "{\"ok\":false,\"error\":\"schedule manager not created yet\"}".into()),
                },
            }
        }
        "/sigils" => {
            // ?add=N gives Sovereign Sigils (Collector Signboard currency); always reports the current count.
            match rd_u64(game.game_data_man_global).and_then(|g| rd_u64(g + 8)) {
                Some(pgd) if pgd > 0x10000 => {
                    let mut msg = String::new();
                    if let Some(n) = num("add") {
                        match (allow_write, game.add_sigils) {
                            (false, _) => msg = ",\"error\":\"writes disabled\"".into(),
                            (true, None) => msg = ",\"error\":\"sigil giving disabled (pattern not found)\"".into(),
                            (true, Some(f)) if n > 0 && n <= 999 => {
                                unsafe { f(pgd, n as i32) };
                                log(&format!("API give_sigils {n}"));
                            }
                            _ => msg = ",\"error\":\"need add=1..999\"".into(),
                        }
                    }
                    let cur = rd_u32(pgd + 0x5C).map(|v| v as i64).unwrap_or(-1);
                    (200, format!("{{\"ok\":{},\"sigils\":{cur}{msg}}}", msg.is_empty()))
                }
                _ => (503, "no character loaded".into()),
            }
        }
        "/params" => {
            let mut out = String::from("name\trows\trow_size\ttable\n");
            for t in param_tables() {
                out.push_str(&format!("{}\t{}\t{}\t{:#x}\n", t.name, t.rows, t.row_size, t.table));
            }
            (200, out)
        }
        "/paramfind" => match (query(q, "name"), num("id")) {
            // Every row position holding this id (ItemTableParam: one table = several rows): {"rows":[[pos,"0xaddr"],..]}
            (Some(name), Some(id)) => match param_tables().into_iter().find(|t| t.name == name) {
                Some(t) => {
                    let hits: Vec<String> = (0..t.rows)
                        .filter_map(|i| param_row_at(&t, i).filter(|(rid, _)| *rid == id).map(|(_, a)| format!("[{i},\"{a:#x}\"]")))
                        .collect();
                    (200, format!("{{\"rows\":[{}]}}", hits.join(",")))
                }
                None => (404, format!("param {name} not found; see /params")),
            },
            _ => (400, "need ?name=&id=".into()),
        },
        "/paramrow" => match (query(q, "name"), num("id")) {
            (Some(name), Some(id)) => match param_tables().into_iter().find(|t| t.name == name) {
                Some(t) => match (match num("pos") {
                    Some(pos) => param_row_at(&t, pos as usize).filter(|(rid, _)| *rid == id).map(|(_, a)| a),
                    None => param_row(&t, id),
                }).and_then(|a| rd_bytes(a, t.row_size.max(4)).map(|b| (a, b))) {
                    Some((addr, bytes)) => {
                        let mut out = format!("{name} id={id} addr={addr:#x} size={}\noffset\tu32\ti32\thex\n", bytes.len());
                        for (k, c) in bytes.chunks(4).enumerate() {
                            let mut w = [0u8; 4];
                            w[..c.len()].copy_from_slice(c);
                            let v = u32::from_le_bytes(w);
                            out.push_str(&format!("{:#06x}\t{}\t{}\t{:02x?}\n", k * 4, v, v as i32, c));
                        }
                        (200, out)
                    }
                    None => (404, format!("row {id} not found in {name}")),
                },
                None => (404, format!("param {name} not found; see /params")),
            },
            _ => (400, "need ?name=&id=".into()),
        },
        _ => (404, "not found; see /help".into()),
    };
    let reason = match code { 200 => "OK", 400 => "Bad Request", 403 => "Forbidden", 404 => "Not Found", _ => "Error" };
    let resp = format!(
        "HTTP/1.1 {code} {reason}\r\nContent-Type: text/plain; charset=utf-8\r\nAccess-Control-Allow-Origin: *\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    s.write_all(resp.as_bytes())
}

const HELP: &str = "nr_ap_client milestone 0
GET /status                      resolved addresses, watch list, change count
GET /herotrial                   explicit Hero Builder test launch nonce, empty for a regular launch
GET /flag?id=N                   read one event flag
GET /set?id=N&v=0|1              set a flag (needs allow_write=1 in nr_ap_client.ini)
GET /changes?since=SEQ           watched-flag changes since SEQ (TSV; world_x/world_z = player position then)
GET /watch?add=a-b,c-d           add ranges to the watch list
GET /snap?from=A&to=B            snapshot a flag range (for discovery); or ?ranges=a-b,c-d (150M total)
GET /diff                        flags in the snapshot range that changed since /snap
GET /flags?ids=a,b,c             batch read: \"a=1,b=0,c=\" (empty = not ready)
GET /paramset?name=X&id=N&off=O&u32=V   write a u32 field (byte offset O, decimal); needs allow_write=1
GET /paramsetmany?name=X&w=ROW.OFF.w|b.V;...  many u32 (w) / u8 (b) writes in one request; needs allow_write=1
GET /paramset?name=X&id=N&off=O&u8=V    write one byte instead (u8 fields like CharaInitParam itemNum_01)
GET /give_murk?n=N               add N Murk (needs allow_write=1 and a loaded character)
GET /sigils[?add=N]              Sovereign Sigil count; add=N gives N (needs allow_write=1)
GET /deepnight[?bypass=1|0&depth=1..5]   Deep of Night offline: patch the menu's offline refusal; offline depth
GET /deepnight?card=1|0          only the Deep of Night info card: show it offline (bypass=1|0 also sets it)
GET /levelcap[?set=N]            game max level (PlayerCommonParam+0x6E); set=N caps it (0 = stock), never below level
GET /level                       in-run level (PlayerGameData+0x68) and runes (+0x6C), read-only
GET /stats                       Enemies felled (this run + lifetime), win / Depths-run markers, read-only
                                 + target Nightlord (GDM+0xDF/E0), session depth/rating, map (terrain flags)
GET /everdark[?set=0,1,..]   Everdark schedule list (index b = NightBossMenuParam row 10+b); set fills it offline
GET /hero[?set=N]                current Nightfarer 1..10 (PlayerGameData+0xC7); set=N is experimental
GET /hero?allow=1,4&fallback=4   hero guard: a locked Nightfarer is switched as soon as the save loads
GET /text?gc=G&sc=S&id=N[&set=T]   read/replace an in-memory message (GoodsName 98/2773); &reset=1 restores
GET /orbscan[?set=ADDR,i,ID]     dormant-power choice lists in memory (open an orb menu); set rewrites option i
GET /give_goods?id=N&qty=Q&op=OPID   add Q of goods N during an expedition (needs allow_write=1); same op = same answer
GET /goods?id=N                  quantity of goods N in the inventory (read-only)
GET /expedition                  expeditions seen by this game process (seq), hold/run and time in the run
GET /kit/pouch_cap               the kit reader's pouch capacity (read-only probe)
GET /give_relic?id=R&e=a,b,c&c=x,y,z   EXPERIMENTAL: create a relic with effects/curses, add it to inventory
GET /murk[?spend=N]              EXPERIMENTAL: current Murk (PlayerGameData+0xD0); spend N if affordable
GET /give_item?id=FULLID[&qty=N] EXPERIMENTAL (build-gated): drop an item at the player (goods = 0x40000000|id)
GET /abilities[?skill_lock=off|zero|max&ult_lock=..]   skill/ult cooldowns; hold them (locks) while set
GET /overlay?text=..&kind=..|status=..|progress=..|show=0|1   in-game overlay feed
GET /flipper                     dump plausible floats in CSFlipper (to find the game-speed field)
GET /waves[?v=0|1]               read / set the experimental wave flag; F9 toggles this in-game
GET /speed[?v=F]                 read / set the experimental CSFlipper speed field
GET /player                      local player HP / max HP, local position, map tile, world x/z (503 when no character)
GET /kill                        set local player HP to 0 (DeathLink; needs allow_write=1)
GET /params                      list game param tables in memory (name, rows, row size)
GET /paramrow?name=X&id=N        dump one param row as 4-byte words (&pos=P: the P-th row instead)
GET /paramfind?name=X&id=N       every row position holding id N (tables with duplicate ids); /paramsetmany takes pP
";
