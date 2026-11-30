"""Package a CO-OP test APWorld: the solo world plus nightreign/coop_package.json (D6 same-build gate).

Moved here from Claude 1's staging script (R5 packaging item) so it versions with the code it packages. It uses
build_world.package(), so the ZIP format is the solo player build's, plus one member:
    nightreign/coop_package.json = {"dll_sha256": ..., "seamless_sha256": ...}  (sorted keys, 2-space indent, "\\n")

Rules:
- Solo builds (build_world.py -> player/nightreign.apworld) never contain coop_package.json. This script refuses a
  source tree that already holds one and refuses to write anywhere inside this repository.
- Per D24 the co-op package does not ship nrsc.dll: --seamless is only read for its hash.
- Next to the APWorld it writes <out>.inputs.json: the recorded inputs (commit, whether the tree was clean, world
  version, DLL / Seamless / APWorld hashes), like tools/release/player-core.json does for player builds.
- A dirty working tree is refused unless --allow-dirty (the inputs file then says so).

usage: python -I -B tools/build_coop_world.py --dll <nr_ap_client.dll> --seamless <nrsc.dll> --out <x.apworld>
                                              [--allow-dirty] [--verify <Archipelago-src>]
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_world  # noqa: E402

ROOT = build_world.ROOT
MANIFEST = "nightreign/coop_package.json"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def manifest_bytes(dll: Path, seamless: Path) -> bytes:
    if dll.name.lower() != "nr_ap_client.dll":
        raise SystemExit(f"--dll must be nr_ap_client.dll, got {dll.name}")
    if seamless.name.lower() != "nrsc.dll":
        raise SystemExit(f"--seamless must be nrsc.dll, got {seamless.name}")
    data = {"dll_sha256": sha256(dll), "seamless_sha256": sha256(seamless)}
    return (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")


def build(source: Path, manifest: bytes) -> bytes:
    world = source / "nightreign"
    if (world / "coop_package.json").exists():
        raise SystemExit(f"{world / 'coop_package.json'} exists in the source tree; remove it "
                         "(solo builds must not ship it)")
    if not (world / "archipelago.json").is_file():
        raise SystemExit(f"no archipelago.json in {world}")
    return build_world.package(source, {MANIFEST: manifest})


def world_version(source: Path):
    """world_version from archipelago.json, as the world's own WORLD_VERSION reads it."""
    try:
        raw = (source / "nightreign" / "archipelago.json").read_bytes()
        return str(json.loads(raw.decode("utf-8-sig")).get("world_version", "")) or None
    except (OSError, ValueError):
        return None


def git(*args):
    try:
        return subprocess.run(["git", "-c", "safe.directory=*", "-C", str(ROOT), *args], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def verify(ap: Path, out: Path, expected: dict) -> bool:
    """Load the built zip through AP 0.6.8's own zip import path and compare COOP_PACKAGE."""
    sys.path.insert(0, str(ap))
    os.environ.update(SKIP_REQUIREMENTS_UPDATE="1", AP_TEST_WORLDS="generic")
    import importlib
    import unittest  # noqa: F401  (AP's worlds/__init__ then loads only AP_TEST_WORLDS, not worlds/nightreign)
    import zipimport
    import worlds  # noqa: F401
    assert "worlds.nightreign" not in sys.modules
    spec = zipimport.zipimporter(str(out)).find_spec("worlds.nightreign")
    worlds.apworld_module_specs["worlds.nightreign"] = spec
    mod = importlib.import_module("worlds.nightreign")
    print("loaded from:", mod.__file__, "| WORLD_VERSION:", repr(mod.WORLD_VERSION))
    print("COOP_PACKAGE matches manifest written:", mod.COOP_PACKAGE == expected)
    return ".apworld" in mod.__file__ and mod.COOP_PACKAGE == expected and bool(mod.WORLD_VERSION)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dll", required=True)
    p.add_argument("--seamless", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--source", help=argparse.SUPPRESS)  # tests only: another apworld/ tree
    p.add_argument("--allow-dirty", action="store_true")
    p.add_argument("--verify")
    a = p.parse_args(argv)
    source = Path(a.source).resolve() if a.source else ROOT / "apworld"
    out = Path(a.out).resolve()
    if out.is_relative_to(ROOT.resolve()):
        raise SystemExit(f"refusing to write inside the repository ({ROOT}); solo builds live in player/")
    commit = git("rev-parse", "HEAD")
    dirty = bool(git("status", "--porcelain", "--", "apworld")) if commit and not a.source else None
    if dirty and not a.allow_dirty:
        raise SystemExit("apworld/ has uncommitted changes: commit first, or pass --allow-dirty")
    manifest = manifest_bytes(Path(a.dll), Path(a.seamless))
    data = build(source, manifest)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    inputs = {"kind": "coop_test_package", "apworld": out.name, "apworld_sha256": sha256_bytes(data),
              "commit": None if a.source else commit, "tree_clean": None if dirty is None else not dirty,
              "world_version": world_version(source), **json.loads(manifest),
              "note": "nrsc.dll is hashed only, never shipped (D24)"}
    inputs_path = out.with_name(out.name + ".inputs.json")
    inputs_path.write_text(json.dumps(inputs, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    with ZipFile(out) as z:
        names = z.namelist()
    print("built", out, len(data), "bytes sha256", inputs["apworld_sha256"])
    print("members:", len(names), "| coop_package.json:", MANIFEST in names, "| inputs:", inputs_path.name)
    if a.verify:
        return 0 if verify(Path(a.verify), out, json.loads(manifest)) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
