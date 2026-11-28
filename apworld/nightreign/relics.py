"""Relic builder (relic_mode: relic_builder). Runs inside the AP client; the map page server calls it from its own
thread, so state changes are guarded by a lock and persisted in the per-seed state file.

- Unlocked effect groups = received "Relic Effects: <group>" items.
- Builds available = received "Relic Build" items + builds bought with Murk - builds used.
- Rules mode uses the shell's weighted tables and compatibility groups. Free mode uses unlocked effects
  across shells. Super Free makes the full catalog available. Buying calls /murk?spend=N.
- Deep of Night curses belong to effects: the 49 CURSE_BEARING effects (table 2000000) carry one, nothing else does.
  The page offers one Deep relic per colour; the craft picks the game's Deep shell from the colour, the number of
  effects, the number of curses and the DLC (DEEP_SHELLS). Rules: a bearing effect needs a curse. Free: optional.
  Super Free: any curse anywhere.
"""
from __future__ import annotations

import json
import threading
from typing import Callable, Dict, List, Optional

from itertools import permutations

from .relic_data import RELIC_EFFECTS, RELIC_GROUPS
from .relic_builder_data import (CURSE_BEARING, CURSE_TABLE, CURSES, DEEP_SHELLS, DEEP_SLOTS, EFFECT_KEYS,
                                 NO_SELF_STACK, SHELLS, TABLES)

COLOURS = ["Burning", "Drizzly", "Luminous", "Tranquil"]
RELIC_SHELLS = {name: v[0] for name, v in SHELLS.items()}  # name -> shell id (older code / tests)
# The page's 8 relics: the 4 standard Grand shells and one Deep relic per colour (its shell is resolved at craft time).
PAGE_SHELLS = COLOURS + ["Deep " + c for c in COLOURS]
# Older pages sent "Deep Burning (2 curses)": accepted, the count is ignored (the effects decide).
SHELL_ALIASES = {name: ("Deep " + COLOURS[v[1]] if v[2] else name) for name, v in SHELLS.items()}
SHELL_ALIASES.update({name: name for name in PAGE_SHELLS})


def deep_pool(dlc: bool) -> List[int]:
    """Every positive a Deep relic can roll: the curse-bearing table plus the ordinary one (2200000 with the DLC)."""
    w = 2 if dlc else 1
    return sorted({r[0] for t in (2000000, 2200000 if dlc else 2100000) for r in TABLES[t] if r[w] > 0})


def rules_groups(dlc: bool) -> List[str]:
    """Effect groups with at least one effect the rules-mode builder can roll (standard Grand + Deep tables)."""
    w = 2 if dlc else 1
    pool = {r[0] for name in COLOURS for pt, _ct in SHELLS[name][3] for r in TABLES[pt] if r[w] > 0}
    pool.update(deep_pool(dlc))
    return [g for g in RELIC_GROUPS if any(e in pool for e, (_l, eg, _c) in RELIC_EFFECTS.items() if eg == g)]


def resolve_deep_shell(colour: int, n: int, k: int, dlc: bool) -> int:
    """The game's Deep scene shell for n effects (1-3) of which k carry a curse."""
    return DEEP_SHELLS[(colour, max(1, min(3, n)), max(0, min(k, max(1, min(3, n)))), bool(dlc))]


def rules_error(shell, pairs: List[tuple], dlc: bool) -> Optional[str]:
    """relic_mode relic_builder_rules: could the game roll this relic? Port of Astra's reference validator
    (tools/relic_loadout_rules.py relic_error): pairs = 3 (positive, curse) tuples in roll order (None = empty);
    every slot the game would fill is filled, each positive comes from a slot table with positive weight, Deep cursed
    slots carry a curse from their curse table, no two effects share a compatibility group.
    shell = a SHELLS name or a DEEP_SLOTS shell id."""
    if isinstance(shell, int):
        deep, slots = True, DEEP_SLOTS[shell]
    else:
        _sid, _colour, deep, slots = SHELLS[shell]
    if any(e is not None and e not in EFFECT_KEYS for e, _c in pairs):
        return "an effect no relic table can roll"
    keys = [(2147483647, -1) if e is None else (EFFECT_KEYS[e][0], e) for e, _c in pairs]
    if keys != sorted(keys):
        return "roll order"
    w = 2 if dlc else 1
    pools = {t: {r[0] for r in TABLES[t] if r[w] > 0} for pair in slots for t in pair if t is not None}

    def possible(order) -> bool:
        taken, blocked = set(), set()
        for side in range(2):  # all positives first, then the curse pass (as the game rolls them)
            for slot, pair in zip(slots, order):
                eid = pair[side]
                cands = pools.get(slot[side], ()) if side == 0 or deep else ()
                allowed = {e for e in cands if e not in taken and EFFECT_KEYS.get(e, (0, -1))[1] not in blocked}
                if eid is None:
                    if allowed:
                        return False
                elif eid in allowed:
                    taken.add(eid)
                    g = EFFECT_KEYS[eid][1]
                    if g >= 0:
                        blocked.add(g)
                else:
                    return False
        return True

    return None if any(possible(o) for o in permutations(pairs)) else "slot table, curse or compatibility"


def roll_sorted(pairs: List[tuple]) -> List[tuple]:
    """Order (positive, curse) pairs the way the game stores them (empty positives last)."""
    return sorted(pairs, key=lambda pc: (2147483647, -1) if pc[0] is None else (EFFECT_KEYS.get(pc[0], (0, 0))[0], pc[0]))

RELIC_BUILD = "Relic Build"
GROUP_PREFIX = "Relic Effects: "


class RelicBuilder:
    def __init__(self, received_names: Callable[[], List[str]], slot_data: Callable[[], dict],
                 load_state: Callable[[], dict], save_state: Callable[[dict], None],
                 dll_get: Callable[[str], Optional[str]]):
        self.received_names = received_names  # every received item name, with repeats
        self.slot_data = slot_data
        self.load_state = load_state
        self.save_state = save_state
        self.dll_get = dll_get
        self.lock = threading.Lock()

    # ------------------------------------------------------------------ state
    def enabled(self) -> bool:
        return (self.slot_data() or {}).get("relic_mode") in ("relic_builder", "relic_builder_rules", "relic_builder_super_free")

    def super_free(self) -> bool:
        return (self.slot_data() or {}).get("relic_mode") == "relic_builder_super_free"

    def rules(self) -> bool:
        """relic_mode: relic_builder_rules: only relics the game itself could roll."""
        return (self.slot_data() or {}).get("relic_mode") == "relic_builder_rules"

    def unlocked_groups(self) -> List[str]:
        if self.super_free():
            return list(RELIC_GROUPS)
        names = set(self.received_names())
        return [g for g in RELIC_GROUPS if GROUP_PREFIX + g in names]

    def counts(self, st: dict) -> Dict[str, int]:
        received = sum(1 for n in self.received_names() if n == RELIC_BUILD)
        used, bought = st.get("relic_builds_used", 0), st.get("relic_builds_bought", 0)
        return {"received": received, "bought": bought, "used": used, "available": received + bought - used}

    def purchase_limit(self) -> Optional[int]:
        """Max Murk purchases for the seed; None = unlimited (seeds made before the option existed)."""
        v = (self.slot_data() or {}).get("relic_build_purchase_limit")
        return None if v is None else int(v)

    def murk(self) -> Optional[int]:
        r = self.dll_get("/murk")
        try:
            return json.loads(r).get("murk") if r else None
        except ValueError:
            return None

    def snapshot(self, with_murk: bool = True) -> dict:
        st = self.load_state()
        groups = self.unlocked_groups()
        dlc = bool((self.slot_data() or {}).get("forsaken_hollows", True))
        w = 2 if dlc else 1
        rules = self.rules()
        allowed = {e for e, (_l, g, _c) in RELIC_EFFECTS.items() if g in groups}
        shells = {}
        curse_list = sorted(r[0] for r in TABLES[CURSE_TABLE] if r[w] > 0)
        dpool = [e for e in deep_pool(dlc) if e in allowed]
        for name in PAGE_SHELLS:
            deep = name.startswith("Deep ")
            info = []
            for i in range(3):
                if deep:
                    pos = dpool if rules else None
                    # the page shows this curse picker only next to a CURSE_BEARING effect (any effect in Super Free)
                    curse = sorted(CURSES) if self.super_free() else curse_list
                else:
                    pt = SHELLS[name][3][i][0]
                    pos = sorted(r[0] for r in TABLES[pt] if r[w] > 0 and r[0] in allowed) if rules else None
                    curse = sorted(CURSES) if self.super_free() else None
                info.append({"pos": pos, "curse": curse})
            shells[name] = {"deep": deep, "colour": COLOURS[PAGE_SHELLS.index(name) % 4], "slots": info}
        return {
            "enabled": self.enabled(),
            "counts": self.counts(st),
            "cost": int((self.slot_data() or {}).get("relic_build_murk_cost", 0)),
            "purchase_limit": self.purchase_limit(),
            "murk": self.murk() if with_murk else None,
            "groups": groups,
            "all_groups": RELIC_GROUPS,
            "shells": shells,
            # 5th field (0.0.88, Astra 35): 1 = the effect doesn't stack with itself across equipped relics
            "effects": [[eid, label, group, compat, int(eid in NO_SELF_STACK)]
                        for eid, (label, group, compat) in RELIC_EFFECTS.items() if group in groups],
            "curses": [[eid, name] for eid, name in sorted(CURSES.items())],
            "curse_compat": {eid: EFFECT_KEYS[eid][1] for eid in CURSES},
            "super_free": self.super_free(),
            "rules": rules,
            "curse_bearing": sorted(CURSE_BEARING),
            "deep_pool": dpool,
            "history": st.get("relic_history", [])[-10:],
        }

    # ------------------------------------------------------------------ actions
    def pairs(self, effect_ids: List[int], curse_ids: Optional[List[int]] = None) -> List[tuple]:
        """3 (positive, curse) pairs from the page's per-slot picks (0 / -1 = empty), in the game's roll order."""
        eff = (list(effect_ids) + [0, 0, 0])[:3]
        cur = (list(curse_ids or []) + [0, 0, 0])[:3]
        return roll_sorted([(e if e and e > 0 else None, c if c and c > 0 else None) for e, c in zip(eff, cur)])

    def validate(self, shell: str, effect_ids: List[int], curse_ids: Optional[List[int]] = None) -> Optional[str]:
        if not self.enabled():
            return "The relic builder isn't enabled for this seed (relic_mode)."
        if shell not in SHELL_ALIASES:
            return f"Unknown relic '{shell}'."
        shell = SHELL_ALIASES[shell]
        pairs = self.pairs(effect_ids, curse_ids)
        ids = [e for e, _c in pairs if e]
        if not ids:
            return "Pick at least one effect."
        if not self.super_free() and len(set(ids)) != len(ids):
            return "The same effect twice."
        groups = set(self.unlocked_groups())
        for e in ids:
            if e not in RELIC_EFFECTS:
                return f"Unknown effect {e}."
            label, group, _compat = RELIC_EFFECTS[e]
            if group not in groups:
                return f"'{label}' is in a locked group ({group})."
        for _e, c in pairs:
            if c is not None and c not in CURSES:
                return f"Unknown curse {c}."
        if self.super_free():
            return None  # Super Free: anything anywhere, curses included
        deep = shell.startswith("Deep ")
        cs = [c for _e, c in pairs if c is not None]
        for e, c in pairs:
            if c is None:
                continue
            if e is None:
                return "A curse needs an effect in its slot."
            if not deep:
                return "Standard relics carry no curses."
            if e not in CURSE_BEARING:
                return f"'{RELIC_EFFECTS[e][0]}' doesn't carry a curse in the game: remove its curse."
        if len(set(cs)) != len(cs):
            return "Two curses on one relic must differ."
        if not self.rules():
            return None  # Free: any unlocked effect; curses optional on the effects that carry one
        dlc = bool((self.slot_data() or {}).get("forsaken_hollows", True))
        pool = set(deep_pool(dlc)) if deep else {r[0] for pt, _ct in SHELLS[shell][3]
                                                  for r in TABLES[pt] if r[2 if dlc else 1] > 0}
        for e in ids:
            if e not in pool:
                return (f"'{RELIC_EFFECTS[e][0]}' can't roll on a {'Deep' if deep else 'standard'} relic "
                        "(relic rules are on).")
        for e, c in pairs:
            if deep and e in CURSE_BEARING and c is None:
                return f"'{RELIC_EFFECTS[e][0]}' carries a curse in the game: choose one."
        target = self.shell_id(shell, pairs) if deep else shell
        err = rules_error(target, pairs, dlc)
        if err:
            return ("Not a relic the game could roll (relic rules are on): fill every slot from its own effect list, "
                    "give each curse-bearing effect a curse, and don't combine effects that exclude each other. ("
                    + err + ")")
        return None

    def shell_id(self, shell: str, pairs: List[tuple]) -> int:
        """Game shell for a page relic: standard = its Grand shell; Deep = resolved from the effects and curses."""
        shell = SHELL_ALIASES[shell]
        if not shell.startswith("Deep "):
            return SHELLS[shell][0]
        dlc = bool((self.slot_data() or {}).get("forsaken_hollows", True))
        n = sum(1 for e, _c in pairs if e)
        k = sum(1 for e, c in pairs if e and c)
        return resolve_deep_shell(COLOURS.index(shell[5:]), n, k, dlc)

    def craft(self, shell: str, effect_ids: List[int], curse_ids: Optional[List[int]] = None) -> dict:
        with self.lock:
            err = self.validate(shell, effect_ids, curse_ids)
            if err:
                return {"ok": False, "error": err}
            st = self.load_state()
            if self.counts(st)["available"] <= 0:
                return {"ok": False, "error": "No Relic Builds left (receive one, or buy one with Murk)."}
            pairs = self.pairs(effect_ids, curse_ids)
            ids = [e if e else -1 for e, _c in pairs]
            cs = [c if c else -1 for _e, c in pairs]  # c[i] is the curse of e[i] (same roll order)
            r = self.dll_get(f"/give_relic?id={self.shell_id(shell, pairs)}&e={ids[0]},{ids[1]},{ids[2]}"
                             f"&c={cs[0]},{cs[1]},{cs[2]}")
            try:
                res = json.loads(r) if r else None
            except ValueError:
                res = None
            if not res or not res.get("ok"):
                return {"ok": False, "error": f"The game didn't accept it: {r or 'in-game client not reachable'}"}
            st["relic_builds_used"] = st.get("relic_builds_used", 0) + 1
            st.setdefault("relic_history", []).append(
                {"shell": SHELL_ALIASES[shell], "effects": [RELIC_EFFECTS[e][0] for e in ids if e > 0]
                 + [f"(curse) {CURSES[c]}" for c in cs if c > 0]})
            self.save_state(st)
            return {"ok": True, "result": res, "counts": self.counts(st)}

    def buy(self) -> dict:
        with self.lock:
            if not self.enabled():
                return {"ok": False, "error": "The relic builder isn't enabled for this seed."}
            cost = int((self.slot_data() or {}).get("relic_build_murk_cost", 0))
            limit = self.purchase_limit()
            if cost <= 0 or limit == 0:
                return {"ok": False, "error": "Buying Relic Builds is off for this seed."}
            if limit is not None and self.load_state().get("relic_builds_bought", 0) >= limit:
                return {"ok": False, "error": f"Purchase limit reached ({limit} for this seed)."}
            r = self.dll_get(f"/murk?spend={cost}")
            try:
                res = json.loads(r) if r else None
            except ValueError:
                res = None
            if not res or not res.get("ok"):
                return {"ok": False, "error": (res or {}).get("error") or f"Couldn't spend Murk: {r or 'game not reachable'}"}
            st = self.load_state()
            st["relic_builds_bought"] = st.get("relic_builds_bought", 0) + 1
            self.save_state(st)
            return {"ok": True, "murk": res.get("murk"), "counts": self.counts(st)}
