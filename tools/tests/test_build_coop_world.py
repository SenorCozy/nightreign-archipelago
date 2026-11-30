"""Co-op package builder (tools/build_coop_world.py). Plain Python, writes only to a temp folder.

usage: python -I -B tools/tests/test_build_coop_world.py"""
import contextlib
import hashlib
import io
import json
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import build_coop_world as bc  # noqa: E402
import build_world  # noqa: E402


def make_tree(root: Path, extra=None):
    w = root / "apworld" / "nightreign"
    (w / "sub").mkdir(parents=True)
    (w / "archipelago.json").write_text('{"world_version": "9.9.9"}', encoding="utf-8")
    (w / "__init__.py").write_text("x = 1\n", encoding="utf-8")
    (w / "sub" / "b.py").write_text("y = 2\n", encoding="utf-8")
    (w / "__pycache__").mkdir()
    (w / "__pycache__" / "junk.pyc").write_bytes(b"junk")
    for name, data in (extra or {}).items():
        (w / name).write_bytes(data)
    return root / "apworld"


def fakes(root: Path):
    dll, nrsc = root / "bin" / "nr_ap_client.dll", root / "seamless" / "nrsc.dll"
    dll.parent.mkdir(); nrsc.parent.mkdir()
    dll.write_bytes(b"DLL"); nrsc.write_bytes(b"NRSC")
    return dll, nrsc


def run(*argv):
    with contextlib.redirect_stdout(io.StringIO()):
        return bc.main(list(argv))


def refused(*argv):
    try:
        run(*argv)
    except SystemExit as e:
        return str(e)
    return None


def test_builds_with_manifest_and_inputs():
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        src = make_tree(d / "t")
        dll, nrsc = fakes(d)
        out = d / "out" / "nightreign-coop.apworld"
        assert run("--source", str(src), "--dll", str(dll), "--seamless", str(nrsc), "--out", str(out)) == 0
        with ZipFile(out) as z:
            names = z.namelist()
            manifest = json.loads(z.read(bc.MANIFEST))
        assert names == sorted(names) and bc.MANIFEST in names
        assert not any("__pycache__" in n for n in names)
        assert manifest == {"dll_sha256": hashlib.sha256(b"DLL").hexdigest(),
                            "seamless_sha256": hashlib.sha256(b"NRSC").hexdigest()}
        assert not any(n.endswith("nrsc.dll") for n in names)  # D24: never shipped
        inputs = json.loads((out.parent / (out.name + ".inputs.json")).read_text(encoding="utf-8"))
        assert inputs["apworld_sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
        assert inputs["world_version"] == "9.9.9" and inputs["dll_sha256"] == manifest["dll_sha256"]


def test_deterministic_and_solo_identical_apart_from_manifest():
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        src = make_tree(d / "t")
        m = b'{"x": 1}\n'
        a, b = bc.build(src, m), bc.build(src, m)
        assert a == b
        solo = build_world.package(src)
        with ZipFile(io.BytesIO(a)) as za, ZipFile(io.BytesIO(solo)) as zs:
            coop_names = [n for n in za.namelist() if n != bc.MANIFEST]
            assert coop_names == zs.namelist()
            assert all(za.read(n) == zs.read(n) for n in coop_names)
            assert bc.MANIFEST not in zs.namelist()


def test_refusals():
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        dll, nrsc = fakes(d)
        bad = make_tree(d / "bad", {"coop_package.json": b"{}"})
        why = refused("--source", str(bad), "--dll", str(dll), "--seamless", str(nrsc), "--out", str(d / "o.apworld"))
        assert why and "solo builds must not ship it" in why
        src = make_tree(d / "t")
        why = refused("--source", str(src), "--dll", str(dll), "--seamless", str(nrsc),
                      "--out", str(bc.ROOT / "player" / "x.apworld"))
        assert why and "inside the repository" in why
        assert not (bc.ROOT / "player" / "x.apworld").exists()
        why = refused("--source", str(src), "--dll", str(nrsc), "--seamless", str(nrsc), "--out", str(d / "o.apworld"))
        assert why and "nr_ap_client.dll" in why


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in tests:
        try:
            fn()
            print("PASS", fn.__name__)
        except Exception as e:  # noqa: BLE001
            failed += 1
            print("FAIL", fn.__name__, type(e).__name__, e)
    print(f"{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
