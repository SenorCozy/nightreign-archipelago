"""Armory (option `armory`): unlock weapons, talismans and items through the multiworld, then pick a starting
loadout per Nightfarer on the Armory page (http://127.0.0.1:38302/armory). The client writes the loadout into that
Nightfarer's CharaInitParam starting-kit rows, so the next expedition starts with it.

Used by the world (item names / IDs, no client imports) and by the client (Armory class, called from the map page
server thread, so state changes are guarded by a lock and persisted in the per-seed state file).

- Unlocked entries = received "Armory: <name>" items.
- Slots, armory_slot_mode "total": armory_starting_slots + received "Armory Slot" items, shared by every filled
  loadout slot (a weapon, a talisman, an item stack). "per_category" (user design 2026-11-22: e.g. 1 weapon,
  1 talisman, 1 item per expedition): a limit per kind (armory_category_slots); received "Armory Slot" items raise
  them in turn: weapon, talisman, item, weapon, ... Each Nightfarer has their own loadout with the same limits.
- Taking an entry when its kind is full SWAPS it for the first entry of that kind already in the loadout; taking an
  equipped entry again puts it back.
- Item stacks carry the game's per-slot maximum (2 pots, 8 throwing daggers, 1 Wending Grace...).
"""
from __future__ import annotations

import threading
from typing import Callable, Dict, List, Optional, Tuple

from .armory_data import ARMORY_GOODS, ARMORY_TALISMANS, ARMORY_WEAPONS, KIT_FIELDS, VANILLA_KITS

PREFIX = "Armory: "
SLOT_ITEM = "Armory Slot"
RARITY_NAMES = ("Normal / White", "Rare / Blue", "Epic / Purple", "Legendary / Gold")

# Item IDs come from the game IDs, so regenerating the table after a patch never moves existing IDs.
# (BASE_ID + these offsets; the sequential items sit far below 0x100000.)
ID_OFFSET = {"weapon": 0x100000, "goods": 0x110000, "talisman": 0x120000}

# Loadout slots shown on the page: key -> (CharaInitParam field, kind, label)
SLOTS: List[Tuple[str, str, str, str]] = (
    [("R1", "equip_Wep_Right_1", "weapon", "Right hand 1 (replaces the signature weapon)"),
     ("R2", "equip_Wep_Right_2", "weapon", "Right hand 2"),
     ("R3", "equip_Wep_Right_3", "weapon", "Right hand 3"),
     ("L1", "equip_Wep_Left_1", "weapon", "Left hand 1"),
     ("L2", "equip_Wep_Left_2", "weapon", "Left hand 2"),
     ("L3", "equip_Wep_Left_3", "weapon", "Left hand 3"),
     ("T1", "equip_Accessory01", "talisman", "Talisman 1"),
     ("T2", "equip_Accessory02", "talisman", "Talisman 2")]
    + [(f"I{i}", f"item_{i:02d}", "goods", f"Item {i}") for i in range(1, 11)])
SLOT_BY_KEY = {s[0]: s for s in SLOTS}
HAND_FIELDS = tuple(field for _, field, kind, _ in SLOTS if kind == "weapon")
CATEGORY_ORDER = ("weapon", "talisman", "goods")  # per_category: "Armory Slot" items raise these in turn
KIND_WORD = {"weapon": "weapon", "talisman": "talisman", "goods": "item"}


def _entries() -> Dict[str, Tuple[str, int]]:
    out: Dict[str, Tuple[str, int]] = {}
    for kind, table in (("weapon", ARMORY_WEAPONS), ("goods", ARMORY_GOODS), ("talisman", ARMORY_TALISMANS)):
        for gid, row in sorted(table.items()):
            name = PREFIX + row[0]
            if name in out:  # same display name in two categories (or two weapons): keep both, distinguishable
                name = f"{name} ({kind} {gid})"
            out[name] = (kind, gid)
    return out


ENTRIES: Dict[str, Tuple[str, int]] = _entries()  # item name -> (kind, game id)
BY_GAME_ID: Dict[Tuple[str, int], str] = {v: k for k, v in ENTRIES.items()}


def item_id(base_id: int, name: str) -> int:
    kind, gid = ENTRIES[name]
    return base_id + ID_OFFSET[kind] + (gid // 10000 if kind == "weapon" else gid)


def weapon_entries(max_rarity: int = 3) -> List[str]:
    return [n for n, (k, g) in ENTRIES.items() if k == "weapon" and ARMORY_WEAPONS[g][2] <= max_rarity]


def kind_entries(kind: str) -> List[str]:
    return [n for n, (k, _g) in ENTRIES.items() if k == kind]


def stack(gid: int) -> int:
    return ARMORY_GOODS.get(gid, ("", 1))[1]


async def stock_kit_profile(read_words):
    """Check the same three unmodified regulation words as check_data_profile before using vanilla donor IDs."""
    for name, row, offset, expected in (("LotResultPlayAreaParam", 0, 0x10, 318509889),
                                        ("EquipParamWeapon", 24040000, 0xEC, 16455680),
                                        ("CharaInitParam", 50730, 0x1C, 5037000)):
        words = await read_words(name, row, (offset,))
        if words is None:
            return None  # tables are still loading
        if words[offset] != expected:
            return False
    return True


async def read_hands(read_words, rows):
    """The AP client may have restarted while the game kept its old kit. Read actual signed hand IDs."""
    found = {}
    offsets = [KIT_FIELDS[f][0] for f in HAND_FIELDS]
    for row in sorted(rows):
        words = await read_words("CharaInitParam", row, offsets)
        if words is None:
            return None
        for field, off in zip(HAND_FIELDS, offsets):
            word = words[off]
            found[row, field] = word - (1 << 32) if word >= (1 << 31) else word
    return found


def desired_rows(rows: List[int], loadout: Dict[str, int], main_hand: bool,
                 seed_weapon: Optional[int], donor_hands: Optional[Dict[str, int]] = None) -> Dict[Tuple[int, str], int]:
    """Every managed field of the given garb rows -> the value it should hold for this loadout.
    An allowed Armory pick overrides the donor's hand. With no donor R1 uses the seed weapon,
    then its original garb value. Consumables and identity always belong to the base hero."""
    out: Dict[Tuple[int, str], int] = {}
    for row in rows:
        van = VANILLA_KITS.get(row)
        if van is None:
            continue
        for key, field, kind, _label in SLOTS:
            pick = loadout.get(key)
            if key == "R1" and not main_hand:
                pick = None
            if pick:
                out[(row, field)] = pick
            elif donor_hands is not None and kind == "weapon":
                out[(row, field)] = donor_hands[field]
            elif key == "R1" and seed_weapon:
                out[(row, field)] = seed_weapon
            else:
                out[(row, field)] = van[field]
            if kind == "goods":
                num = field.replace("item_", "itemNum_")
                out[(row, num)] = stack(pick) if pick else van[num]
    return out


def goods_hint(written, loadouts: Dict[int, Dict[str, int]], hero_names: Dict[int, str]) -> Optional[str]:
    """Live 2026-11-27 (0.0.117, Executor): a talisman picked in the Hold reached the expedition, Spark Aromatic did
    not. The game packs CharaInitParam goods (item_XX / itemNum_XX) when the Roundtable Hold loads
    (Reset_forEnterLobby, Astra 24), while equipment is read again at departure. So goods written while the Hold is
    already loaded wait for the next Hold load. `written` = the (row, field) pairs just written. Returns the
    player hint when a goods slot changed and some loadout still holds goods, else None."""
    if not any(field.startswith("item") for _row, field in written):
        return None
    picks = []
    for hero, lo in sorted(loadouts.items()):
        for key, _f, kind, _l in SLOTS:
            gid = lo.get(key)
            if kind == "goods" and gid:
                picks.append(f"{ARMORY_GOODS.get(gid, (f'item {gid}',))[0]} ({hero_names.get(hero, hero)})")
    if not picks:
        return None
    return (f"Armory: items ({', '.join(picks)}) are packed when the Roundtable Hold loads, so they join the "
            "expedition after the next Hold load: return from an expedition, or quit to the title screen and "
            "Continue, before departing. Weapons and talismans apply on departure.")


# Armory goods delivery (live 2026-11-28, .117/.118): the CharaInitParam goods slots never reach the expedition
# (departure wipes the pouch goods and re-grants only equipment), so the client gives each picked item itself once
# the expedition has loaded, through the DLL's /give_goods (the native kit reader's add function).
GIVE_SETTLE_MS = 8000   # time in the run before giving: the departure reset is over by then
GIVE_VERIFY_S = 5.0     # re-read the pouch this long after a give; one re-give if none of it stayed


def goods_wanted(loadout: Dict[str, int]) -> Dict[int, int]:
    """goods id -> quantity the kit should have carried (one stack; the same item in two slots counts once)."""
    out: Dict[int, int] = {}
    for key, _f, kind, _l in SLOTS:
        gid = loadout.get(key)
        if kind == "goods" and gid:
            out[gid] = stack(gid)
    return out


def give_op(seed: str, expedition: str, hero: int, gid: int, attempt: int = 0) -> str:
    """Op id for one give: the same (seed, game session + expedition, hero, item, attempt) always maps to the same
    id, so a retry after a lost reply or a client restart cannot add twice (the DLL answers a known op from memory)."""
    import hashlib
    h = hashlib.sha1(f"{seed}|{expedition}".encode("utf-8")).hexdigest()[:10]
    return f"ag-{h}-{hero}-{gid}" + (f".r{attempt}" if attempt else "")


def goods_name(gid: int) -> str:
    return ARMORY_GOODS.get(gid, (f"item {gid}",))[0]


class Armory:
    def __init__(self, received_names: Callable[[], List[str]], slot_data: Callable[[], dict],
                 load_state: Callable[[], dict], save_state: Callable[[dict], None],
                 heroes: Callable[[], List[Tuple[int, str]]], load_journal: Optional[Callable[[], dict]] = None,
                 save_journal: Optional[Callable[[dict], None]] = None,
                 in_hold: Optional[Callable[[], bool]] = None):
        self.received_names = received_names  # every received item name, with repeats
        self.slot_data = slot_data
        self.load_state = load_state
        self.save_state = save_state
        self.heroes = heroes                  # [(hero row 1..10, name)] the player has unlocked
        self.in_hold = in_hold
        # Own file (armory lab, 2026-11-25): the client's sync loop loads the whole state file, awaits the game and
        # saves its older copy, which would undo a loadout picked on the page meanwhile.
        self.load_journal, self.save_journal = load_journal, save_journal
        self.lock = threading.RLock()
        self.version = 0                      # bumped on every saved change (the client re-applies)

    def journal(self) -> dict:
        """The loadouts. A separate journal copies them from the old shared state file on first use."""
        if self.load_journal is None:
            return self.load_state()
        with self.lock:
            j = self.load_journal()
            if not j.get("migrated"):
                main = self.load_state()
                j = {**({"armory_loadout": main["armory_loadout"]} if "armory_loadout" in main else {}), **j,
                     "migrated": True}
                self.save_journal(j)
            return j

    def commit(self, j: dict) -> None:
        (self.save_journal or self.save_state)(j)

    def enabled(self) -> bool:
        return bool((self.slot_data() or {}).get("armory"))

    def main_hand(self) -> bool:
        return bool((self.slot_data() or {}).get("armory_main_hand"))

    def paid(self) -> bool:
        return bool((self.slot_data() or {}).get("armory_equip_prices"))

    def rental_flag(self, kind, gid):
        return self.slot_data()["armory_rental_flags"][f"{kind}/{gid}"]

    def equip_price(self, kind, gid):
        if not self.paid() or kind not in self.slot_data().get("armory_priced_kinds", ("weapon", "goods", "talisman")):
            return 0
        table = {"weapon": ARMORY_WEAPONS, "talisman": ARMORY_TALISMANS, "goods": ARMORY_GOODS}[kind]
        tier = ("normal", "rare", "epic", "legendary")[table[gid][-1]]
        return self.slot_data()["armory_equip_prices"][tier]

    def unlocked(self) -> Dict[str, List[int]]:
        names = set(self.received_names())
        bundles = (self.slot_data() or {}).get("armory_bundles", {})
        for bundle in names.intersection(bundles):
            names.update(bundles[bundle])
        out: Dict[str, List[int]] = {"weapon": [], "goods": [], "talisman": []}
        for n in names:
            if n in ENTRIES:
                kind, gid = ENTRIES[n]
                out[kind].append(gid)
        for v in out.values():
            v.sort()
        return out

    def per_category(self) -> bool:
        return (self.slot_data() or {}).get("armory_slot_mode") == "per_category"

    def caps(self) -> Dict[str, int]:
        """per_category: kind -> how many entries of that kind a loadout may hold."""
        sd = self.slot_data() or {}
        base = sd.get("armory_category_slots") or {}
        out = {k: int(base.get(k, 1)) for k in CATEGORY_ORDER}
        for i in range(sum(1 for n in self.received_names() if n == SLOT_ITEM)):
            out[CATEGORY_ORDER[i % 3]] += 1
        return out

    def slots_total(self) -> int:
        if self.per_category():
            return sum(self.caps().values())
        start = int((self.slot_data() or {}).get("armory_starting_slots", 0))
        return start + sum(1 for n in self.received_names() if n == SLOT_ITEM)

    def count_text(self, lo: Dict[str, int], kind: str) -> str:
        """'1/1 weapon' (per_category) or '3/4 Armory slots' (total), for messages and page titles."""
        if self.per_category():
            n = sum(1 for k in lo if SLOT_BY_KEY[k][2] == kind)
            return f"{n}/{self.caps()[kind]} {KIND_WORD[kind]}"
        return f"{len(lo)}/{self.slots_total()} Armory slots"

    def _full(self, lo: Dict[str, int], kind: str) -> bool:
        if self.per_category():
            return sum(1 for k in lo if SLOT_BY_KEY[k][2] == kind) >= self.caps()[kind]
        return len(lo) >= self.slots_total()

    def loadouts(self, st: Optional[dict] = None) -> Dict[int, Dict[str, int]]:
        st = self.journal() if st is None else st
        raw = st.get("armory_loadout", {})
        return {int(h): {k: int(v) for k, v in lo.items() if v} for h, lo in raw.items()}

    def snapshot(self) -> dict:
        unl = self.unlocked()
        rentals = set(self.journal().get("armory_rentals", ())) if self.paid() else set()
        label = {"weapon": lambda g: f"{ARMORY_WEAPONS[g][0]} ({RARITY_NAMES[min(ARMORY_WEAPONS[g][2], 3)]})",
                 "goods": lambda g: ARMORY_GOODS[g][0] + (f" ×{stack(g)}" if stack(g) > 1 else ""),
                 "talisman": lambda g: ARMORY_TALISMANS[g][0]}
        return {
            "enabled": self.enabled(),
            "slots": self.slots_total(),
            "caps": self.caps() if self.per_category() else None,
            "main_hand": self.main_hand(),
            "heroes": [[h, n] for h, n in self.heroes()],
            "slot_defs": [[k, kind, lab] for k, _f, kind, lab in SLOTS if k != "R1" or self.main_hand()],
            "paid": self.paid(),
            "unlocked": {kind: [[g, label[kind](g)] for g in gids] for kind, gids in unl.items()},
            "rentals": {f"{kind}/{g}": [self.equip_price(kind, g), self.rental_flag(kind, g) in rentals]
                        for kind, gids in unl.items() for g in gids} if self.paid() else {},
            "loadouts": {str(h): lo for h, lo in self.loadouts().items()},
        }

    def validate(self, hero: int, loadout: Dict[str, int]) -> Optional[str]:
        if not self.enabled():
            return "The Armory isn't enabled for this seed (armory)."
        if hero not in {h for h, _n in self.heroes()}:
            return "That Nightfarer isn't unlocked."
        unl = self.unlocked()
        picks = {k: v for k, v in loadout.items() if v}
        for key, gid in picks.items():
            if key not in SLOT_BY_KEY:
                return f"Unknown slot {key}."
            if key == "R1" and not self.main_hand():
                return "This seed doesn't allow replacing the signature weapon (armory_main_hand)."
            kind = SLOT_BY_KEY[key][2]
            if gid not in unl[kind]:
                return f"{SLOT_BY_KEY[key][3]}: that {kind} isn't unlocked."
        if self.per_category():
            caps = self.caps()
            for kind in CATEGORY_ORDER:
                n = sum(1 for k in picks if SLOT_BY_KEY[k][2] == kind)
                if n > caps[kind]:
                    return f"{n} {KIND_WORD[kind]} entries picked but only {caps[kind]} allowed."
        elif len(picks) > self.slots_total():
            return f"{len(picks)} slots filled but only {self.slots_total()} Armory slots unlocked."
        return None

    def save(self, hero: int, loadout: Dict[str, int], *, purchase=None) -> dict:
        with self.lock:
            err = self.validate(hero, loadout)
            if err:
                return {"ok": False, "error": err}
            st = self.journal()
            if self.paid():
                if st.get("armory_restock") or purchase is None and self.in_hold and not self.in_hold():
                    return {"ok": False, "error": "Arrange rentals in the Roundtable Hold after the Armory restocks."}
                rented = set(st.get("armory_rentals", []))
                if purchase is not None:
                    rented.add(purchase)
                used = set()
                for key, gid in loadout.items():
                    if not gid:
                        continue
                    kind = SLOT_BY_KEY[key][2]
                    if not self.equip_price(kind, gid):
                        continue
                    flag = self.rental_flag(kind, gid)
                    if flag not in rented:
                        return {"ok": False, "error": "Rent this item at the Armory in the Hold first."}
                    if flag in used:
                        return {"ok": False, "error": "Each rental covers one copy per loadout."}
                    used.add(flag)
                st["armory_rentals"] = sorted(rented)
            st.setdefault("armory_loadout", {})[str(hero)] = {k: v for k, v in loadout.items() if v}
            self.commit(st)
            self.version += 1
            return {"ok": True}

    def toggle(self, hero: int, kind: str, gid: int, *, purchase=None) -> Tuple[bool, str]:
        """In-game Armory pick (talk menu): take an entry out of this Nightfarer's loadout if it's in, else put it in
        the first free slot of its kind (weapons: R2, R3, L1-L3, then R1 if armory_main_hand). Returns (changed,
        message for the player)."""
        names = {"weapon": ARMORY_WEAPONS, "goods": ARMORY_GOODS, "talisman": ARMORY_TALISMANS}
        label = names[kind][gid][0] if gid in names.get(kind, {}) else f"{kind} {gid}"
        who = next((n for h, n in self.heroes() if h == hero), None)
        if who is None:
            return False, f"Armory: that Nightfarer isn't unlocked, {label} not equipped."
        lo = dict(self.effective().get(hero, {}))
        held = [k for k, v in lo.items() if v == gid and SLOT_BY_KEY[k][2] == kind]
        if held:
            if purchase is not None:
                r = self.save(hero, lo, purchase=purchase)
                return bool(r.get("ok")), f"Armory: {label} already equipped."
            for k in held:
                del lo[k]
            r = self.save(hero, lo)
            return bool(r.get("ok")), (f"Armory: {label} put back ({who}: {self.count_text(lo, kind)}). "
                                       "Applies to your next expedition."
                                       if r.get("ok") else f"Armory: {r.get('error')}")
        if gid not in self.unlocked().get(kind, []):
            return False, f"Armory: {label} isn't unlocked."
        order = [k for k, _f, kd, _l in SLOTS if kd == kind and k != "R1"]
        if kind == "weapon" and self.main_hand():
            order.append("R1")
        swapped = None
        free = next((k for k in order if k not in lo), None)
        if self._full(lo, kind) or free is None:
            # swap for the first entry of the same kind (user request 2026-11-22: "swap it out"); also when the
            # Armory budget still has room but every equipment slot of this kind is taken (Astra's review)
            same = next((k for k in order if k in lo), None)
            if same is None and self.per_category() and self.caps().get(kind, 0) <= 0:
                return False, f"Armory: {who} can't take any {KIND_WORD.get(kind, kind)} ({self.count_text(lo, kind)})."
            if same is None:
                # Wording (live 2026-11-22): "slots" read as equipment slots; these are the seed's Armory unlocks.
                return False, (f"Armory: all {self.slots_total()} Armory slots are in use for {who} (unlocks from "
                               "the multiworld, not equipment slots: each \"Armory Slot\" item adds one). Take an "
                               "equipped entry again to put it back.")
            swapped = names[kind].get(lo[same], (f"{kind} {lo[same]}",))[0]
            free = same
        lo[free] = gid
        r = self.save(hero, lo, purchase=purchase)
        if not r.get("ok"):
            return False, f"Armory: {r.get('error')}"
        if swapped:
            return True, (f"Armory: {label} swapped in for {swapped} ({who}, {SLOT_BY_KEY[free][3]}). "
                          "Applies to your next expedition.")
        return True, (f"Armory: {label} added to {who}'s loadout ({SLOT_BY_KEY[free][3]}; "
                      f"{self.count_text(lo, kind)}). Applies to your next expedition.")

    def clear_all(self) -> bool:
        """armory_loadout_reset: forget every Nightfarer's loadout (after an expedition). True if anything cleared."""
        with self.lock:
            st = self.journal()
            if not st.get("armory_loadout"):
                return False
            st["armory_loadout"] = {}
            self.commit(st)
            self.version += 1
            return True

    def accept_rental(self, hero, kind, gid):
        """The game debited the displayed Murk and saved this item's unique stock bit. Record it exactly once."""
        with self.lock:
            flag = self.rental_flag(kind, gid)
            st = self.journal()
            if flag in st.get("armory_rentals", []):
                return None
            ok, message = self.toggle(hero, kind, gid, purchase=flag)
            if not ok:
                # A full loadout can still reserve gear. The browser can exchange slots without spending twice.
                st.setdefault("armory_rentals", []).append(flag)
                self.commit(st)
                message += " Reserved for this expedition. Arrange your slots on the Armory page."
            return message

    def rental_transition(self, in_field, in_hold, total):
        """Persist departure and compare native expedition totals in case the companion missed the whole run."""
        with self.lock:
            st = self.journal()
            if in_field and not st.get("armory_departed"):
                st["armory_departed"] = True
                self.commit(st)
            if in_hold and total is not None:
                previous = st.get("armory_expeditions")
                if st.pop("armory_departed", False) or previous is not None and total > previous:
                    st.update(armory_loadout={}, armory_rentals=[], armory_restock=True)
                    self.version += 1
                if previous != total or st.get("armory_restock"):
                    st["armory_expeditions"] = total
                    self.commit(st)
            return bool(st.get("armory_restock"))

    def finish_restock(self):
        with self.lock:
            st = self.journal()
            st.pop("armory_restock", None)
            self.commit(st)

    def effective(self) -> Dict[int, Dict[str, int]]:
        """Loadouts trimmed to what is still valid (e.g. a seed reloaded with fewer items): picks that aren't
        unlocked are dropped, and extra picks past the slot budget are dropped in slot order."""
        unl, total = self.unlocked(), self.slots_total()
        caps = self.caps() if self.per_category() else None
        out = {}
        st = self.journal()
        rented = set(st.get("armory_rentals", []))
        for hero, lo in self.loadouts(st).items():
            kept = {}
            copies = set()
            for key, _f, kind, _l in SLOTS:
                gid = lo.get(key)
                if not (gid and gid in unl[kind] and (key != "R1" or self.main_hand())):
                    continue
                if self.equip_price(kind, gid):
                    flag = self.rental_flag(kind, gid)
                    if flag not in rented or flag in copies:
                        continue
                    copies.add(flag)
                if caps is not None:
                    if sum(1 for k in kept if SLOT_BY_KEY[k][2] == kind) < caps[kind]:
                        kept[key] = gid
                elif len(kept) < total:
                    kept[key] = gid
            out[hero] = kept
        return out
