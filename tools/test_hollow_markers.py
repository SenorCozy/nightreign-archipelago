"""Check the packaged Great Hollow map without starting the game or Archipelago."""
from pathlib import Path
import sys
from types import ModuleType
import unittest

root = Path(__file__).resolve().parents[1]
package = ModuleType("hollow_fixture")
package.__path__ = [str(root / "player/nightreign.apworld/nightreign")]
sys.modules[package.__name__] = package
from hollow_fixture import layout


def map_state(pattern):
    state = layout.build_state([pattern], "exact", set(), {}, set(), {})
    layout.apply_native_map_points(state, set())
    state["earth"] = "Great Hollow"
    return state


class HollowMarkers(unittest.TestCase):
    def test_two_arenas_on_every_hollow_layout(self):
        patterns = [p for p, terrain in layout.PATTERN_EARTH.items() if terrain == 7604]
        self.assertEqual(len(patterns), 80)
        for pattern in patterns:
            with self.subTest(pattern=pattern):
                state = map_state(pattern)
                result = layout.redact(state, "full")
                self.assertEqual(sum(p["type"] == "Night boss arena" for p in result["pois"]), 2)
                self.assertFalse(any(p["type"] in ("Night Boss", "DLC POI") for p in result["pois"]))
                self.assertEqual(sum(p["type"] == "Night Boss" for p in state["pois"]), 6)

    def test_checks_floor_filter_and_redaction(self):
        state = map_state(1121)
        by_slot = {p["slot"]: p for p in state["pois"]}
        by_slot[1111]["open_checks"] = ["Arena check"]
        by_slot[1112]["done_checks"] = ["Previous check"]
        by_slot[1136]["open_checks"] = ["Monarch check"]
        by_slot[1135]["possible_checks"] = ["Possible encounter"]
        by_slot[1137]["done_checks"] = ["Earned reward"]
        by_slot[1137]["all_named_done"] = True
        markers = {p["slot"]: p for p in layout.redact(state, "full")["pois"]}
        arena = markers[1111]
        self.assertEqual((arena["status"], arena["possible_checks"], arena["done_checks"]),
                         ("u", ["Arena check"], ["Previous check"]))
        self.assertNotIn("elevation", arena)
        self.assertEqual(markers[1136]["status"], "c")
        self.assertIn("Grafted Monarch", markers[1136]["hover"])
        self.assertEqual(markers[1135]["status"], "u")
        self.assertEqual(markers[1137]["status"], "d")
        self.assertNotIn(1138, markers)
        narrowed = layout.redact(state, "full", hollow_band=-625)
        member = next(p for p in narrowed["pois"] if p["slot"] == 1111)
        self.assertEqual(member["bosses"], by_slot[1111]["bosses"])
        self.assertEqual(member["done_checks"], [])
        self.assertEqual(member["elevation"], by_slot[1111]["elevation"])
        self.assertFalse(layout.redact(state, "off")["pois"])
        for level in ("presence", "category"):
            for poi in layout.redact(state, level)["pois"]:
                self.assertNotIn("Grafted Monarch", poi["hover"])
                self.assertNotIn("Arena check", poi["possible_checks"])


if __name__ == "__main__":
    unittest.main()
