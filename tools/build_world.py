"""Package the Nightreign world using the player release's deterministic ZIP format."""
import argparse
import hashlib
import json
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]


def package(source=None, extra=None):
    """The world as deterministic ZIP bytes (sorted names, default ZipInfo times, DEFLATE). extra = {member name:
    bytes} added to the same sorted list; only the co-op builder (build_coop_world.py) passes it."""
    source = Path(source) if source is not None else ROOT / "apworld"
    members = {path.relative_to(source).as_posix(): path
               for path in (source / "nightreign").rglob("*")
               if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"}
    for name in extra or {}:
        if name in members:
            raise SystemExit(f"{name} is already in the source tree")
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name in sorted(set(members) | set(extra or {})):
            data = extra[name] if name in (extra or {}) else members[name].read_bytes()
            archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare to the shipped package")
    args = parser.parse_args()
    dll = ROOT / "player" / "nr_ap_client" / "nr_ap_client.dll"
    manifest = {
        "dll_sha256": hashlib.sha256(dll.read_bytes()).hexdigest(),
        "seamless_sha256": "243eec929a97b71e1e2e3b4215778b89c37d629436b8dd5403e830593d3ce24e",
    }
    data = package(extra={"nightreign/coop_package.json":
                          (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")})
    target = ROOT / "player" / "nightreign.apworld"
    if args.check:
        if data != target.read_bytes():
            raise SystemExit("Packaged world differs from source.")
        print("Packaged world matches source byte for byte.")
    else:
        target.write_bytes(data)
        print(target)


if __name__ == "__main__":
    main()
