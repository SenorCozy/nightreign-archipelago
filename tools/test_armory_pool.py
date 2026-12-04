"""Generate and fill Armory pools against the development source. Run with the AP development venv."""
from collections import Counter
from importlib.machinery import PathFinder
import logging
import os
from pathlib import Path
import sys
import unittest  # Archipelago scopes world discovery to AP_TEST_WORLDS while running tests.

worlds_dir = Path(__file__).resolve().parents[1] / "apworld"
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
os.environ.update(AP_TEST_WORLDS="nightreign", SKIP_REQUIREMENTS_UPDATE="1")


class SourceWorld:
    @staticmethod
    def find_spec(fullname, path=None, target=None):
        if fullname == "worlds.nightreign":
            return PathFinder.find_spec(fullname, [str(worlds_dir)])


sys.meta_path.insert(0, SourceWorld)
import Utils
Utils.user_path.cached_path = Utils.local_path()
from Fill import distribute_items_restrictive
from Options import OptionError
from test.general import setup_multiworld
from worlds.nightreign import NightreignWorld
from worlds.nightreign.armory import ENTRIES
from worlds.nightreign.armory_catalog import BUNDLE_IDS, filtered_weapons

logging.disable(logging.WARNING)


def campaign(**options):
    params = dict(armory=True, hero_builder=True, expedition_checks=12,
                  armory_starting_unlocks=2, relic_mode="relic_builder")
    return setup_multiworld(NightreignWorld, options=params | options, seed=991)


def check_world(multi):
    world = multi.worlds[1]
    bundles = world.fill_slot_data()["armory_bundles"]
    items = Counter(item.name for item in multi.itempool)
    active = set(items) | {i.name for i in multi.precollected_items[1]}
    equipment = Counter()
    for name in active:
        if name in ENTRIES:
            equipment[name] += 1
        elif name in BUNDLE_IDS:
            equipment.update(bundles[name])
    assert all(count == 1 for count in equipment.values())
    distribute_items_restrictive(multi)
    assert multi.can_beat_game()
    return items, equipment


for bundled in (False, True):
    multi = campaign(armory_bundles=bundled)
    counts, _ = check_world(multi)
    assert counts["Murk Cache"] == (len(multi.get_locations()) * 15 + 50) // 100
    multi = campaign(armory_bundles=bundled, armory_pool_mode="all",
                     armory_kinds=["weapon"], armory_groups=["ranged"])
    _, gear = check_world(multi)
    assert set(gear) == set(filtered_weapons(groups=["ranged"]))
multi = campaign(armory_pool_mode="all", armory_bundles=True)
_, gear = check_world(multi)
assert set(gear) == set(ENTRIES)
multi = campaign(armory_pool_mode="counts", armory_weapons=4, armory_items=4, armory_talismans=2)
_, gear = check_world(multi)
assert len(gear) == 10
multi = campaign(armory_pool_mode="all", milestone_thresholds={"field": list(range(1, 256)),
                                                              "night": list(range(1, 256))})
_, gear = check_world(multi)
assert set(gear) == set(ENTRIES)
try:
    campaign(armory_pool_mode="all", armory_check_expansion=0)
except OptionError as exc:
    assert "checks" in str(exc)
else:
    raise AssertionError("an oversized all-items request must explain how many checks are needed")
print("Armory pool generation, fill, coverage, Murk percentage and overflow checks passed")
