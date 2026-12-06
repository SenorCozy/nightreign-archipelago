"""Native encounter clears and buried treasure lids for optional expedition milestones."""
from itertools import groupby

# Native four-bit clear counts, used by common event 1406. The map defeat
# events feed these counters across alternate bosses, layouts and map copies.
COUNTER_BASES = {"fort": 8160, "camp": 8165, "ruins": 8170, "great_church": 8175}
# ObjAct lid flags on matched buried treasure assets (23 positive flags across
# 46 validated placements). Selection flags 9100-9119 are set before opening.
BURIED_CHEST_LIDS = (
    1027408300, 1037408300, 1037408301, 1038408300, 1038408301, 1042368200, 1042378200,
    1042388200, 1042398200, 1043378220, 1043388200, 1043398200, 1044368200, 1044388210,
    1044398200, 1045378200, 1045398210, 1046408300, 1046408301, 1048408300, 1057408300,
    1057408301, 1058408300,
)


def flag_units(kinds):
    """Flag -> (counter, bit weight) or (chest, native lid id)."""
    units = {base + bit: (kind, 1 << bit) for kind, base in COUNTER_BASES.items() if kind in kinds or "poi_boss" in kinds
             for bit in range(4)}
    if "chest" in kinds:
        units.update({flag: ("chest", flag) for flag in BURIED_CHEST_LIDS})
    return units


def collect(state, units, snapshot, events):
    """Consume ordered flag changes exactly once per site activation across polls and reconnects.

    An absent change log leaves the journal in place after ordered tracking has begun.
    Its cursor and transitions will both be retried. Older clients using only snapshots
    can still accumulate witnessed rises. Unreadable bits in a snapshot preserve their
    prior state (a missing sparse flag-group is not an observed off transition).
    """
    if not units:
        return []
    high = set(state.get("site_flags_on", ())) & units.keys()
    gains = []

    def apply(changes):
        previous = high.copy()
        for f, value in changes:
            (high.add if value else high.discard)(f)
        if high == previous:
            return
        gains.extend(units[f] for f in sorted(high - previous) if units[f][0] == "chest")
        for kind, base in COUNTER_BASES.items():
            if base not in units:
                continue
            before = sum(1 << i for i in range(4) if base + i in previous)
            after = sum(1 << i for i in range(4) if base + i in high)
            gains.extend((kind, count) for count in range(before + 1, after + 1))

    if events is not None:
        if not state.get("site_ordered"):
            changed = {f for _, f, _, _ in events}
            apply((f, snapshot[f] == "1") for f in units.keys() - changed if snapshot.get(f) in ("0", "1"))
        for _, batch in groupby(events, key=lambda event: event[0]):
            apply((flag, value) for _, flag, value, _ in batch if flag in units)
        state["site_ordered"] = True
    elif not state.get("site_ordered"):
        apply((f, snapshot[f] == "1") for f in units if snapshot.get(f) in ("0", "1"))
    state["site_flags_on"] = sorted(high)
    return gains
