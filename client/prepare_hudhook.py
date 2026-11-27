"""Prepare the one patched Cargo dependency from its verified crates.io archive."""
import argparse
import hashlib
from pathlib import Path
import shutil
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parent
NAME = "hudhook-0.8.3"
DIGEST = "25bbfae37fea9e2acb0ffab9d041fa69b92b50b5299c27493f94fcd312a3e2f5"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("crate", type=Path)
    args = parser.parse_args()
    with args.crate.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != DIGEST:
            raise SystemExit("Expected the official hudhook 0.8.3 crate.")
        stream.seek(0)
        vendor = ROOT / "vendor"
        vendor.mkdir(exist_ok=True)
        dest = vendor / NAME
        if dest.exists():
            raise SystemExit(f"Dependency directory already exists: {dest}")
        with tempfile.TemporaryDirectory(dir=vendor) as work:
            with tarfile.open(fileobj=stream, mode="r:gz") as archive:
                archive.extractall(work, filter="data")
            prepared = Path(work) / NAME
            shutil.copyfile(ROOT / "patches" / NAME / "dx12.rs", prepared / "src/hooks/dx12.rs")
            # Overlay performance (2026-11-27): skip empty frames; keep 3 frames in flight instead of a GPU wait
            # on every Present. See BUILD.md.
            for rel in ("renderer/backend/dx12.rs", "renderer/pipeline.rs", "util.rs"):
                shutil.copyfile(ROOT / "patches" / NAME / rel, prepared / "src" / rel)
            prepared.rename(dest)
    print(dest)


if __name__ == "__main__":
    main()
