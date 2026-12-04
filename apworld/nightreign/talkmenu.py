"""In-game Archipelago menu at the Small Jar Bazaar (talk mod built by tools/talkmod/build_talkmod.py, world 0.0.50).

The talk script shows "Archipelago Armory" while flag ARMORY_MENU_FLAG is on and "Archipelago Shop" while
SHOP_MENU_FLAG is on (the client sets them); with both off the Bazaar is vanilla. Labels are EventTextForTalk
entries with empty slots, written in memory through the DLL's /text.

Armory page: ShopLineupParam rows 100000-100999 (Elden Ring leftovers nothing else opens). The client writes one row
per unlocked Armory entry (the real weapon / talisman / item, 0 runes, quantity 1, its own pick flag); rows past the
list are hidden (release flag 6000 = always off). Taking an entry sets its pick flag: the client toggles it in the
current Nightfarer's loadout (armory.Armory.toggle), reports it on the overlay, and clears the flag so it can be
taken again.

Pure planning; the client sends the writes.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from .pick_flags_data import PICK_FLAGS
from .shop_slots_data import ARMORY_ROWS
from .shopap import (F_COST, F_EQUIP, F_ICON, F_MTRL, F_NAMEMSG, F_QTYWORD, F_RELEASE, F_STOCK, F_TITLEMSG, F_VALUE,
                     Write, _u32)

TALK_BND = "m10_00_00_00.talkesdbnd.dcx"
ARMORY_MENU_FLAG = 67001
SHOP_MENU_FLAG = 67002
SHOP_SEEN_FLAG = 67006  # set by the talk script when the Archipelago Shop page opens (shop_hints)
EVENT_TEXT = (35, 743)  # EventTextForTalk (group count, string count), engus 1.03
LABELS = {26100001: "Archipelago Armory", 26100002: "Archipelago Shop", 26100003: "Change Nightfarer",
          26100004: "Weapons", 26100005: "Talismans", 26100006: "Items", 26100007: "More weapons"}
# Shop window titles: ShopLineupParam.menuTitleMsgId points into CL_MenuText (231000 = "Shop"); 2012/2013 are empty
# slots there (live 2026-11-22: the title shows "Archipelago Armory").
MENU_TEXT = (172, 2919)
TITLES = {2012: "Archipelago Armory", 2013: "Archipelago Shop", 2014: "Armory: Weapons",
          2015: "Armory: Talismans", 2016: "Armory: Items"}
# One shop page per category (the talk script opens these row ranges); flag = "page has entries" (submenu entry)
PAGES = {"weapon": (100000, 100599, 2014, 67003), "talisman": (100600, 100749, 2015, 67004),
         "goods": (100750, 100999, 2016, 67005)}
ARMORY_TITLE, SHOP_TITLE = 2012, 2013
F_SORT, F_CATEGORY = 56, 60  # unknown_2c (+ unknown_3a) / unknown_3c (+ unknown_4a): vanilla rows fill these
HIDDEN = 6000  # "Flag to always be OFF": a row released by it never shows
EQUIP_TYPE = {"weapon": 0, "talisman": 2, "goods": 3}


def pick_flags(n: int) -> List[int]:
    """One stock flag per Armory row, each the start of its own unreferenced decade (a stock flag starts a ~10-flag
    purchase counter; consecutive flags sold each other out live 2026-11-22). See tools/armory_pick_flags.py."""
    return PICK_FLAGS[:n]


ENTRY_CAP = min(len(ARMORY_ROWS), len(PICK_FLAGS))
PAGE_ROWS = {k: [r for r in ARMORY_ROWS if lo <= r <= hi] for k, (lo, hi, _t, _f) in PAGES.items()}
FLAGS = pick_flags(ENTRY_CAP)
ROW_FLAG = dict(zip(ARMORY_ROWS, FLAGS))  # rows past ENTRY_CAP stay hidden
FLAG_ROW = {f: r for r, f in ROW_FLAG.items()}
# Three previously audited Armory stock flags from otherwise empty talisman rows.
# Keep these rows hidden: the native submenu and companion use their flags to
# request and acknowledge an alternate view of the same weapon rows.
PAGE_CONTROL_ROWS = (100796, 100797, 100798)
OVERFLOW, WANT_MORE, SHOWING_MORE = (ROW_FLAG[r] for r in PAGE_CONTROL_ROWS)
# Append extra goods rows after the historical rows so existing item picks keep
# their original row and stock flag; only overflow uses the widened shop range.
PAGE_ROWS["goods"] = sorted((r for r in PAGE_ROWS["goods"] if r not in PAGE_CONTROL_ROWS),
                            key=lambda r: (r < 100800, r))


def entry_list(unlocked: Dict[str, List[int]], more_weapons=False) -> List[Tuple[str, int]]:
    entries = []
    for kind in ("weapon", "talisman", "goods"):
        capacity = len(PAGE_ROWS[kind])
        start = capacity if more_weapons and kind == "weapon" else 0
        entries.extend((kind, gid) for gid in sorted(unlocked.get(kind, []))[start:start + capacity])
    return entries


def row_writes(row: int, entry, rental=None) -> List[Write]:
    """entry = (kind, game id) to show, or None to hide the row."""
    if entry is None:
        return [(row, F_RELEASE, "u32", HIDDEN)]
    kind, gid = entry
    price, stock = (rental.equip_price(kind, gid), rental.rental_flag(kind, gid)) if rental else (0, ROW_FLAG[row])
    qty_word = 1 | (0 << 16) | (EQUIP_TYPE[kind] << 24)
    # Murk, free: live 2026-11-22 the Roundtable shop hid every rune-priced row (even at 0); Murk rows showed.
    return [(row, F_EQUIP, "u32", gid), (row, F_VALUE, "u32", price), (row, F_MTRL, "u32", _u32(-1)),
            (row, F_STOCK, "u32", stock), (row, F_RELEASE, "u32", 0), (row, F_QTYWORD, "u32", qty_word),
            (row, F_COST, "u8", 4), (row, F_ICON, "u32", _u32(-1)), (row, F_NAMEMSG, "u32", _u32(-1)),
            (row, F_TITLEMSG, "u32", PAGES[kind][2]), (row, F_SORT, "u32", ARMORY_ROWS.index(row) + 1),
            (row, F_CATEGORY, "u32", 3020)]


def plan(entries: List[Tuple[str, int]], written: Dict[int, object], rental=None) -> Tuple[Dict[int, object], List[Write]]:
    """written: row -> entry currently in memory (None = hidden; missing = untouched since the game started).
    Returns (new written map, writes needed)."""
    want: Dict[int, object] = {row: None for row in ARMORY_ROWS}
    for kind, rows in PAGE_ROWS.items():  # each category fills its own page's rows, in order
        for row, entry in zip(rows, [e for e in entries if e[0] == kind]):
            want[row] = entry
    writes: List[Write] = []
    for row, entry in want.items():
        if row not in written or written[row] != entry:
            writes += row_writes(row, entry, rental)
    return want, writes
