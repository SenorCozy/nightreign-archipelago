"""Static passive chest adjustments for a private developer test regulation package."""

import hashlib
import struct


STOCK_HASH = "e10b70fe950f43e020d3180badab34044362bab1c073fb6ffb7dc7503e92553f"
LAYERS = {"Guardian": (1100, 701550), "Ironeye": (2100, 702000), "Duchess": (3100, -1)}
SKIN_BASES = (5000000, 5010000, 5020000, 5030000, 5050000, 5060000)
EFFECT_OFFSET = 0x30  # EquipParamProtector.residentSpEffectId3


def resident_writes(base, passive):
    """Return (row, byte offset, original s32, selected s32) for verified stock chest variants."""
    if base not in LAYERS or passive not in {*LAYERS, None, "native"}:
        raise ValueError("No verified passive chest-slot pairing for this combination")
    suffix, original = LAYERS[base]
    effective = base if passive == "native" else passive
    replace = LAYERS[effective][1] if effective else -1
    if replace == original:
        return []
    return [(skin + suffix, EFFECT_OFFSET, original, replace) for skin in SKIN_BASES]


def build_resident_trial(stock, base, passive):
    """Build from a stock loose param obtained by the caller. Return modified bytes for staging."""
    if hashlib.sha256(stock).hexdigest() != STOCK_HASH:
        raise ValueError("Unrecognized or modified EquipParamProtector; use the verified stock copy")
    count, = struct.unpack_from("<H", stock, 10)
    rows = {row: start for row, start, _ in struct.iter_unpack("<i4xQQ", stock[64:64 + count*24])}
    out = bytearray(stock)
    for row, offset, original, selected in resident_writes(base, passive):
        if struct.unpack_from("<i", stock, rows[row] + offset)[0] != original:
            raise ValueError(f"Unexpected resident effect on row {row}")
        struct.pack_into("<i", out, rows[row] + offset, selected)
    return bytes(out)


def restore_resident_trial(current, stock, base, passive):
    expected = build_resident_trial(stock, base, passive)
    if current != expected:
        raise ValueError("Current rows differ from this trial; refusing to replace another modification")
    return stock
