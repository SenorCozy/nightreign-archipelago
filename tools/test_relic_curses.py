"""Deep of Night per-effect curses (staging/relic-curses/PROPOSAL.md cases 1-13) and rules-mode refusals.
Offline: loads apworld/nightreign's relic modules only, with a fake DLL. Usage: python tools/test_relic_curses.py"""
import json
from pathlib import Path
import sys
from types import ModuleType
import unittest

ROOT = Path(__file__).resolve().parents[1]
package = ModuleType("curse_world")
package.__path__ = [str(ROOT / "apworld/nightreign")]
sys.modules[package.__name__] = package
from curse_world import relics  # noqa: E402
from curse_world.relic_builder_data import (CURSE_BEARING, CURSES, DEEP_SHELLS, DEEP_SLOTS, SHELLS,  # noqa: E402
                                            TABLES)

C1, C2, C3, C4 = 6820000, 6830000, 6840000, 6850500


def builder(mode, dlc=False):
    names = ["Relic Build"] * 5 + ["Relic Effects: " + g for g in relics.RELIC_GROUPS]
    calls = []

    def dll(path):
        calls.append(path)
        return json.dumps({"ok": True, "read_back": {}}) if path.startswith("/give_relic") else None
    state = {}
    b = relics.RelicBuilder(lambda: names, lambda: {"relic_mode": mode, "forsaken_hollows": dlc},
                            lambda: dict(state), lambda st: (state.clear(), state.update(st)), dll)
    b.calls = calls
    return b


def give(b):
    q = b.calls[-1]
    sid = int(q.split("id=")[1].split("&")[0])
    e = [int(x) for x in q.split("&e=")[1].split("&")[0].split(",")]
    c = [int(x) for x in q.split("&c=")[1].split(",")]
    return sid, e, c


class Curses(unittest.TestCase):
    def setUp(self):
        self.rules = builder("relic_builder_rules")

    def ok(self, b, shell, e, c=None):
        self.assertIsNone(b.validate(shell, e, c))
        r = b.craft(shell, e, c)
        self.assertTrue(r["ok"], r)
        return give(b)

    def err(self, b, shell, e, c, text):
        r = b.validate(shell, e, c)
        self.assertIsNotNone(r)
        self.assertIn(text, r)

    def test_01_one_curse(self):
        sid, e, c = self.ok(self.rules, "Deep Burning", [6001601, 6003000, 6030200], [C1, 0, 0])
        self.assertEqual(sid, 2000002)
        self.assertEqual(c[e.index(6001601)], C1)

    def test_02_curse_required(self):
        self.err(self.rules, "Deep Burning", [6001601, 6003000, 6030200], [0, 0, 0], "carries a curse")

    def test_03_curse_not_allowed(self):
        self.err(self.rules, "Deep Burning", [6003000, 6030200, 6040300], [C1, 0, 0], "doesn't carry a curse")

    def test_04_no_curses(self):
        sid, _e, c = self.ok(self.rules, "Deep Burning", [6003000, 6030200, 6040300])
        self.assertEqual((sid, c), (2003002, [-1, -1, -1]))

    def test_05_duplicate_curse(self):
        self.err(self.rules, "Deep Burning", [6001601, 6610400, 6003000], [C1, C1, 0], "must differ")

    def test_06_three_curses(self):
        # The proposal's 6611202 shares compatibility group 100 with 6001601, so it is refused; 6002901 is not.
        self.err(self.rules, "Deep Burning", [6001601, 6610400, 6611202], [C1, C2, C3], "exclude each other")
        sid, e, c = self.ok(self.rules, "Deep Burning", [6001601, 6610400, 6002901], [C1, C2, C3])
        self.assertEqual(sid, 2002002)
        self.assertEqual(dict(zip(e, c)), {6001601: C1, 6610400: C2, 6002901: C3})

    def test_07_compatibility(self):
        self.err(self.rules, "Deep Burning", [6001400, 6001401, 6003000], [C1, C2, 0], "exclude each other")

    def test_08_dlc_only(self):
        sid, _e, _c = self.ok(builder("relic_builder_rules", dlc=True), "Deep Burning", [6647200, 6003000, 6030200])
        self.assertEqual(sid, 2013002)
        self.err(self.rules, "Deep Burning", [6647200, 6003000, 6030200], None, "can't roll on a Deep relic")
        sid, _e, _c = self.ok(builder("relic_builder_rules", dlc=True), "Deep Tranquil", [6001601, 6003000], [C1, 0])
        self.assertEqual(sid, DEEP_SHELLS[(3, 2, 1, True)])

    def test_09_curse_follows_its_effect(self):
        keys = relics.EFFECT_KEYS
        bearing = max((e for e in CURSE_BEARING if e in relics.RELIC_EFFECTS), key=lambda e: (keys[e][0], e))
        plain = sorted((e for e in relics.deep_pool(False) if e not in CURSE_BEARING and keys[e][0] < keys[bearing][0]
                        and keys[e][1] != keys[bearing][1]), key=lambda e: (keys[e][0], e))
        first, second = plain[0], next(e for e in plain if keys[e][1] < 0 or keys[e][1] != keys[plain[0]][1])
        sid, e, c = self.ok(self.rules, "Deep Luminous", [bearing, first, second], [C4, 0, 0])
        self.assertEqual(e[-1], bearing)  # sorted last ...
        self.assertEqual(c, [-1, -1, C4])  # ... and its curse with it
        self.assertEqual(sid, 2000202)

    def test_10_standard_shell_deep_effect(self):
        self.err(self.rules, "Burning", [6610802, 0, 0], None, "can't roll on a standard relic")
        self.err(self.rules, "Burning", [6610802, 0, 0], [C1, 0, 0], "Standard relics carry no curses")

    def test_11_super_free_anything(self):
        b = builder("relic_builder_super_free")
        sid, _e, c = self.ok(b, "Burning", [6003000, 6003000, 6030200], [C4, C4, 0])
        self.assertEqual((sid, c.count(C4)), (102, 2))

    def test_12_super_free_no_curse(self):
        b = builder("relic_builder_super_free")
        sid, _e, _c = self.ok(b, "Deep Burning", [6001601, 0, 0])
        self.assertEqual(sid, 2003000)  # Delicate, no curse

    def test_13_generator_tables(self):
        self.assertEqual(len(CURSE_BEARING), 49)
        live = lambda t: {r[0] for r in TABLES[t] if r[1] or r[2]}
        self.assertEqual(CURSE_BEARING, frozenset(live(2000000)))
        for t in (2100000, 2200000, 300, 200, 100):
            self.assertFalse(CURSE_BEARING & live(t), t)
        self.assertEqual(len(DEEP_SHELLS), 4 * 9 * 2)
        for (colour, n, k, dlc), sid in DEEP_SHELLS.items():
            slots = DEEP_SLOTS[sid]
            self.assertEqual(sum(1 for p, _c in slots if p), n)
            self.assertEqual(sum(1 for _p, c in slots if c == 3000000), k)
            self.assertEqual(sid // 100 % 10, colour)
        for name, (sid, colour, deep, slots) in SHELLS.items():
            if deep:
                self.assertEqual(DEEP_SHELLS[(colour, 3, sum(1 for _p, c in slots if c), False)], sid)

    # ---------------------------------------------------------------- beyond the proposal
    def test_free_mode_optional(self):
        b = builder("relic_builder")
        self.assertEqual(self.ok(b, "Deep Burning", [6001601, 6003000], [C1, 0])[0], 2000001)
        self.assertEqual(self.ok(b, "Deep Burning", [6001601, 6003000])[0], 2003001)
        self.err(b, "Deep Burning", [6001601, 6003000], [0, C1], "doesn't carry a curse")
        self.err(b, "Deep Burning", [6001601, 6610400], [C1, C1], "must differ")
        self.err(b, "Tranquil", [6001601], [C1], "Standard relics carry no curses")

    def test_old_shell_names_alias(self):
        sid, _e, _c = self.ok(self.rules, "Deep Drizzly (3 curses)", [6001601, 6003000, 6030200], [C1, 0, 0])
        self.assertEqual(sid, 2000102)
        self.assertEqual(self.rules.load_state()["relic_history"][-1]["shell"], "Deep Drizzly")

    def test_curse_without_effect(self):
        self.err(builder("relic_builder"), "Deep Burning", [6001601, 0, 0], [C1, C2, 0], "needs an effect")

    def test_rules_non_rollable_effect_refused(self):  # AUDIT.md section 2: KeyError before 0.0.117 curse work
        self.assertNotIn(11000, relics.EFFECT_KEYS)
        for shell in ("Burning", "Deep Burning"):
            self.err(self.rules, shell, [11000, 0, 0], None, "can't roll")
        self.assertEqual(relics.rules_error("Burning", [(11000, None), (None, None), (None, None)], False),
                         "an effect no relic table can roll")
        r = self.rules.craft("Burning", [11000, 7000000, 7000100])
        self.assertFalse(r["ok"])

    def test_rules_groups(self):  # AUDIT.md section 2, gap 1: rules-mode group items that unlock nothing
        dead = lambda dlc: [g for g in relics.RELIC_GROUPS if g not in relics.rules_groups(dlc)]
        self.assertEqual(dead(False), ["Advanced", "Scholar", "Starting Armaments (Spell)", "Undertaker"])
        self.assertEqual(dead(True), ["Advanced", "Starting Armaments (Spell)"])

    def test_snapshot(self):
        snap = self.rules.snapshot(False)
        self.assertEqual(list(snap["shells"]), relics.PAGE_SHELLS)
        self.assertEqual(snap["curse_bearing"], sorted(CURSE_BEARING))
        self.assertEqual(snap["shells"]["Deep Burning"]["slots"][0]["pos"], snap["deep_pool"])
        self.assertEqual(len(snap["shells"]["Deep Burning"]["slots"][2]["curse"]), 24)
        self.assertIsNone(snap["shells"]["Burning"]["slots"][0]["curse"])
        self.assertEqual(len(builder("relic_builder_super_free").snapshot(False)["shells"]["Burning"]["slots"][0]["curse"]),
                         len(CURSES))


if __name__ == "__main__":
    unittest.main(verbosity=1)
