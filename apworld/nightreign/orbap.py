"""Archipelago cards in dormant power orbs (orb_ap_items, world 0.0.66). Mechanics proven live 2026-11-22 (see
DESIGN-NOTES "Orb AP card: proven mechanics"):

- Card 2 of a field-boss orb is the boss's second reward lot row (orb_data.FIELD_CARD2_LOTS); it always shows.
  Column 1 of that row becomes our card (ItemLotParam category 1 = goods, weight 1000), column 2 keeps its pool at
  weight 1, and column 1's getItemFlagId is the check's flag: it rises the moment the player PICKS the card.
- The card is a passive: Rune of the Strong copy 8500102 (a type-11 goods row + PermanentBuffParam row + passive name
  slot). A passive pick applies at once (no slot prompt, nothing in the inventory). It is renamed after the AP item
  and its effect is made inert. Live 2026-11-22: the card's NAME is PermanentBuffName[SpEffectParam[spEffectId]
  +0x39C], so zeroing spEffectId (our first try) also killed the name ("?PermanentBuffName?"). Instead its own
  SpEffectParam row (8500102) becomes a copy of row 0 (the empty template; 12 words differ) except +0x39C. The only lots that give 8500102 (evergaol 6430000/6430010) give the identical copy
  8500101 while we use it.
- One check is live at a time: the first open slot. Once its flag rises the client sends the check (it is a normal
  location flag) and the next sync moves the card to the next slot's flag and name; with no slot left everything is
  put back to vanilla.

v1 limitation (user design, not yet built): "a specific orb" for seeded layouts / an orb rolled per expedition.
New slots use a weighted fourth native outcome on card 2. Legacy slots retain the original column-1 patch.
"""
from math import gcd
from typing import Dict, List, Optional, Tuple

from .orb_data import FIELD_CARD2_LOTS

PLACEHOLDER = 8500102          # Rune of the Strong copy: goods (type 11) + PermanentBuffParam + PermanentBuffName slot
SUBSTITUTE = 8500101           # identical copy the evergaol lots give meanwhile
EVERGAOL_LOTS = (6430000, 6430010)
# ItemLotParam (224-byte rows, live layout): +0x00 lotItemId01 (s32), +0x20 lotItemCategory01, +0x40 basePoint01|02
# (two u16), +0x60 getItemFlagId01. Only these four words are touched (the item-count bytes don't match paramdef order).
L_ID, L_CAT, L_POINTS, L_FLAG = 0x00, 0x20, 0x40, 0x60
CARD_POINTS = 1000 | (1 << 16)  # our card 1000 : the row's own column-2 pool 1
# Native rows have up to three ordinary outcomes. Column four is reserved only after
# inspecting the loaded row. Quantity bytes begin at 0x8a, so column four is at 0x8d.
WEIGHTED_OFFSETS = (L_ID + 12, L_CAT + 12, L_FLAG + 12, L_POINTS, L_POINTS + 4,
                    L_POINTS + 8, L_POINTS + 12, 0x8c)
# PermanentBuffParam: +0 spEffectId, +4 iconId. EquipParamGoods: iconId u16 at +48.
B_SPEFFECT, B_ICON, G_ICON = 0, 4, 48
SPEFFECT_TEMPLATE = 0           # SpEffectParam row 0: default values only (inert)
SPEFFECT_NAME_OFF = 0x39C       # SpEffectParam field holding the passive-name id (= the row id for passives)
BUFF_TEXT = (110, 270)          # PermanentBuffName + PermanentBuffInfo share this signature (pick a copy with tidx)
BUFF_CAPTION = (107, 237)
ORIGINAL_NAME = "Rune of the Strong"


def live_flag(flags: List[int], done) -> Optional[int]:
    """The slot whose card is offered now: the first not yet checked (or pending)."""
    return next((f for f in flags if f not in done), None)


# orb_ap_scale_merchant (0.0.77): card 2 of the Scale-Bearing Merchant's talisman orb (reward base 6320000, which
# Libra's Curse of the Demon invasion also drops). Its column 1 is a talisman table (cat7 4000202, weight 1000).
MERCHANT_CARD2_LOTS = [6320001]


def card_rows(extra=()) -> List[int]:
    return list(FIELD_CARD2_LOTS) + [r for r in extra if r not in FIELD_CARD2_LOTS]


def lot_writes(flag: int, rows=None) -> List[Tuple[int, int, str, int]]:
    out = []
    for row in (FIELD_CARD2_LOTS if rows is None else rows):
        out += [(row, L_ID, "u32", PLACEHOLDER), (row, L_CAT, "u32", 1), (row, L_POINTS, "u32", CARD_POINTS),
                (row, L_FLAG, "u32", flag)]
    return out


def weighted_lot_writes(flag, originals, chance):
    """Add AP as a native lot outcome and retain relative weights of the ordinary choices."""
    out = []
    for row, words in originals.items():
        first, second = words[L_POINTS], words[L_POINTS + 4]
        weights = [first & 0xffff, (first >> 16) & 0xffff, second & 0xffff]
        if (not any(weights) or second >> 16 or words[L_POINTS + 8] or words[L_POINTS + 12]
                or words[L_ID + 12] or words[L_CAT + 12] or words[L_FLAG + 12]):
            continue  # An external mod uses a different lot. Preserve it.
        divisor = gcd(*weights)
        normal = [w // divisor * (100 - chance) for w in weights]
        card = sum(weights) // divisor * chance
        if max(*normal, card) > 0xffff:
            continue
        out.extend([(row, L_ID + 12, "u32", PLACEHOLDER), (row, L_CAT + 12, "u32", 1),
                    (row, L_FLAG + 12, "u32", flag),
                    (row, 0x8c, "u32", (words[0x8c] & 0xffff00ff) | 0x100),
                    (row, L_POINTS, "u32", normal[0] | normal[1] << 16),
                    (row, L_POINTS + 4, "u32", normal[2] | card << 16)])
    return out


def lot_restore(orig: Dict[int, Dict[int, int]]) -> List[Tuple[int, int, str, int]]:
    """orig: row -> {offset: original u32} (read from the game before the first write)."""
    return [(row, off, "u32", v & 0xFFFFFFFF) for row, words in sorted(orig.items()) for off, v in sorted(words.items())]


def buff_writes(icon: Optional[int]) -> List[Tuple[int, int, str, int]]:
    return [(PLACEHOLDER, B_ICON, "u32", icon)] if icon is not None else []


def speffect_writes(orig: Dict[int, int], template: Dict[int, int]) -> List[Tuple[int, int, str, int]]:
    """Make the placeholder's SpEffect row inert: every word that differs from the empty template, except the
    name link (+0x39C)."""
    return [(PLACEHOLDER, o, "u32", v & 0xFFFFFFFF) for o, v in sorted(template.items())
            if o != SPEFFECT_NAME_OFF and orig.get(o) != v]


def labels(item: Optional[str], player: Optional[str], game: Optional[str], flags: int) -> Tuple[str, str, str]:
    """(card name, card description, caption) for the live slot."""
    if not item:
        return ("Archipelago Item", "An item from the multiworld. Choose it to send the check.",
                "An item from the Archipelago multiworld.\nChoosing this card sends the check.")
    kind = "Progression" if flags & 1 else "Useful" if flags & 2 else "Trap" if flags & 4 else "Filler"
    name = f"{item} for {player}" if player else item
    info = f"{kind} item for {player}" + (f" ({game})" if game else "") + ". Choose it to send the check."
    caption = (f"Archipelago item: {item}\nFor: {player}" + (f" ({game})" if game else "") +
               f"\nClassification: {kind}\n\nChoosing this card sends the check.")
    return name, info, caption
