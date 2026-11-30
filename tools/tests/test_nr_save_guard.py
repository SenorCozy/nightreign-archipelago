"""Offline tests for nr_save.guard_save_path's extension rule (co-op .co2 saves, R9). Plain Python, no Archipelago:
    python -I tools/tests/test_nr_save_guard.py
nr_save.py is loaded by file path because the package __init__ imports Archipelago."""
import importlib.util
import sys
import tempfile
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("nr_save", HERE.parents[1] / "apworld" / "nightreign" / "nr_save.py")
nr_save = importlib.util.module_from_spec(spec)
sys.modules["nr_save"] = nr_save  # dataclasses look the module up while the class is built
spec.loader.exec_module(nr_save)


def refused(path, roots, **kw):
    try:
        nr_save.guard_save_path(path, roots, **kw)
        return False
    except PermissionError:
        return True


def test_default_is_sl2_only():
    with tempfile.TemporaryDirectory() as d:
        assert nr_save.guard_save_path(Path(d) / "NR_AP_v1_1.sl2", [d])
        assert nr_save.guard_save_path(Path(d) / "NR_AP_v1_1.sl2.bak", [d])
        assert refused(Path(d) / "NR_AP_v1_1.co2", [d])  # no co-op save unless the caller allows its extension
        assert refused(Path(d) / "NR_AP_v1_1.co2.bak", [d])


def test_coop_extension_when_asked():
    with tempfile.TemporaryDirectory() as d:
        assert nr_save.guard_save_path(Path(d) / "NR_AP_v1_1.co2", [d], exts=("co2",))
        assert nr_save.guard_save_path(Path(d) / "NR_AP_v1_1.CO2.bak", [d], exts=("co2",))
        assert refused(Path(d) / "NR_AP_v1_1.sl2", [d], exts=("co2",))  # only what was asked for


def test_never_vanilla_outside_roots_or_odd_extensions():
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as other:
        assert refused(Path(d) / "NR0000.co2", [d], exts=("co2",))
        assert refused(Path(d) / "NR0000.sl2", [d])
        assert refused(Path(other) / "NR_AP_v1_1.co2", [d], exts=("co2",))
        assert refused(Path(d) / "other.co2", [d], exts=("co2",))
        assert refused(Path(d) / "NR_AP_v1_1.co2", [d], exts=("c.o2",))  # not alphanumeric: nothing allowed
        assert refused(Path(d) / "NR_AP_v1_1.sl2", [d], exts=())


def test_clean_refuses_co2_without_exts():
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "NR_AP_v1_1.co2"
        p.write_bytes(b"x")
        r = nr_save.clean_vanilla_slot(p, [d], lambda: False)
        assert r.status == "refused" and "only NR_AP" in r.detail and p.read_bytes() == b"x"
        r = nr_save.clean_vanilla_slot(p, [d], lambda: True, exts=("co2",))
        assert r.status == "refused" and "running" in r.detail and p.read_bytes() == b"x"


def main():
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    ok = 0
    for name, f in tests:
        try:
            f()
            print("PASS", name)
            ok += 1
        except Exception:
            print("FAIL", name)
            traceback.print_exc()
    print(f"{ok}/{len(tests)} passed")
    return 0 if ok == len(tests) else 1


if __name__ == "__main__":
    sys.exit(main())
