"""Read physical defeat evidence for verified vanilla encounter placements during solo expeditions."""
import json
from .physical_encounter_data import SITES

POI = {"camp","ruins","great_church","fort","castle_rooftop","castle_basement"}


def native_key(candidates, how, player, pin=0):
    pattern, seed = player.get("layout_pattern"), player.get("layout_seed")
    area = player.get("map") or ""
    if (type(pattern) is int and pattern in candidates and pattern in SITES and
            type(seed) is int and 0 < seed <= 0xffffffff and (not pin or seed == pin) and
            area and not area.startswith(("m10_", "m11_")) and how.startswith("exact") and "," not in how):
        return [pattern, seed]
    return None


VANILLA_WORDS = (("LotResultPlayAreaParam", 0, 0x10, 318509889),
                 ("EquipParamWeapon", 24040000, 0xEC, 16455680),
                 ("CharaInitParam", 50730, 0x1C, 5037000))


async def vanilla_runtime(ctx):
    for name, row, off, expected in VANILLA_WORDS:
        word = await ctx._param_words(name, row, (off,))
        if not word or word.get(off) != expected:
            return False
    return True


async def verified_sample(ctx, candidates, how, pin):
    """Bracket the flag batch with actual data fingerprints and native expedition identities."""
    if (ctx.slot_data or {}).get("data_profile") != "vanilla" or not await vanilla_runtime(ctx):
        return None
    try:
        first = json.loads(await ctx.dll("/player") or "{}")
        key = native_key(candidates, how, first, pin)
        if not key:
            return None
        values = await ctx.read_flags(sorted({entry[2] for entry in SITES[key[0]].values()}))
        second = json.loads(await ctx.dll("/player") or "{}")
        if (values and native_key(candidates, how, second, pin) == key and first.get("map") == second.get("map")
                and await vanilla_runtime(ctx)):
            return key, values
    except (TypeError, ValueError, AttributeError):
        return None
    return None


def break_observation(attempt):
    """Forget the edge baseline across a gap, retaining confirmed clears for the same expedition."""
    prior = attempt.get("physical_encounters")
    if prior:
        prior["last"].clear()


def observe(attempt, key, values):
    """Only known zero-to-one transitions prove kills. Baseline high values and missing reads do not."""
    sample = attempt.get("physical_encounters")
    if sample is None or sample["key"] != key:
        sample = attempt["physical_encounters"] = {"key": key, "last": {}, "cleared":[]}
    cleared = set(sample["cleared"])
    for slot, (_, _, flag, _) in SITES[key[0]].items():
        current = values.get(flag)
        if current not in ("0","1"):
            sample["last"].pop(str(slot), None)
            continue
        previous = sample["last"].get(str(slot))
        if previous == "0" and current == "1":
            cleared.add(slot)
        sample["last"][str(slot)] = current
    sample["cleared"] = sorted(cleared)
    return cleared


def claims(sites, cleared, sets, binds, checked):
    flags = {sites[slot][1] for slot in cleared}
    result = {int(loc) for loc, members in sets.items() if flags.intersection(members)}
    result.update(loc for loc, spot in binds.items() if spot["kind"] == "tile" and spot["slot"] in cleared
                  and spot["tile"] == sites[spot["slot"]][0])
    return result - checked


def mark(state, sites, cleared, counts, checked, labels):
    pending, configured = {}, set()
    for loc, (kind, n) in counts.items():
        loc = int(loc)
        configured.add(kind)
        if loc not in checked and (kind not in pending or n < pending[kind][0]):
            pending[kind] = n, labels.get(loc, str(loc))
    for poi in state["pois"]:
        slot = poi["slot"]
        if slot not in sites or not poi.get("certain") or poi["tile"] != sites[slot][0]:
            continue
        kind = sites[slot][3]
        if slot in cleared:
            poi["killed"] = True
            continue
        tracks = ({kind, "poi_boss"} if kind in POI else {kind}) & configured
        poi["milestones_complete"] = bool(tracks) and tracks.isdisjoint(pending)
        for track in sorted(tracks):
            if track in pending:
                poi["open_checks"].append(pending[track][1])
