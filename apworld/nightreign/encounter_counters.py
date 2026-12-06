"""Encounter milestone sources, keyed by defeat event and physical placement."""
from itertools import groupby

from .map_data import FLAG_TILE, PATTERNS, SIGNATURE_FLAGS, SLOTS
from .shifted_data import SHIFTED_POIS
from .tier_data import CASTLE_ROOF_SLOTS

# Native field-boss map icons 16 and 28, excluding roof-only placements.
# The same tile can also be on a castle roof; the client resolves that at the kill.
FIELD_TILES = {4551, 4651, 4652, 4653, 4654, 4655, 4656, 4657, 4658, 4659,
               4662, 4663, 4664, 4665, 4666, 4667, 4668, 4669, 4671, 4672,
               4674, 4677}
FIELD_FLAGS = {flag for flag, tile in FLAG_TILE.items() if tile in FIELD_TILES}
# Native mapIndex 1 occurs on these field tiles; all roof placements have index 0.
COPY_STRIDE = 100_000_000
NUMBERED_FIELD_TILES = {4652, 4653, 4654, 4656, 4663, 4664, 4666, 4667, 4668, 4674}
FIELD_FLAGS.update(flag + COPY_STRIDE for flag, tile in FLAG_TILE.items() if tile in NUMBERED_FIELD_TILES)
ICE_DRAGON = {flag for _, kind, label, _, _, _, flags in SHIFTED_POIS[7601]
              if kind == "boss" and label == "Ice Dragon" for flag in flags}
FIELD_FLAGS.update(flag for sites in SHIFTED_POIS.values() for _, kind, _, _, _, _, flags in sites
                   if kind == "boss" for flag in flags)

# Great Hollow's POI map icons 77/78 and validated underground fort boss events.
# These sites do not feed the native Fort/Camp/Ruins/Great Church totals.
EXTRA_POI_FLAGS = {
    50000800, 50010810, 50020800, 50030800, 50040800, 50050800, 50060800,
    50100800, 50100820, 50100830, 50100840, 50110820, 50110830, 50110840, 50110860,
    53500800, 53500810, 53510800, 53510810, 53670810, 53670820, 53680800,
    53680810, 53800800, 53810800, 53820800, 53830800,
}
# Highest physical mapIndex at each validated DLC site; every index through zero occurs.
_DLC_MAX_INDEX = {5000: 3, 5001: 3, 5002: 3, 5003: 2, 5004: 3, 5005: 3, 5006: 2, 5010: 5, 5011: 4}
EXTRA_POI_FLAGS.update({flag + copy * COPY_STRIDE for flag in EXTRA_POI_FLAGS
                        for copy in range(1, _DLC_MAX_INDEX.get(FLAG_TILE.get(flag), 0) + 1)})


def roof_role(flag, position, candidates):
    """Return roof or field only when every candidate agrees on the closest copy."""
    roles = set()
    tile = FLAG_TILE.get(flag)
    for pattern in candidates:
        slots = [slot for slot, placed in PATTERNS[pattern][3] if placed == tile]
        if not slots:
            return None
        if len(slots) > 1 and position is not None:
            distances = {slot: (SLOTS[slot][0] - position[0]) ** 2 + (SLOTS[slot][1] - position[1]) ** 2
                         for slot in slots}
            closest = min(distances.values())
            slots = [slot for slot in slots if distances[slot] == closest]
        roles.update("roof" if slot in CASTLE_ROOF_SLOTS else "field" for slot in slots)
    return roles.pop() if len(roles) == 1 else None

def rises(state, watched, snapshot, events):
    """Read each eligible kill once across ordered replay, fallback polls and reconnects."""
    high = set(state.get("boss_flags_on", ()))
    session_flags = set(SIGNATURE_FLAGS) | {7500}
    active = set(state.get("boss_run_flags", ()))
    attempt = state.get("boss_attempt", 0)
    result = []

    def transition(flag, value, pos):
        if flag not in watched:
            return
        if value and flag not in high:
            if flag not in ICE_DRAGON or not ICE_DRAGON.intersection(high):
                result.append((flag, pos, frozenset(active - {7500}), attempt))
        (high.add if value else high.discard)(flag)

    def observe_run(flag, value):
        nonlocal attempt
        if flag in session_flags:
            if flag == 7500 and value and flag not in active:
                attempt += 1
            (active.add if value else active.discard)(flag)

    if events is None and state.get("boss_ordered"):
        return []
    if not state.get("boss_ordered"):
        changed = {f for _, f, _, _ in events or ()}
        for f in session_flags - changed:
            if snapshot.get(f) in ("0", "1"):
                observe_run(f, snapshot[f] == "1")
        for f in sorted(watched - changed):
            if snapshot.get(f) in ("0", "1"):
                transition(f, snapshot[f] == "1", None)
    for _, batch in groupby(events or (), key=lambda entry: entry[0]):
        entries = list(batch)
        for _, flag, value, _ in entries:
            observe_run(flag, value)
        for _, flag, value, pos in entries:
            transition(flag, value, pos)
    if events is not None:
        state["boss_ordered"] = True
    state["boss_flags_on"] = sorted(high)
    state["boss_run_flags"] = sorted(active)
    state["boss_attempt"] = attempt
    return result
