"""0.0.123: Deep of Night menu-row text. With one unlocked depth the card read "(; limit 3)" (0.0.120 live).

Dev AP venv: python -I -B tools/test_deepnight_text.py <Archipelago-src> [<apworld parent dir or .apworld>]
Pure function test: no game, no files.
"""
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, sys.argv.pop(1))
APWORLD = Path(sys.argv.pop(1)) if len(sys.argv) > 1 else ROOT / "apworld"
os.environ["AP_TEST_WORLDS"] = "generic"
os.environ["SKIP_REQUIREMENTS_UPDATE"] = "1"
import Utils
Utils.user_path.cached_path = Utils.local_path()
import worlds
worlds.__path__.insert(0, str(APWORLD.resolve()))
from worlds.nightreign import deepnight

assert Path(deepnight.__file__).resolve().is_relative_to(APWORLD.resolve()), deepnight.__file__
DN = {"depth_model": "progressive_items", "start_depth": 1, "depth_limit": 3, "ratings": [0, 1000, 2000, 4000, 6000]}


class MenuText(unittest.TestCase):
    def first_line(self, lo, hi, depth, dn=DN):
        return deepnight.menu_text(dn, lo, hi, depth, {}, 0)[1].splitlines()[0]

    def test_single_depth_has_no_stray_semicolon(self):
        line = self.first_line(1, 1, 1)
        self.assertEqual(line, "Archipelago: next run at Depth 1 (limit 3).")
        self.assertNotIn("(;", line)

    def test_range_keeps_the_depth_hint(self):
        self.assertEqual(self.first_line(1, 2, 2), "Archipelago: next run at Depth 2 (choose 1-2 with /depth; limit 3).")

    def test_limit_defaults_to_hi(self):
        dn = {k: v for k, v in DN.items() if k != "depth_limit"}
        self.assertEqual(self.first_line(2, 2, 2, dn), "Archipelago: next run at Depth 2 (limit 2).")

    def test_name_and_rest_unchanged(self):
        name, desc = deepnight.menu_text(dict(DN, depth_model="ap_rating"), 1, 1, 1, {"don_wins": 2,
                                                                                     "don_depth_won": 1}, 150)
        self.assertEqual(name, "The Deep of Night (Depth 1)")
        self.assertEqual(desc.splitlines()[1], "Wins: 2, deepest win: Depth 1, rating 150.")
        self.assertTrue(desc.endswith("The darkness extends unto infinity."))


if __name__ == "__main__":
    unittest.main(verbosity=1)
