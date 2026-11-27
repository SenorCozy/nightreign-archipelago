"""Package the Nightreign world using the player release's deterministic ZIP format."""
import argparse
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare to the shipped package")
    args = parser.parse_args()
    source = ROOT / "apworld"
    files = (path for path in (source / "nightreign").rglob("*")
             if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc")
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for path in sorted(files, key=lambda p: p.relative_to(source).as_posix()):
            name = path.relative_to(source).as_posix()
            archive.writestr(ZipInfo(name), path.read_bytes(), compress_type=ZIP_DEFLATED)
    target = ROOT / "player" / "nightreign.apworld"
    if args.check:
        if buffer.getvalue() != target.read_bytes():
            raise SystemExit("Packaged world differs from source.")
        print("Packaged world matches source byte for byte.")
    else:
        target.write_bytes(buffer.getvalue())
        print(target)


if __name__ == "__main__":
    main()
