"""Check the desktop and web option layouts with the Archipelago development Python."""
import os
from pathlib import Path
import sys
import unittest

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, sys.argv.pop(1))
os.environ.update(AP_TEST_WORLDS="generic", SKIP_REQUIREMENTS_UPDATE="1")
import worlds
worlds.__path__.insert(0, str(root / "apworld"))
from Options import OptionDict, Visibility, get_option_groups
from worlds.nightreign import NightreignWorld
from worlds.nightreign.options import NightreignOptions


class OptionsLayoutTest(unittest.TestCase):
    def test_each_nightreign_option_appears_once_in_declaration_order(self):
        # Desktop Options Creator iterates type_hints; web and YAML iterate group.options.
        hints = NightreignOptions.type_hints
        declared = [hints[k] for k in NightreignOptions.__annotations__]
        seen = []
        for group in NightreignWorld.web.option_groups:
            own = [field for field in group.options if field in declared]
            self.assertEqual(own, [field for field in declared if field in own], group.name)
            seen.extend(own)
        self.assertCountEqual(seen, declared)

    def test_yaml_controls_remain_visible_to_template_generator(self):
        groups = get_option_groups(NightreignWorld, Visibility.template)
        dictionaries = {key for key in NightreignOptions.__annotations__
                        if issubclass(NightreignOptions.type_hints[key], OptionDict)}
        self.assertEqual(set(groups["Advanced YAML settings"]), dictionaries)


if __name__ == "__main__":
    unittest.main()
