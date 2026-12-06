"""Arm the next seeded pickup flag on each enabled native reward source."""
import logging

from . import scarabap
from .chest_pickup_data import CHEST_ROWS


TRACKS = {
    "scarab": ("Scarab: Talisman Pickup", (69970, 69971, 69972)),
    "buried": ("Buried Treasure Pickup", (69973, 69974, 69975)),
    "ordinary": ("Expedition Chest Pickup", (69976, 69977, 69978)),
}


def location_name(group, index):
    label, _ = TRACKS[group]
    if group == "scarab" and index == 0:
        return label  # Preserve the first scarab location in existing seeds.
    return f"{label}: {index + 1}"


def configured_counts(options):
    counts = {"scarab": options.scarab_pickups.value, "ordinary": options.expedition_chest_pickups.value,
              "buried": options.buried_treasure_pickups.value}
    return {group: count for group, count in counts.items() if count}


SOURCES = {group: ("ItemLotParam_map", rows) for group, rows in CHEST_ROWS.items()}
SOURCES["scarab"] = ("ItemLotParam_enemy", {row: [(0, item, 7, 1000)] for row, item in scarabap.ROWS.items()})


def plan(rows, words, owned_flags, desired):
    edits = []
    for row, columns in rows.items():
        values = words[row]
        for column, item, category, weight in columns:
            flag_offset = 0x60 + 4 * column
            weight_pair = values[0x40 + 4 * (column // 2)]
            observed_weight = (weight_pair >> (16 * (column % 2))) & 0xffff
            if (values[4 * column], values[0x20 + 4 * column], observed_weight) != (item, category, weight):
                raise ValueError(f"unexpected reward in row {row}, column {column + 1}")
            current = values[flag_offset]
            if current and current not in owned_flags:
                raise ValueError(f"existing pickup flag {current} in row {row}, column {column + 1}")
            if current != desired:
                edits.append((row, flag_offset, "u32", desired))
    return edits


def enabled(slot_data):
    counts = (slot_data or {}).get("pickup_counts", {})
    if (slot_data or {}).get("pickup_lab"):
        counts = {group: len(flags) for group, (_, flags) in TRACKS.items()}
    return {group: flags[:count] for group, (_, flags) in TRACKS.items()
            if isinstance(count := counts.get(group), int) and 1 <= count <= len(flags)}


async def sync(ctx):
    tracks = enabled(ctx.slot_data)
    if not tracks:
        return
    session = await ctx.shop_session_check()
    if session is None:
        return
    cache = ctx.__dict__.setdefault("pickup_sync_cache", {})
    locations = {flag: loc for loc, flag in ctx.location_flags.items()}
    paid = set(ctx.checked_locations) | ctx.pending_locs()
    for group, flags in tracks.items():
        if not all(flag in locations for flag in flags):
            continue
        desired = next((flag for flag in flags if locations[flag] not in paid), 0)
        key = session, desired, flags
        if cache.get(group) == key:
            continue
        if desired and await ctx.dll(f"/flags?ids={desired}") != f"{desired}=0":
            continue
        table, rows = SOURCES[group]
        words = {}
        for row in rows:
            words[row] = await ctx._param_words(table, row)
            if not words[row]:
                break
        else:
            try:
                edits = plan(rows, words, flags, desired)
            except (ValueError, KeyError) as exc:
                if cache.get(group) != str(exc):
                    logging.warning("Nightreign: %s pickup: %s", group, exc)
                cache[group] = str(exc)
                continue
            if edits and not await ctx.param_writes(table, edits):
                continue
            cache[group] = key
            logging.info("Nightreign: %s pickups: %s", group,
                         f"armed {flags.index(desired) + 1}/{len(flags)}" if desired else "complete")
