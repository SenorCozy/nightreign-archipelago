"""Scarab talisman check (scarab_check, prototype). Pure planning; the client feeds it param words and sends the writes.

While the seed's scarab location is open, the client sets the pickup flag (getItemFlagId01, +0x60) of the scarab
family's enemy lot rows to SCARAB_FLAG. The rows keep their native talisman draw (id / category 7 / weight are never
touched). Picking the dropped talisman up raises the flag; the normal check loop sends the location. Once the location
is sent (or the flag is already on), the client writes 0 back, so later scarabs drop exactly as vanilla.

Live evidence (2026-11-24, seeds/scarab-tag-lab): with a DIRECT goods column + pickup flag, pickup raised the flag at
19:59:18 and the location paid once. Not yet seen live: a flag on the category-7 table draw (this prototype's case).

Rows: scarab NPCs 419xxxxx use itemLotId_enemy 24191000 (most), 24191010 (41912010), 24191020 (41912020), and
chaosMatchingItemLotId 24191050 (all); 24191051 is the family's fifth row. Column 1 of each is a category-7 draw.
One shared flag identifies the FIRST collection only, not an individual scarab.
"""
from typing import Dict, List, Optional, Tuple

ROWS: Dict[int, int] = {24191000: 4000000, 24191010: 4000100, 24191020: 4000200, 24191050: 4000000,
                        24191051: 4000000}
L_ID, L_CAT, L_POINTS, L_FLAG = 0x00, 0x20, 0x40, 0x60
WORDS = (L_ID, L_CAT, L_POINTS, L_FLAG)

Write = Tuple[int, int, str, int]


def native(row: int, w: Dict[int, int]) -> bool:
    """The row still draws its own talisman table (whatever its flag word)."""
    return (w.get(L_ID), w.get(L_CAT), w.get(L_POINTS, 0) & 0xFFFF) == (ROWS[row], 7, 1000)


def plan(words: Dict[int, Dict[int, int]], flag: int, want_tag: bool) -> Tuple[Optional[List[Write]], str]:
    """words: row -> {offset: u32} as read now. Returns (writes, reason); writes None = refuse (leave everything).
    want_tag: set +0x60 = flag on every row whose flag word is 0; otherwise clear only rows holding OUR flag.
    Refuses when a row's draw isn't the native talisman table, or its flag word holds someone else's flag."""
    for row in ROWS:
        w = words.get(row)
        if w is None or any(o not in w for o in WORDS):
            return None, f"row {row} unreadable"
        if not native(row, w):
            return None, f"row {row} does not draw its native talisman table (another mod or edit?)"
        if w[L_FLAG] not in (0, flag):
            return None, f"row {row} already has pickup flag {w[L_FLAG]}"
    if want_tag:
        return [(r, L_FLAG, "u32", flag) for r in ROWS if words[r][L_FLAG] == 0], "tag"
    return [(r, L_FLAG, "u32", 0) for r in ROWS if words[r][L_FLAG] == flag], "restore"


def config(slot_data) -> Optional[dict]:
    """The seed's scarab config, or None (option off, or slot data from before the option existed)."""
    cfg = (slot_data or {}).get("scarab")
    if not isinstance(cfg, dict) or not isinstance(cfg.get("flag"), int):
        return None
    return cfg
