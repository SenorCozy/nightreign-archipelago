"""Archipelago items for sale in the game's own shops (merchant_ap_items / bazaar_ap_items, world 0.0.49).

No game files change. While the game runs, the client:
1. borrows a vanilla ShopLineupParam row that is hidden this run (a per-variant row whose release flag is off, a
   progress-gated Bazaar row, or a bought-out limited row) and rewrites it to sell placeholder goods 60-68 with the
   slot's own stock flag and price;
2. renames that placeholder in memory (GoodsName / GoodsInfo / GoodsCaption via the DLL's /text) to the AP item and
   who it's for, e.g. "Master Ball for Bob";
3. restores the vanilla row once the slot is checked or the row is needed again.
Buying the item sets the stock flag, which is the location's flag, so the normal check loop sends it.

This module is pure planning (testable offline); the client feeds it flag values and sends the writes.
"""
from __future__ import annotations

import random

from typing import Dict, Iterable, List, Optional, Set, Tuple

from .shop_slots_data import SHOP_ROWS
from .merchant_data import FIXED_STOCK_ICONS, MERCHANT_ROWS
from .merchant_badges import STOCK_ART, VARIANT

# FMG signatures (group count, string count), engus 1.03 data. ids 60-69 have empty slots in all three.
GOODS_NAME = (98, 2773)
GOODS_INFO = (98, 2769)
GOODS_CAPTION = (79, 2343)
PLACEHOLDER_ICON = 680  # EquipParamGoods iconId for the placeholders (Wending Grace's golden icon)
# Our own icon (tools/icons: MENU_Knowledge_30000 added to the menu icon archives in the talk-menu package). Used only
# when that package with its menu/ archives was launched; otherwise the game would show a missing texture.
AP_ICON = 30000
# One icon per AP item classification (tools/icons/build_icon_mod.ps1): gold / blue / grey / red compass.
# Shops that share placeholder goods (only 60-69 are blank rows): whose names the goods carry depends on where the
# player is. "hold" = Roundtable Hold (map m10_/m11_), "field" = an expedition.
NAME_CONTEXT = {"bazaar": "hold", "wandering": "field"}


def name_context(area: str) -> str:
    """'hold' / 'field' from /player's map id, '' when unknown (no character loaded)."""
    if not area:
        return ""
    return "hold" if area.startswith(("m10_", "m11_")) else "field"


# Live 2026-11-23: appended ids (30000-30003) draw the game's generic "unknown" swirl, but repainting an EXISTING sprite
# works (Wending Grace probe). Astra task 19: four vanilla icon ids no Nightreign item / menu uses, repainted with our
# class art in the talk-menu package's menu archives (gamedata/ap_icon_classes_v2).
AP_ICONS = {"progression": 6032, "useful": 6054, "filler": 6057, "trap": 6058}


def classification(flags: int) -> str:
    return "progression" if flags & 1 else "useful" if flags & 2 else "trap" if flags & 4 else "filler"
GOODS_ICON_OFF = 48     # EquipParamGoods.iconId (u16)

# ShopLineupParam byte offsets (64-byte rows)
F_EQUIP, F_VALUE, F_MTRL, F_STOCK, F_RELEASE, F_QTYWORD, F_COST, F_ICON, F_NAMEMSG, F_TITLEMSG = \
    4, 8, 12, 16, 20, 24, 28, 40, 44, 48

AP_PAGE_BLOCK = 600000  # the talk mod's "Archipelago Shop" page (OpenJarShop 600000-600999)

Write = Tuple[int, int, str, int]  # (row, offset, "u32" | "u8", value)


def _u32(v: int) -> int:
    return v & 0xFFFFFFFF


# Ordinary check metadata includes all stock variants and the castle / field mirrors.
ORDINARY_ICONS = {row: (data[4], data[10]) for row, data in SHOP_ROWS.items()
                  if data[0] in (1000, 1500, 2000, 3000, 3500) and data[4] in MERCHANT_ROWS}
ORDINARY_ICONS.update(FIXED_STOCK_ICONS)


def ordinary_icon_targets(flag_loc, done, borrowed, level, assets):
    if not assets or level not in ("check", "full"):
        return {}
    targets = {}
    for row, (flag, _) in ORDINARY_ICONS.items():
        loc = flag_loc.get(flag)
        if loc is None or loc in done or row in borrowed:
            continue
        if flag in STOCK_ART:
            targets[row] = VARIANT[STOCK_ART[flag]]
    return targets


def vanilla_writes(row: int) -> List[Write]:
    _block, equip, value, mtrl, stock, release, qty, unk1, etype, cost, icon, name_msg, title_msg = SHOP_ROWS[row]
    if _block == AP_PAGE_BLOCK:
        # Elden Ring leftovers: "vanilla" for our page means hidden (live 2026-11-22: they showed up as weapons
        # priced in an unknown currency). 6000 = "Flag to always be OFF".
        return [(row, F_RELEASE, "u32", 6000)]
    qty_word = (qty & 0xFFFF) | ((unk1 & 0xFF) << 16) | ((etype & 0xFF) << 24)
    return [(row, F_EQUIP, "u32", _u32(equip)), (row, F_VALUE, "u32", _u32(value)), (row, F_MTRL, "u32", _u32(mtrl)),
            (row, F_STOCK, "u32", _u32(stock)), (row, F_RELEASE, "u32", _u32(release)),
            (row, F_QTYWORD, "u32", _u32(qty_word)), (row, F_COST, "u8", cost & 0xFF),
            (row, F_ICON, "u32", _u32(icon)), (row, F_NAMEMSG, "u32", _u32(name_msg)),
            (row, F_TITLEMSG, "u32", _u32(title_msg))]


def ap_writes(row: int, goods: int, price: int, flag: int, murk: bool) -> List[Write]:
    qty_word = 1 | (0 << 16) | (3 << 24)  # sellQuantity 1, unknown_1 0, equipType 3 (goods)
    return [(row, F_EQUIP, "u32", goods), (row, F_VALUE, "u32", price), (row, F_MTRL, "u32", _u32(-1)),
            (row, F_STOCK, "u32", flag), (row, F_RELEASE, "u32", 0), (row, F_QTYWORD, "u32", qty_word),
            (row, F_COST, "u8", 4 if murk else 0), (row, F_ICON, "u32", _u32(-1)),
            (row, F_NAMEMSG, "u32", _u32(-1)),
            # our own page gets the "Archipelago Shop" title (CL_MenuText 2013, written by the client)
            (row, F_TITLEMSG, "u32", 2013 if SHOP_ROWS[row][0] == AP_PAGE_BLOCK else _u32(-1))]


# While flag 7800 is on the castle / Wandering Merchant talk scripts open a copy of their list 500 rows higher
# (3500 / 1500; same rows, same stock flags). Every AP row is written to its twin too, so the item shows in either.
MIRROR = {3000: 500, 1000: 500}


def twin(row: int) -> Optional[int]:
    off = MIRROR.get(SHOP_ROWS[row][0]) if row in SHOP_ROWS else None
    return row + off if off and row + off in SHOP_ROWS else None


def rows_for(block: int) -> List[int]:
    return sorted(r for r, v in SHOP_ROWS.items() if v[0] == block)


def watched_flags(blocks: Iterable[int]) -> Set[int]:
    """Flags whose values decide which rows are free (release + stock flags of the candidate rows)."""
    out: Set[int] = set()
    for r, v in SHOP_ROWS.items():
        if v[0] in blocks:
            out.update(f for f in (v[4], v[5]) if f)
    return out


def is_free(row: int, on: Set[int]) -> bool:
    """Hidden this run (release flag off) or used up (limited, bought out). Judged on the ORIGINAL row."""
    block, _e, _v, _m, stock, release, qty = SHOP_ROWS[row][:7]
    if block == AP_PAGE_BLOCK:  # leftover rows only our talk menu opens
        return True
    if release and release not in on:
        return True
    return bool(stock) and qty == 1 and stock in on


def plan(block: int, slots: Dict[int, int], assigned: Dict[int, int], on: Set[int]
         ) -> Tuple[Dict[int, int], List[int], List[int], bool]:
    """slots: open slot index -> stock flag. assigned: slot -> row (previous plan). Returns (new assignment,
    rows to restore to vanilla, rows to (re)write as AP, whether a visible vanilla row was displaced). Keeps a slot on its row while that row stays free; a
    slot that loses its row (or a new slot) takes the lowest free row; with no free row left it displaces the
    highest vanilla row (logged by the caller), so a slot that may hold progression is never unbuyable."""
    rows = rows_for(block)
    new: Dict[int, int] = {}
    for k in sorted(slots):
        r = assigned.get(k)
        if r is not None and r in SHOP_ROWS and is_free(r, on):
            new[k] = r
    taken = set(new.values())
    displaced = False
    for k in sorted(slots):
        if k in new:
            continue
        free = [r for r in rows if r not in taken and is_free(r, on)]
        pick = free[0] if free else next((r for r in reversed(rows) if r not in taken), None)
        displaced |= not free and pick is not None
        if pick is not None:
            new[k] = pick
            taken.add(pick)
    old_rows = set(assigned.values())
    restore = sorted(old_rows - set(new.values()))
    write = sorted(r for k, r in new.items() if assigned.get(k) != r)
    return new, restore, write, displaced


def deal_merchants(config, seed, slot, run, available):
    """Deal from one shuffled deck. With fewer remaining checks, different stores can share a listing."""
    rng = random.Random(f"{seed}/{slot}/merchant/{run}")
    deck = sorted(set(config["flags"]) & set(available))
    rng.shuffle(deck)
    deals = {}
    for shop in config["shops"]:
        count = rng.randint(2, 3) if config["offers"] == 4 else config["offers"]
        take = min(len(deck), count)
        deals[shop] = deck[:take]
        deck = deck[take:] + deck[:take]
    return deals


def shop_configs(slot_data, deals):
    return {shop: dict(cfg, flags=deals.get(shop, cfg["flags"]))
            for shop, cfg in (slot_data.get("shop_ap") or {}).items()}


def open_slots(cfg: dict, received: int) -> Set[int]:
    """bazaar_stock_listings (0.0.92): slot indices for sale now. The last cfg["hidden"] slots open one per received
    stock item, in order; extra copies open nothing. Old slot data has no "hidden" key: every slot is open."""
    n = len(cfg.get("flags") or [])
    first = n - min(int(cfg.get("hidden") or 0), n)
    return set(range(min(n, first + max(0, received))))


def stock_received(cfg: dict, item_ids: Iterable[int]) -> int:
    """How many stock items (cfg["stock_item"]) are among the received item ids."""
    sid = cfg.get("stock_item")
    return sum(1 for i in item_ids if i == sid) if sid is not None else 0


def labels(item: Optional[str], player: Optional[str], game: Optional[str], flags: int) -> Tuple[str, str, str]:
    """(name, short info, caption) for a slot. flags: AP item classification bits (1 progression, 2 useful, 4 trap)."""
    if not item:
        return ("Archipelago Item", "An item from the multiworld.",
                "An item from the Archipelago multiworld.\nBuy it to send the check.")
    kind = "Progression" if flags & 1 else "Useful" if flags & 2 else "Trap" if flags & 4 else "Filler"
    name = f"{item} for {player}" if player else item
    info = f"{kind} item for {player}" + (f" ({game})" if game else "") + "."
    caption = (f"Archipelago item: {item}\nFor: {player}" + (f" ({game})" if game else "") +
               f"\nClassification: {kind}\n\nBuying it sends the check.")
    return name, info, caption
