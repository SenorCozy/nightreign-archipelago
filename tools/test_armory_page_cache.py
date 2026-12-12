"""Compare free and paid Armory page writes with the original planner. Pass Archipelago-src as argv[1]."""
import os
import json
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, sys.argv.pop(1))
os.environ.update(AP_TEST_WORLDS="generic", SKIP_REQUIREMENTS_UPDATE="1")
import Utils
Utils.user_path.cached_path = Utils.local_path()
import worlds
world = Path(sys.argv.pop(1)).resolve() if len(sys.argv) > 1 else ROOT / "apworld"
worlds.__path__.insert(0, str(world))
from worlds.nightreign import armory_data, client, talkmenu

assert Path(client.__file__).resolve().is_relative_to(world)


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


class ArmoryGoodsDelivery(unittest.IsolatedAsyncioTestCase):
    async def test_acknowledged_grants_with_and_without_slot_survive_reconnect(self):
        armory = Mock()
        armory.effective.return_value = {1: {"I1": 300, "I2": 350}}
        journal = {}
        grants = []

        async def dll(path):
            if path == "/expedition":
                return json.dumps(dict(seq=1, place="run", run_ms=60000, give_goods=True))
            if path == "/status":
                return '{"flag_man":"session-1"}'
            if path == "/hero":
                return '{"hero":1}'
            grants.append(path)
            # One legacy reply and one current reply during the same sync pass.
            return '{"ok":true,"after":2}' if "id=300&" in path else '{"ok":true,"after":2,"pouch_slot":2}'

        def reconnect():
            return SimpleNamespace(dll=dll, goods_count=AsyncMock(return_value=0), overlay_queue=[],
                                   server_seed_name="audit", team=0, slot=1)

        with (patch.object(client.mappage, "ARMORY_API", armory),
              patch.object(client, "context_save", return_value="audit"),
              patch.object(client, "load_state", side_effect=lambda name: deepcopy(journal.get(name, {}))),
              patch.object(client, "save_state", side_effect=lambda name, value: journal.update({name: deepcopy(value)}))):
            first = reconnect()
            await client.NightreignContext.sync_armory_goods(first)
            second = reconnect()
            await client.NightreignContext.sync_armory_goods(second)
        ops = journal["audit.armory_give"]["ops"]
        self.assertEqual(ops["300"]["status"], "unconfirmed")
        self.assertEqual((ops["350"]["status"], ops["350"]["pouch_slot"]), ("verified", 2))
        self.assertEqual(len(grants), 2)
        self.assertEqual([kind for _, kind in first.overlay_queue], ["hint", "item"])
        self.assertEqual(second.overlay_queue, [])


if __name__ == "__main__":
    unittest.main()
