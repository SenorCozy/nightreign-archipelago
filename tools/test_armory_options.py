"""Run with the AP development Python: python -I -B tools/test_armory_options.py <Archipelago-src>."""
import os
import sys
import unittest
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, sys.argv.pop(1))
os.environ.update(AP_TEST_WORLDS="generic", SKIP_REQUIREMENTS_UPDATE="1")
import Utils
Utils.user_path.cached_path = Utils.local_path()
import worlds
worlds.__path__.insert(0, str(root / "apworld"))
from Fill import distribute_items_restrictive
from Options import OptionError
from worlds.nightreign import ARMORY_ENTRIES, LOCATION_TABLE, NightreignWorld
from worlds.nightreign.options import ArmoryCategoryRarities
from test.general import setup_multiworld


class ArmoryExpansion(unittest.TestCase):
    def generate(self, **opts):
        return setup_multiworld(NightreignWorld, options=opts, seed=73)

    def test_all_entries_in_each_scope(self):
        self.assertEqual(len(LOCATION_TABLE), len(set(LOCATION_TABLE.values())))
        for scope in ("global", "per_nightlord"):
            options = dict(armory=True, armory_starting_unlocks=0, expedition_check_scope=scope)
            baseline = self.generate(**options, armory_check_expansion=0)
            mw = self.generate(**options, armory_pool_mode="all")
            self.assertEqual(len(mw.get_locations()) - len(baseline.get_locations()), len(ARMORY_ENTRIES))
            self.assertEqual({item.name for item in mw.itempool if item.name in ARMORY_ENTRIES}, set(ARMORY_ENTRIES))
            owners = set(mw.worlds[1].fill_slot_data()["exp_pool"].values())
            self.assertEqual(-1 in owners, scope == "global")
            distribute_items_restrictive(mw)
            self.assertTrue(mw.can_beat_game())

    def test_filtered_bundles_scale_and_disabled(self):
        options = dict(armory=True, armory_bundles=True, armory_starting_unlocks=0, armory_pool_mode="counts",
                       armory_kinds=["goods"], armory_items=91, armory_category_rarities={"goods": ["legendary"]})
        expected = self.generate(**options, armory_check_expansion=0)
        half = self.generate(**options, armory_check_expansion=50)
        armed = self.generate(**options)
        bundles = armed.worlds[1].fill_slot_data()["armory_bundles"]
        self.assertEqual(sum(map(len, bundles.values())), 2)
        n = len(expected.get_locations())
        self.assertEqual(len(armed.get_locations()), n + len(bundles))
        self.assertEqual(len(half.get_locations()), n + (len(bundles) + 1) // 2)
        self.assertEqual(len(self.generate().get_locations()), len(self.generate(armory_check_expansion=0).get_locations()))

    def test_option_validation(self):
        for options in ({"wrong": ["rare"]}, {"shields": "rare"}, {"shields": ["bronze"]}):
            with self.assertRaises(OptionError):
                ArmoryCategoryRarities.from_any(options)

    def test_color_vocabulary_and_previous_global_keys(self):
        from worlds.nightreign.armory_catalog import CATEGORY_TIERS, GLOBAL_TIERS, RARITIES
        from worlds.nightreign.options import ArmoryRarities, ArmoryWeaponRarity
        for name, tier in GLOBAL_TIERS.items():
            self.assertEqual(ArmoryWeaponRarity.from_any(name).value, tier)
            self.assertEqual(ArmoryRarities.from_any([name]).value, {RARITIES[tier]})
        self.assertEqual(GLOBAL_TIERS["rare"], 2)
        options = dict(armory=True, armory_pool_mode="all", armory_starting_unlocks=0,
                       armory_kinds=["weapon"], armory_families=["staves"])
        exemplars = ["Glintstone Staff", "Crystal Staff", "Meteorite Staff", "Carian Regal Scepter"]
        for name, tier in CATEGORY_TIERS.items():
            mw = self.generate(**options, armory_category_rarities={"staves": [name]})
            items = {item.name for item in mw.itempool}
            self.assertEqual([e for e in exemplars if "Armory: " + e in items], [exemplars[tier]])
        self.assertEqual(CATEGORY_TIERS["rare"], 1)

    def test_default_fill_expands_without_inflating_murk(self):
        baseline = self.generate(armory=False)
        mw = self.generate(armory=True)
        slots = len(mw.itempool)
        caches = sum(item.name == "Murk Cache" for item in mw.itempool)
        self.assertGreater(slots, len(baseline.itempool) + 200)
        self.assertLessEqual(abs(caches - slots * 0.15), 1)
        distribute_items_restrictive(mw)
        self.assertTrue(mw.can_beat_game())


if __name__ == "__main__":
    unittest.main()
