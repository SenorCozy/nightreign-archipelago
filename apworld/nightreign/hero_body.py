"""Build the player's donor appearance, attribute growth, action gear and guide tables."""

import hashlib
import struct


ROSTER = ("Wylder", "Guardian", "Ironeye", "Duchess", "Raider", "Revenant", "Recluse", "Executor",
          "Scholar", "Undertaker")
PROTECTOR = "EquipParamProtector.param"
STATUS = "HeroStatusParam.param"
ABILITY = "HeroParam.param"
ACTION_EQUIPMENT = "CharaInitParam.param"
OPERATIONS = "HeroOperationExplanationParam.param"
ATTACH = "AttachEffectParam.param"
EFFECT = "SpEffectParam.param"
STOCK_HASHES = {
    ACTION_EQUIPMENT: "a62e8c9d072b0ce73f6cff7462e3a981b58f88603184ca4afe26680225614822",
    ATTACH: "dad273c855d54574301d62a8a816ee627dee90968d1f1404c11a3fd003cacc90",
    EFFECT: "709b9a4194e57dcc99e452027d18a75037d57346379d005687cebdde4f2bd2a2",
    OPERATIONS: "9044cf04e5274cea5a66eec87bf28eba1f01b3160d66729359f4dcaeef03ad0c",
    ABILITY: "68fdeba7f9839805a535bee8fc996f2e6d1671fe4df1adca491bc39a63cc2504",
    PROTECTOR: "e10b70fe950f43e020d3180badab34044362bab1c073fb6ffb7dc7503e92553f",
    STATUS: "40554b6aee9073590dd56af4c3931e0af15489cc215cd0d67671a2a8d6701cad",
}
LEVELS = (1, 2, 12, 15)
DISPLAY_FIELDS = {
    "passive": (0x7C, 0x80, 0x84, 0x94, 0x9C),
    "skill": (0x1C, 0x20, 0x24, 0x8C, 0xA0),
    "ultimate": (0x28, 0x2C, 0x30, 0x90, 0xA4),
}
GUIDE_FIELDS = (8, 12, 16)


def _rows(members, name):
    data = members.get(name)
    if data is None or hashlib.sha256(data).hexdigest() != STOCK_HASHES[name]:
        raise ValueError(f"Unrecognized {name}; supply its original supported stock member")
    count, = struct.unpack_from("<H", data, 10)
    rows = {row: start for row, start, _ in struct.iter_unpack("<i4xQQ", data[64:64 + count*24])}
    return data, rows


def build_ability_row(members, actor, skill, ultimate, *, passive=None):
    """Copy donor HUD fields and normal charge settings onto the movement actor only."""
    data, rows = _rows(members, ABILITY)
    target = rows[ROSTER.index(actor) + 1]
    result = bytearray(data)
    # Passive title, summary, icon, description and second title. No passive behavior fields.
    for donor, offsets in ((passive, DISPLAY_FIELDS["passive"]),
                           (skill, DISPLAY_FIELDS["skill"] + (0x74, 0x78)),
                           (ultimate, DISPLAY_FIELDS["ultimate"] + (0x70,))):
        if donor in (None, "native", actor):
            continue
        source = rows[ROSTER.index(donor) + 1]
        for offset in offsets:
            result[target+offset:target+offset+4] = data[source+offset:source+offset+4]
    return bytes(result)


def build_action_equipment(members, kits, actor, skill, ultimate):
    """Give each player garb its donors' skill and art weapons, including an empty slot."""
    data, rows = _rows(members, ACTION_EQUIPMENT)
    actor_default, *actor_garbs = kits[ROSTER.index(actor) + 1][1]
    result = bytearray(data)
    slots = [(0x4C, skill), (0x50, ultimate)]
    # Ironeye's extra model is the stowed Single Shot bow. Revenant's own
    # helper belongs to her left claw and shares this single equipment slot.
    if ultimate == "Ironeye":
        slots.append((0x54, ultimate))
    for offset, donor in slots:
        if donor in (None, "native", actor):
            continue
        donor_rows = kits[ROSTER.index(donor) + 1][1]
        donor_default = donor_rows[0]
        for target in (actor_default, *actor_garbs):
            matching_garb = donor_default + target - actor_default
            source = rows[matching_garb if matching_garb in donor_rows else donor_default] + offset
            dest = rows[target] + offset
            if offset == 0x54 and struct.unpack_from("<i", data, dest)[0] != -1:
                continue
            result[dest:dest + 4] = data[source:source + 4]
    return bytes(result)


def changes_charge_relics(actor, skill):
    return skill not in (None, "native", actor) and bool({actor, skill}.intersection(("Wylder", "Ironeye")))


def build_charge_relics(members, actor, skill):
    """Let an equipped extra-use relic follow its skill on the one mixed movement actor."""
    if not changes_charge_relics(actor, skill):
        return {}
    data, rows = _rows(members, ATTACH)
    result = bytearray(data)
    actor_index = ROSTER.index(actor)
    actor_bit = 1 << actor_index
    # The two Wylder tiers reference the same effect. Each row has its own allow mask.
    for row, owner in ((11000, "Wylder"), (7033200, "Wylder"), (7270100, "Ironeye")):
        if owner not in (actor, skill):
            continue
        offset = rows[row] + 0x25
        mask, = struct.unpack_from("<H", data, offset)
        if mask & 0x3ff != 1 << ROSTER.index(owner):
            raise ValueError("Unexpected extra-use relic eligibility")
        updated = mask | actor_bit if owner == skill else mask & ~actor_bit
        struct.pack_into("<H", result, offset, updated)
    edits = {ATTACH: bytes(result)}
    if skill == "Ironeye":
        effects, effect_rows = _rows(members, EFFECT)
        offset = effect_rows[7270100] + 0x2b8
        if struct.unpack_from("<3H", effects, offset) != (2250, 0, 0):
            raise ValueError("Unexpected Marking charge conditions")
        identity, = struct.unpack_from("<H", effects, effect_rows[7999000 + 10 * actor_index] + 0x156)
        # The three slots are alternatives. Keep stock Ironeye eligible on a character switch.
        result = bytearray(effects)
        struct.pack_into("<H", result, offset + 2, identity)
        edits[EFFECT] = bytes(result)
    return edits


def build_operation_rows(members, actor, skill, ultimate, *, passive=None):
    """Retain the actor's three guide slots and give each its donor's conditional hint."""
    data, rows = _rows(members, OPERATIONS)
    actor_base = 100 * (ROSTER.index(actor) + 1)
    result = bytearray(data)
    for slot, donor in enumerate((passive, skill, ultimate)):
        if donor in (None, "native", actor):
            continue
        source = rows[100 * (ROSTER.index(donor) + 1) + slot]
        target = rows[actor_base + slot]
        for offset in GUIDE_FIELDS:
            result[target+offset:target+offset+4] = data[source+offset:source+offset+4]
    return bytes(result)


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
