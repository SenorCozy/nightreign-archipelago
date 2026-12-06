"""Run with the AP venv: python -I -B tools/test_hold_facilities.py <Archipelago-src> [<apworld path>]."""
import os
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, sys.argv.pop(1))
APWORLD = Path(sys.argv.pop(1)).resolve() if len(sys.argv) > 1 else ROOT / "apworld"
os.environ.update(AP_TEST_WORLDS="generic", SKIP_REQUIREMENTS_UPDATE="1")
import Utils
Utils.user_path.cached_path = Utils.local_path()
import worlds
worlds.__path__.insert(0, str(APWORLD))
from worlds.nightreign import client

assert Path(client.__file__).resolve().is_relative_to(APWORLD)


class HoldFacilities(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.flags = {6050: "0", 10001861: "0", 10001860: "0"}
        self.ctx = SimpleNamespace(server_seed_name="A", team=0, slot=1, slot_data={},
                                   read_flags=AsyncMock(return_value=self.flags),
                                   dll=AsyncMock(side_effect=self.write_flag))

    async def write_flag(self, path):
        self.assertRegex(path, r"^/set\?id=(6050|10001861|10001860)&v=1$")
        self.flags[int(path.split("=")[1].split("&")[0])] = "1"
        return '{"ok":true}'

    async def sync(self, session="process1"):
        await client.NightreignContext.sync_hold_facilities(self.ctx, session)

    async def test_fresh_without_vouchers_or_sigils_and_reconnect(self):
        await self.sync()
        self.assertEqual(list(self.flags.values()), ["1", "1", "1"])
        await self.sync()
        self.assertEqual(self.ctx.read_flags.await_count, 1)
        await self.sync("process2")
        self.assertEqual(self.ctx.read_flags.await_count, 2)
        self.assertEqual(self.ctx.dll.await_count, 3)
        self.ctx.server_seed_name = "B"
        self.flags[10001860] = "0"
        await self.sync("process2")
        self.assertEqual(self.flags[10001860], "1")

    async def test_incomplete_read_and_partial_write_retry(self):
        self.ctx.read_flags.return_value = {6050: "0"}
        await self.sync()
        self.ctx.dll.assert_not_awaited()
        self.ctx.read_flags.return_value = self.flags

        async def fail_on_board(path):
            if "id=10001861&" in path:
                return None
            return await self.write_flag(path)

        self.ctx.dll.side_effect = fail_on_board
        await self.sync()
        self.assertEqual(self.flags, {6050: "1", 10001861: "0", 10001860: "0"})
        self.ctx.dll.reset_mock()
        self.ctx.dll.side_effect = self.write_flag
        await self.sync()
        self.assertEqual(self.ctx.dll.await_count, 2)
        self.assertTrue(all(value == "1" for value in self.flags.values()))


if __name__ == "__main__":
    unittest.main()
