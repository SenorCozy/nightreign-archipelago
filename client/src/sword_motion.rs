//! Reconcile the borrowed Cursed Sword stance with the current right-hand weapon rows.
use super::{GAME, ParamTable, log, param_row, param_tables, rd_bytes, rd_u32, rd_u64, wr_u8};
use std::{collections::BTreeMap, thread, time::Duration};

const OFFSETS: [usize; 5] = [231, 240, 241, 656, 657];
const KATANA: [u8; 5] = [29, 0, 10, 21, 1];
const DRAWN: u32 = 707060;

fn desired(hero: u8, weapons: &[u32; 10], drawn: bool, hands: [u32; 3]) -> Vec<u32> {
    if !(1..=10).contains(&hero) || hero == 8 || weapons[hero as usize - 1] != 60_700_000 || !drawn {
        return Vec::new();
    }
    let mut rows: Vec<_> = hands.into_iter().filter(|id| *id > 110_000 && *id < 60_000_000).collect();
    rows.sort_unstable();
    rows.dedup();
    rows
}

fn right_hands(weapons: &[u32; 10]) -> Option<Vec<u32>> {
    let game = GAME.get()?;
    let data = rd_u64(rd_u64(game.game_data_man_global)? + 8)?;
    let hero = *rd_bytes(data + 0xc7, 1)?.first()?;
    if hero == 8 || !(1..=10).contains(&hero) || weapons[hero as usize - 1] != 60_700_000 {
        return Some(Vec::new());
    }
    let player = rd_u64(rd_u64(game.world_chr_man_global)? + 0x174e8)?;
    let mut node = rd_u64(rd_u64(player + 0x190)? + 8)?;
    for _ in 0..512 {
        if node == 0 { break; }
        if rd_u32(node + 8)? == DRAWN {
            return Some(desired(hero, weapons, true, [rd_u32(data + 0x310)?,
                rd_u32(data + 0x318)?, rd_u32(data + 0x320)?]));
        }
        node = rd_u64(node + 0x38)?;
    }
    Some(Vec::new())
}

fn motion(row: usize) -> Option<[u8; 5]> {
    let mut values = [0; 5];
    for (i, offset) in OFFSETS.iter().enumerate() {
        values[i] = *rd_bytes(row + offset, 1)?.first()?;
    }
    Some(values)
}

fn write_motion(row: usize, target: [u8; 5]) -> bool {
    OFFSETS.iter().zip(target).all(|(offset, value)| wr_u8(row + offset, value))
        && motion(row) == Some(target)
}

fn reconcile(table: &ParamTable, wanted: &[u32], saved: &mut BTreeMap<u32, [u8; 5]>) -> bool {
    if table.row_size <= 657 || param_row(table, 9_750_000).and_then(motion) != Some(KATANA) {
        return false;
    }
    let mut wanted_rows = Vec::new();
    for &id in wanted {
        // Reinforcement levels occupy the last two digits. Preserve affinity.
        let base = id - id % 100;
        if param_row(table, id).is_some() { wanted_rows.push(id); }
        else if param_row(table, base).is_some() { wanted_rows.push(base); }
    }
    saved.retain(|id, old| {
        if wanted_rows.contains(id) { return true; }
        let restored = param_row(table, *id).is_some_and(|r| write_motion(r, *old));
        if restored { log(&format!("Cursed Sword restored weapon {id}")); }
        !restored
    });
    for id in &wanted_rows {
        let Some(row) = param_row(table, *id) else { return false };
        let Some(before) = motion(row) else { return false };
        saved.entry(*id).or_insert(before);
        if before != KATANA && !write_motion(row, KATANA) { return false; }
        log(&format!("Cursed Sword drawn weapon {id}"));
    }
    saved.keys().all(|id| wanted_rows.contains(id))
}

pub(super) fn watch(weapons: [u32; 10]) {
    let mut saved = BTreeMap::new();
    let mut previous = Vec::new();
    let mut retry = false;
    log("Cursed Sword weapon watcher ready");
    loop {
        let wanted = right_hands(&weapons).unwrap_or_default();
        if retry || wanted != previous {
            retry = !param_tables().into_iter().find(|t| t.name == "EquipParamWeapon")
                .is_some_and(|t| reconcile(&t, &wanted, &mut saved));
            previous = wanted;
        }
        thread::sleep(Duration::from_millis(if retry { 200 } else { 32 }));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn transitions_follow_skill_stance_and_equipment() {
        let mut weapons = [0; 10];
        weapons[0] = 60_700_000;
        weapons[7] = 60_700_000;
        let sword = [3_750_000, 110_000, u32::MAX];
        let shield = [30_750_000, 30_750_000, 0];
        assert_eq!(desired(1, &weapons, true, sword), [3_750_000]);
        assert_eq!(desired(1, &weapons, true, shield), [30_750_000]);
        for hero in [0, 2, 8, 11] { assert!(desired(hero, &weapons, true, sword).is_empty()); }
        assert!(desired(1, &weapons, false, sword).is_empty());
    }
}
