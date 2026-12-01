"""Exercise starter selection with the Archipelago development venv. Pass its source directory as the argument."""
from importlib.machinery import PathFinder
import logging
import os
from pathlib import Path
import sys
import unittest

archive = Path(__file__).resolve().parents[1] / 'player/nightreign.apworld'
sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
os.environ.update(AP_TEST_WORLDS='nightreign', SKIP_REQUIREMENTS_UPDATE='1')

class Loader:
    @staticmethod
    def find_spec(fullname, path=None, target=None):
        if fullname == 'worlds.nightreign':
            return PathFinder.find_spec(fullname, [str(archive)])

sys.meta_path.insert(0, Loader)
from test.general import setup_multiworld
from worlds.nightreign import NightreignWorld, BASE_STARTERS, herobuilder, options
assert Path(options.__file__).parent == archive / 'nightreign'
logging.disable(logging.WARNING)
total = 0
for dlc, heroes in [(False, True), (True, False), (True, True), (False, False)]:
    roster = herobuilder.FULL_ROSTER if dlc and heroes else herobuilder.BASE_ROSTER
    for key in (*herobuilder.FULL_ROSTER, 'random_any', 'random_base'):
        pool = {key} if key in roster else set(roster if key == 'random_any' else BASE_STARTERS)
        seen = set()
        for seed in (range(64) if len(pool) > 1 else [123]):
            result = []
            for builder in [False, True]:
                params = dict(forsaken_hollows=dlc, dlc_nightfarers=heroes, starting_nightfarer=key.lower(),
                              hero_builder=builder, hero_builder_access='all_unlocked')
                multi = setup_multiworld(NightreignWorld, options=params, seed=seed)
                world = multi.worlds[1]
                slot = world.fill_slot_data()
                start = slot['starting_nightfarer']
                assert start in pool, (params, seed, start)
                assert [i.name for i in multi.precollected_items[1] if i.name in herobuilder.FULL_ROSTER] == [start]
                if builder:
                    config = slot['hero_builder']
                    assert config['base'] == start
                    assert set(config['eligible']) == set(roster)
                    assert all(value is None for value in config['initial'].values())
                else:
                    assert 'hero_builder' not in slot
                result.append(start)
                total += 1
            assert result[0] == result[1], (params, seed, result)
            seen.update(result)
        assert seen == pool, (key, pool - seen)
    print('PASS DLC', dlc, 'DLC heroes', heroes, flush=True)
print(f'PASS {total} generated worlds, including paired Builder off/on rolls, starter grant and slot-data consistency')
