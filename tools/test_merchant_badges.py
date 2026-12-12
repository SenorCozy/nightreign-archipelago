"""Merchant badge lifecycle and old install upgrades. Run with the AP venv and Archipelago-src as argv[1]."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, sys.argv.pop(1))
os.environ.update(AP_TEST_WORLDS="generic", SKIP_REQUIREMENTS_UPDATE="1")
import Utils
Utils.user_path.cached_path = Utils.local_path()
import worlds
world = Path(sys.argv.pop(1)).resolve() if len(sys.argv) > 1 else ROOT / "apworld"
worlds.__path__.insert(0, str(world))
from worlds.nightreign import client, player_icons, shopap

assert Path(client.__file__).resolve().is_relative_to(world)


class MerchantBadges(unittest.TestCase):
    def test_check_then_purchase_and_privacy(self):
        active = {90450: 123, 90480: 456}
        fixed = {3003, 3503}
        row = next(r for r, data in shopap.SHOP_ROWS.items()
                   if data[0] == 3000 and data[4] == 90480 and shopap.twin(r))
        borrowed = {shopap.twin(row)}
        written = {}

        async def write(name, batch):
            for target, offset, kind, value in batch:
                self.assertEqual((name, offset, kind), ("ShopLineupParam", shopap.F_ICON, "u32"))
                self.assertNotIn(target, borrowed)
                written[target] = value
            return True

        ctx = SimpleNamespace(merchant_badges_launched=True, map_level="full", slot_data={},
                              ordinary_icon_rows=set(), ordinary_icon_sent={}, save_shop_book=lambda: None,
                              param_writes=write)

        def sync(done):
            written.clear()
            # All writes complete synchronously in the harness. No live event loop or sockets.
            with self.assertRaises(StopIteration):
                client.NightreignContext.sync_ordinary_icons(ctx, active, done, borrowed).send(None)

        sync(set())
        self.assertEqual(written[row], shopap.VARIANT[224])
        self.assertTrue(all(written[r] == shopap.VARIANT[680] for r in fixed))
        ctx.map_level = "check"
        sync(set())
        self.assertFalse(written)
        sync({123})
        self.assertEqual(written, {r: 0xffffffff for r in fixed})
        sync({123})
        self.assertFalse(written)
        ctx.map_level = "presence"
        ctx.ordinary_icon_sent.clear()  # reconnect with the persisted list of marked rows
        sync({123})
        self.assertEqual(written[row], 0xffffffff)
        self.assertFalse(ctx.ordinary_icon_rows)
        self.assertFalse(shopap.ordinary_icon_targets(active, set(), set(), "full", False))

    def test_launch_upgrade_and_reconnect(self):
        with TemporaryDirectory() as temp, patch.object(client, "INSTALL_DIR", Path(temp)):
            install = Path(temp)
            talk = install / "talkmod"
            bundle = talk / "script/talk" / client.talkmenu.TALK_BND
            bundle.parent.mkdir(parents=True)
            bundle.write_bytes(b"talk")
            (talk / "menu").mkdir()
            orb = Path("menu/02_730_itemchoice.gfx")
            (talk / orb).write_bytes(b"orb")
            for name in player_icons.files("h"):
                (talk / "menu" / name).write_bytes(b"old")
            pack = install / "iconpacks" / ("a" * 64)
            (pack / "menu").mkdir(parents=True)
            sizes = {}
            for quality in "hl":
                for name in player_icons.files(quality):
                    (pack / "menu" / name).write_bytes(b"new")
                    sizes[name] = 3
            (pack / "sizes.json").write_text(json.dumps(sizes))
            pointer = pack.parent / "active.txt"
            pointer.write_text(pack.name)
            ctx = SimpleNamespace(slot_data={})
            legacy, _ = client.launch_packages(ctx, None)
            self.assertIn(json.dumps(str(talk)), legacy)
            self.assertTrue(ctx.ap_icon_launched)
            self.assertFalse(ctx.merchant_badges_launched)

            (pack / player_icons.BADGE_MARKER).touch()
            profile, conflicts = client.launch_packages(ctx, True)
            self.assertTrue(ctx.merchant_badges_launched)
            filtered, icons = conflicts
            self.assertEqual(icons, pack)
            self.assertEqual((filtered / orb).read_bytes(), b"orb")
            self.assertEqual((filtered / bundle.relative_to(talk)).read_bytes(), b"talk")
            self.assertTrue(all(not (filtered / "menu" / f).exists() for f in player_icons.files("h")))
            self.assertIn(json.dumps(str(filtered)), profile)
            self.assertIn(json.dumps(str(pack)), profile)
            self.assertEqual(player_icons.without_legacy_icons(talk), filtered)
            pointer.write_text("b" * 64)
            self.assertTrue(player_icons.badges_in_profile(install, profile))
            self.assertFalse(player_icons.badges_in_profile(install, legacy))
            self.assertFalse(player_icons.badges_in_profile(install, "invalid"))


if __name__ == "__main__":
    unittest.main()
