"""Static passive chest adjustments for a locally generated Hero Builder regulation."""

import hashlib
import struct


STOCK_HASH = "e10b70fe950f43e020d3180badab34044362bab1c073fb6ffb7dc7503e92553f"
LAYERS = {"Guardian": (1100, 701550), "Ironeye": (2100, 702000), "Duchess": (3100, -1),
          "Raider": (4300, 704300), "Undertaker": (9100, -1)}
CHESTS = {**LAYERS, "Wylder": (100, -1)}
SKIN_BASES = (5000000, 5010000, 5020000, 5030000, 5050000, 5060000)
EFFECT_OFFSET = 0x30  # EquipParamProtector.residentSpEffectId3
MOVEMENT = ("Wylder", "Guardian", "Ironeye", "Duchess", "Raider", "Revenant", "Recluse", "Executor",
            "Scholar", "Undertaker")
NATIVE_TABLES = {"Wylder": "PlayerCommonParam.param", "Executor": "PlayerCommonParam.param",
                 "Revenant": "NpcParam.param", "Scholar": "EquipParamGoods.param"}
# Passives whose owner check is a player-DLL code gate rather than data. The compiled script and
# armor treat the actor's own passive as Empty; the launch names the borrower to the DLL.
# Necromancy's ghost-on-kill test accepts native Revenant and the listed borrower (Duchess: field roster
# and live .136, Dec 2026; Wylder: 0.0.137 candidate). Wylder's Sixth Sense clears via PlayerCommonParam.
RUNTIME_OWNERS = {"Revenant": ("Wylder", "Duchess")}


def runtime_owner(actor, passive):
    """1-based hero ID for a DLL-gated passive borrower, else None."""
    if passive != actor and actor in RUNTIME_OWNERS.get(passive, ()):
        return MOVEMENT.index(actor) + 1
    return None


def outfit_groups(base):
    return SKIN_BASES if MOVEMENT.index(base) < 8 else (5000000, 5010000, 5020000, 5030000, 5060000, 5070000)


def resident_writes(base, passive, *, keep_base=False):
    """Return (row, byte offset, original s32, selected s32) for verified stock chest variants."""
    if base in MOVEMENT and (keep_base or base in NATIVE_TABLES and base not in CHESTS):
        if passive in (base, None, "native"):
            return []
        if passive not in LAYERS:
            raise ValueError("Unsupported additional resident passive")
        effect = LAYERS[passive][1]
        if effect == -1:
            return []
        # residentSpEffectId on the headpiece is free on every supported outfit.
        index = MOVEMENT.index(base)
        return [(skin + 1000 * index, 0x28, -1, effect) for skin in outfit_groups(base)]
    if base not in CHESTS or passive not in {*LAYERS, base, None, "native"}:
        raise ValueError("No verified passive chest-slot pairing for this combination")
    suffix, original = CHESTS[base]
    effective = base if passive == "native" else passive
    replace = CHESTS[effective][1] if effective else -1
    if replace == original:
        return []
    return [(skin + suffix, EFFECT_OFFSET, original, replace) for skin in outfit_groups(base)]


def build_resident_trial(stock, base, passive, *, keep_base=False):
    """Build from a stock loose param obtained by the caller. Return modified bytes for staging."""
    if hashlib.sha256(stock).hexdigest() != STOCK_HASH:
        raise ValueError("Unrecognized or modified EquipParamProtector; use the verified stock copy")
    count, = struct.unpack_from("<H", stock, 10)
    rows = {row: start for row, start, _ in struct.iter_unpack("<i4xQQ", stock[64:64 + count*24])}
    out = bytearray(stock)
    for row, offset, original, selected in resident_writes(base, passive, keep_base=keep_base):
        if struct.unpack_from("<i", stock, rows[row] + offset)[0] != original:
            raise ValueError(f"Unexpected resident effect on row {row}")
        struct.pack_into("<i", out, rows[row] + offset, selected)
    return bytes(out)


def restore_resident_trial(current, stock, base, passive):
    expected = build_resident_trial(stock, base, passive)
    if current != expected:
        raise ValueError("Current rows differ from this trial; refusing to replace another modification")
    return stock


def add_sword_charge(stock, armor, actor):
    """Supply Executor's deflect accumulator without using the passive's head slot."""
    if actor == "Executor" or hashlib.sha256(stock).hexdigest() != STOCK_HASH:
        raise ValueError("Expected a Cursed Sword borrower and supported armor")
    count, = struct.unpack_from("<H", stock, 10)
    rows = {row: start for row, start, _ in struct.iter_unpack("<i4xQQ", stock[64:64 + count*24])}
    out = bytearray(armor)
    for skin in outfit_groups(actor):
        pos = rows[skin + 1000 * MOVEMENT.index(actor)] + 0x2c
        if struct.unpack_from("<i", out, pos)[0] != -1:
            raise ValueError("Occupied Cursed Sword resident slot")
        struct.pack_into("<i", out, pos, 707050)
    return bytes(out)


def changes_confluence(actor, passive, keep_base):
    if passive in (actor, "native"):
        return False
    return passive == "Undertaker" or actor == "Undertaker" and not keep_base


def build_confluence(stock, actor):
    """Route the two Confluence effect filters. Native and additional recipients share an OR list."""
    if hashlib.sha256(stock).hexdigest() != "709b9a4194e57dcc99e452027d18a75037d57346379d005687cebdde4f2bd2a2":
        raise ValueError("Unexpected stock Confluence effect table")
    count, = struct.unpack_from("<H", stock, 10)
    rows = {row: pos for row, pos, _ in struct.iter_unpack("<i4xQQ", stock[64:64 + count*24])}
    identity_row = rows[7999000 + 10 * MOVEMENT.index(actor)]
    identity, = struct.unpack_from("<H", stock, identity_row + 0x156)
    no_recipient = 0x7fff
    if any(struct.unpack_from("<H", stock, pos + 0x156)[0] == no_recipient for pos in rows.values()):
        raise ValueError("Expected a stateInfo unused by all stock effects")
    result = bytearray(stock)
    for effect in (709300, 709301):
        offset = rows[effect] + 0x2b8
        if struct.unpack_from("<3H", stock, offset) != (2227, 0, 0):
            raise ValueError("Unexpected Confluence invocation conditions")
        conditions = (no_recipient, 0, 0) if actor == "Undertaker" else (2227, identity, 0)
        struct.pack_into("<3H", result, offset, *conditions)
    return bytes(result)


def suppress_sixth_sense(stock):
    """Remove the armed-effect lookup used by both the native update and lethal-hit test."""
    if hashlib.sha256(stock).hexdigest() != "f50c39c5c7dc5beeb2b01a2ecf21389b9f961deb2a921e825f570c3a767ffd68":
        raise ValueError("Unrecognized PlayerCommonParam for Sixth Sense")
    count, = struct.unpack_from("<H", stock, 10)
    rows = {row: start for row, start, _ in struct.iter_unpack("<i4xQQ", stock[64:64 + count * 24])}
    result = bytearray(stock)
    offset = rows[0] + 0x124
    if struct.unpack_from("<ii", stock, offset) != (700600, 700601):
        raise ValueError("Unexpected Sixth Sense active and spent IDs")
    # -1 is the native lookup's fallback when PlayerCommonParam is absent.
    struct.pack_into("<i", result, offset, -1)
    return bytes(result)


def native_table(actor, passive, keep_base):
    if keep_base or passive in ("native", actor):
        return None
    return NATIVE_TABLES.get(actor)


def replace_native(stock, actor):
    """Solo trial for the selected movement actor. Restore stock by omitting the override."""
    if actor == "Wylder":
        return suppress_sixth_sense(stock)
    hashes = {"Revenant": "6d4573766e530819bdc7ac8b398e118041a9f29067e9b9a9cca4ba6d5e40c757",
              "Scholar": "86f57effe6cec0b254987e80842b82e4dcad3d0888c45912ba1937637109087e",
              "Executor": "f50c39c5c7dc5beeb2b01a2ecf21389b9f961deb2a921e825f570c3a767ffd68"}
    if hashlib.sha256(stock).hexdigest() != hashes[actor]:
        raise ValueError(f"Unexpected stock {NATIVE_TABLES[actor]}")
    count, = struct.unpack_from("<H", stock, 10)
    out = bytearray(stock)
    for row, pos, _ in struct.iter_unpack("<i4xQQ", stock[64:64 + count*24]):
        if actor == "Revenant":
            # NPC eligibility check in the ghost-on-kill routine, before its probability roll.
            out[pos + 0x26a] &= 0xfe
        elif actor == "Scholar":
            # Bagcraft's carry override, category and XP. Category zero is stock unclassified.
            struct.pack_into("<bB", out, pos + 0xa2, -1, 0)
            struct.pack_into("<H", out, pos + 0xd8, 0)
        elif actor == "Executor" and row == 0:
            # The effect-removal handler grants the base and relic enhancement together.
            for offset, expected in ((0x178, 707070), (0x188, 7500701)):
                if struct.unpack_from("<i", stock, pos + offset)[0] != expected:
                    raise ValueError("Unexpected Tenacity effect lookup")
                struct.pack_into("<i", out, pos + offset, -1)
    return bytes(out)
