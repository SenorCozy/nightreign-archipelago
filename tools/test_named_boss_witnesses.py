"""Offline regression. Pass a locally extracted original common_func.emevd as the sole argument."""
from pathlib import Path
import struct
import sys
from types import ModuleType

src = Path(__file__).resolve().parents[1] / "apworld" / "nightreign"
pkg = ModuleType("nightreign")
pkg.__path__ = [str(src)]
sys.modules[pkg.__name__] = pkg
from nightreign import emevd, setpieces


def verify(raw):
    patched = setpieces.patch_event("common_func", raw, {setpieces.NAMED_BOSS_WITNESSES})
    before, after = emevd.parse(raw), emevd.parse(patched)
    assert [e.eid for e in before.events] == [e.eid for e in after.events]
    signatures = lambda seq: [(o.bank, o.cmd, o.args, o.layer) for o in seq]
    for old, new in zip(before.events, after.events):
        cases = [(npc, bit) for handler, _, npc, bit in setpieces.BOSS_RECEIPTS if handler == old.eid]
        if not cases:
            assert signatures(old.instrs) == signatures(new.instrs) and old.params == new.params
            continue
        end = len(old.instrs) - 1
        assert signatures(old.instrs) == signatures(new.instrs[:end] + new.instrs[-1:])
        assert new.params.startswith(old.params)
        args = list(struct.iter_unpack("<qqqii", new.params[len(old.params):]))
        assert len(args) == len(cases)
        for i, (npc, bit) in enumerate(cases):
            index = end + 2 * i
            compare, write = new.instrs[index:index + 2]
            assert (compare.bank, compare.cmd, compare.args) == (1000, 10, struct.pack("<BBxxII", 1, 1, 0, npc))
            assert signatures([write]) == signatures([emevd.set_event_flag(bit, True)])
            assert args[i][:4] == (index, 4, 28 if old.eid == 90015002 else 24, 4)
    raw_sets = {"20": [38100810], "21": [32000810, 46570800], "22": [12345]}
    assert setpieces.named_boss_sets({"location_flag_sets": raw_sets}) == {
        20: [38100810, 69798], 21: [32000810, 46570800, 69779], 22: [12345]}
    assert setpieces.named_boss_sets({"location_flag_sets": raw_sets, "data_profile": "mmv"})[20] == [38100810]
    assert raw_sets["20"] == [38100810]
    print("Verified all five boss receipts, original behavior, NPCName argument bindings, seed checks, "
          "and non-vanilla exclusion.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]).read_bytes())
