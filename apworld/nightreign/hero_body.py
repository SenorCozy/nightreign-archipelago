"""Offline developer trial for a donor body mesh and attribute growth on a native movement base."""

import hashlib
import struct


ROSTER = ("Wylder", "Guardian", "Ironeye", "Duchess", "Raider", "Revenant", "Recluse", "Executor",
          "Scholar", "Undertaker")
PROTECTOR = "EquipParamProtector.param"
STATUS = "HeroStatusParam.param"
STOCK_HASHES = {
    PROTECTOR: "e10b70fe950f43e020d3180badab34044362bab1c073fb6ffb7dc7503e92553f",
    STATUS: "40554b6aee9073590dd56af4c3931e0af15489cc215cd0d67671a2a8d6701cad",
}
LEVELS = (1, 2, 12, 15)


def _rows(members, name):
    data = members.get(name)
    if data is None or hashlib.sha256(data).hexdigest() != STOCK_HASHES[name]:
        raise ValueError(f"Unrecognized {name}; supply its original supported stock member")
    count, = struct.unpack_from("<H", data, 10)
    rows = {row: start for row, start, _ in struct.iter_unpack("<i4xQQ", data[64:64 + count*24])}
    return data, rows


def _appearance(members, base_id, donor_id):
    data, rows = _rows(members, PROTECTOR)
    # Default stock outfits carry the Nightfarer mesh on the chest, in bd_m_50X0.partsbnd.dcx.
    # Preserve the equipped item, other protector rows, body scale and every effect/stat field.
    donor = rows[5000100 + 1000 * donor_id]
    model = data[donor + 0xa4:donor + 0xa6]
    skin_groups = (500, 501, 502, 503, 505, 506) if base_id < 8 else (500, 501, 502, 503, 506, 507)
    out = bytearray(data)
    for group in skin_groups:
        offset = rows[group * 10000 + base_id * 1000 + 100] + 0xa4
        out[offset:offset + 2] = model
    return bytes(out)


def _growth(members, base_id, donor_id):
    data, rows = _rows(members, STATUS)
    out = bytearray(data)
    for i, level in enumerate(LEVELS):
        target = rows[(1 + base_id) * 10000 + i]
        source = rows[(1 + donor_id) * 10000 + i]
        if any(struct.unpack_from("<H", data, off + 4)[0] != level for off in (target, source)):
            raise ValueError("Unexpected HeroStatusParam level anchor")
        # Eight signed attribute bytes, through Arcane. Skill, summons and beast reinforce follow.
        out[target + 6:target + 14] = data[source + 6:source + 14]
    return bytes(out)


def build_body_trial(stock_members, base, appearance, stats, *, dlc=False):
    """Return only changed loose param members. A disabled or empty category keeps the native base."""
    eligible = ROSTER if dlc else ROSTER[:8]
    if base not in eligible:
        raise ValueError("Native movement base is unavailable in this slot")
    result = {}
    base_id = ROSTER.index(base)
    for name, choice, build in ((PROTECTOR, appearance, _appearance), (STATUS, stats, _growth)):
        if choice is None or choice == "native" or choice == base:
            continue
        if choice not in eligible:
            raise ValueError(f"Body trial donor is unavailable in this slot: {choice}")
        result[name] = build(stock_members, base_id, ROSTER.index(choice))
    return result
