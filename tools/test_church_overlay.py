"""Replay close church pickups against the packaged APWorld with Python alone."""
from pathlib import Path
import sys
from types import ModuleType
import unittest

# Load the shipped map code directly, without launching Archipelago or the game.
world = Path(__file__).resolve().parents[1] / "player" / "nightreign.apworld"
if "--source" in sys.argv:
    sys.argv.remove("--source")
    world = Path(__file__).resolve().parents[1] / "apworld"
package = ModuleType("map_fixture")
package.__path__ = [str(world / "nightreign")]
sys.modules[package.__name__] = package
from map_fixture import layout


class ChurchOverlayTest(unittest.TestCase):
    candidates = [7, 9, 19]
    visits = [layout.SLOTS[308], layout.SLOTS[305]]

    def display(self, candidates, visits, level="check"):
        state = layout.build_state(candidates, "exact", set(), {}, set(), {}, church_visited=visits)
        layout.apply_native_map_points(state, set())
        return layout.redact(state, level)

    def visited_churches(self, state):
        return {p["slot"] for p in state["pois"] if p["type"] == "Church" and p["killed"]}

    def test_two_pickups_before_layout_resolution(self):
        for level in ("category", "check", "full"):
            state = self.display(self.candidates, self.visits, level)
            self.assertEqual(self.visited_churches(state), {305, 358})
            self.assertEqual(state["candidates"], self.candidates)
            self.assertIsNone(state["pattern"])
            self.assertTrue(state["ambiguous"])
        self.assertEqual(self.display(self.candidates, self.visits, "off")["pois"], [])

    def test_equilibrious_beast_outer_south(self):
        south = (11242.0, 9144.0)
        southeast = (11309.0, 9314.0)
        state = layout.build_state([175], "exact", set(), {}, {1}, {1: "Outer South", 2: "Outer Southeast"},
                                   church_locs={1: south, 2: southeast}, church_visited=[south])
        layout.apply_native_map_points(state, set())
        church = next(p for p in state["pois"] if p["slot"] == 307)
        self.assertEqual(church["open_checks"], [])
        self.assertEqual(church["done_checks"], ["Outer South"])
        self.assertTrue(church["killed"])

    def test_ties_keep_existing_layout_and_resolved_pattern_is_respected(self):
        first = self.display(self.candidates, self.visits[:1])
        self.assertEqual(self.visited_churches(first), {308})
        self.assertEqual(self.display(self.candidates, [])["pois"],
                         self.display(self.candidates, [(0, 0)])["pois"])
        resolved = self.display([9], self.visits)
        self.assertEqual(resolved["pattern"], 9)
        self.assertEqual(self.visited_churches(resolved), {305, 358})


if __name__ == "__main__":
    unittest.main()
