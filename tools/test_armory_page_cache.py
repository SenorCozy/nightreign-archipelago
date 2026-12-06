"""Compare free and paid Armory page writes with the original planner. Pass Archipelago-src as argv[1]."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, sys.argv.pop(1))
os.environ.update(AP_TEST_WORLDS="generic", SKIP_REQUIREMENTS_UPDATE="1")
import Utils
Utils.user_path.cached_path = Utils.local_path()
import worlds
worlds.__path__.insert(0, str(ROOT / "apworld"))
from worlds.nightreign import armory_data, client, talkmenu

assert Path(client.__file__).resolve().is_relative_to(ROOT / "apworld")


class ArmoryPageCache(unittest.TestCase):
    def compare_pages(self, rental):
        weapons = sorted(armory_data.ARMORY_WEAPONS)[:251]
        unlocked = dict(weapon=weapons[:250], talisman=[1000], goods=[300, 301])
        ctx = SimpleNamespace(shop_session="first", talk_written={})
        actual, expected = {}, {}
        batches = []
        fail = False

        async def apply(table, writes):
            self.assertEqual(table, "ShopLineupParam")
            batches.append(len(writes))
            for row, offset, kind, value in writes:
                actual[row, offset, kind] = value
                if fail:
                    return False  # one field reached the game before the failure
            return True

        ctx.param_writes = apply

        def sync(more):
            entries = talkmenu.entry_list(unlocked, more)
            desired, writes = talkmenu.plan(entries, ctx.talk_written, rental)
            batches.clear()
            coroutine = client.NightreignContext.write_armory_rows(ctx, writes)
            with self.assertRaises(StopIteration) as result:
                coroutine.send(None)  # fake DLL writes finish synchronously
            self.assertEqual(result.exception.value, not fail)
            if not fail:
                ctx.talk_written = desired
                for row, offset, kind, value in writes:
                    expected[row, offset, kind] = value
                self.assertEqual(actual, expected)
            return len(writes), sum(batches)

        planned, sent = sync(False)
        self.assertEqual(planned, sent)  # cold population writes every field
        for more in (True, False, True):
            planned, sent = sync(more)
            self.assertLess(sent, planned)
        self.assertEqual(sync(True), (0, 0))
        unlocked["weapon"] = weapons
        sync(True)  # an unlock arrives while the overflow page is open
        fail = True
        sync(False)
        self.assertFalse(ctx.talk_written)
        self.assertFalse(ctx.armory_row_fields)
        fail = False
        planned, sent = sync(False)
        self.assertEqual(planned, sent)
        ctx.shop_session, ctx.talk_written = "second", {}
        actual.clear()
        expected.clear()
        planned, sent = sync(False)
        self.assertEqual(planned, sent)

    def test_free_pages(self):
        self.compare_pages(None)

    def test_paid_pages(self):
        rental = SimpleNamespace(equip_price=lambda kind, gid: gid % 1000,
                                 rental_flag=lambda kind, gid: 110000 + gid)
        self.compare_pages(rental)


if __name__ == "__main__":
    unittest.main()
