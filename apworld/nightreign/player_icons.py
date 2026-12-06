"""Build the Bazaar and orb compass textures from the player's local Nightreign archives."""
import hashlib
import io
import json
from pathlib import Path
import shutil
import struct
from tempfile import TemporaryDirectory
import tomllib
from zipfile import ZipFile

from . import localmods
from . import merchant_badges as badges
from .icon_codec import sheet_sprites, member
from .icon_codec import CLASSES, SHEET, Kraken, binder, dcx, grid_rows, require, textures, wide

BADGE_MARKER = "merchant-badges-v2"


def badges_in_profile(install, profile):
    """Use the package mounted by the running game even if /buildmods selected another cache."""
    try:
        for entry in tomllib.loads(profile).get("packages", []):
            if entry.get("id") == "nightreign-ap-icons" and entry.get("path"):
                pack = Path(entry["path"])
                return pack.parent == install / "iconpacks" and (pack / BADGE_MARKER).is_file()
    except (tomllib.TOMLDecodeError, TypeError, AttributeError, OSError):
        return False
    return False


def files(quality):
    return (f"01_common_{quality}.sblytbnd.dcx", f"01_common_{quality}.tpf.dcx",
            f"00_solo_{quality}.tpfbhd", f"00_solo_{quality}.tpfbdt")


def legacy_installed(talkmod):
    return all((talkmod / "menu" / f).is_file() for f in files("h"))


def without_legacy_icons(talkmod):
    """Mount the other files of an older combined talk/icon mod alongside the new icon pack."""
    replaced = {"menu/" + name for quality in "hl" for name in files(quality)}
    members = []
    for path in sorted(talkmod.rglob("*")):
        relative = path.relative_to(talkmod).as_posix()
        if relative.lower() not in replaced and path.is_file():
            stat = path.stat()
            members.append((relative, stat.st_size, stat.st_mtime_ns))
    root = talkmod.parent / "talkpacks"
    package = root / hashlib.sha256(json.dumps(members).encode()).hexdigest()
    if package.is_dir():
        return package
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as temp:
        staged = Path(temp) / "package"
        staged.mkdir()
        for relative, _, _ in members:
            destination = staged / relative
            destination.parent.mkdir(exist_ok=True, parents=True)
            try:
                destination.hardlink_to(talkmod / relative)
            except OSError:
                shutil.copy2(talkmod / relative, destination)
        try:
            staged.rename(package)
        except FileExistsError:
            pass  # Another launch published the same complete package.
    return package


def installed(install):
    try:
        name = (install / "iconpacks" / "active.txt").read_text(encoding="ascii").strip()
        if len(name) != 64 or any(c not in "0123456789abcdef" for c in name):
            return None
        package = install / "iconpacks" / name
        sizes = json.loads((package / "sizes.json").read_text())
        if all((package / "menu" / f).stat().st_size == sizes[f] > 0 for q in "hl" for f in files(q)):
            return package
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def build_quality(source, target, q, art, codec):
    layout, grid, header, data = files(q)
    bundle = dcx((source / layout).read_bytes(), codec.decode)
    sprites = sheet_sprites(bundle, SHEET)
    packed = (source / grid).read_bytes()
    raw = bytearray(dcx(packed, codec.decode))
    sheet_start, sheet_size = textures(raw)[SHEET]
    sheet = memoryview(raw)[sheet_start:sheet_start + sheet_size]
    atlas = {}
    for num in (0, 2):
        name = f"SB_ItemIcon_{num}"
        start, length = textures(raw)[name]
        surface = memoryview(raw)[start:start+length]
        for key, rect in sheet_sprites(bundle, name).items():
            atlas[key] = surface, rect
    for original, variant in badges.VARIANT.items():
        base, rect = atlas[f"MENU_ItemIcon_{original:05}.png"]
        dest, marked = atlas[f"MENU_ItemIcon_{variant:05}.png"]
        rows = [dest[r] for r in grid_rows(dest, marked)]
        for row, span in zip(rows, grid_rows(base, rect), strict=True):
            row[:] = base[span]
        badges.stamp(rows)
    for style, _, ident in CLASSES:
        rect = sprites[f"MENU_ItemIcon_{ident:05}.png"]
        pixels = art.read(f"{style}-160.dds")[148:]
        rows = grid_rows(sheet, rect)
        require(len(rows) * 640 == len(pixels), f"Invalid grid art for {style}")
        for n, row in enumerate(rows):
            sheet[row] = pixels[n*640:(n+1)*640]
    (target / grid).write_bytes(codec.pack(packed, raw, independent_blocks=True))
    shutil.copyfile(source / layout, target / layout)
    head = bytearray((source / header).read_bytes())
    entries = binder(head)
    table = struct.unpack_from("<Q", head, 16)[0]
    rows = {}
    for i in range(len(entries)):
        row = table + i*36
        name = wide(head, struct.unpack_from("<I", head, row+32)[0]).rsplit("\\", 1)[-1]
        rows[name] = row
    shutil.copyfile(source / data, target / data)
    with (target / data).open("r+b") as stream:
        variants = [(None, source_id, target_id) for source_id, target_id in badges.VARIANT.items()]
        for style, source_id, ident in (*CLASSES, *variants):
            key = f"MENU_Knowledge_{ident:05}"
            filename = key + ".tpf.dcx"
            offset, size = entries[filename]
            stream.seek(offset)
            original = stream.read(size)
            image = bytearray(dcx(original, codec.decode))
            start, length = textures(image)[key]
            if style:
                pixels = art.read(f"{style}-{1024 if q == 'h' else 512}.dds")
            else:
                src_key = f"MENU_Knowledge_{source_id:05}"
                off, size = entries[src_key+".tpf.dcx"]
                stream.seek(off)
                stock = dcx(stream.read(size), codec.decode)
                pixels = bytearray(member(stock, textures(stock)[src_key]))
                badges.stamp_detail(pixels)
            require(len(pixels) == length and pixels[12:20] == image[start+12:start+20]
                    and pixels[128:132] == image[start+128:start+132], f"Incompatible detail image {key}")
            image[start:start + length] = pixels
            replacement = codec.pack(original, image)
            stream.seek(0, 2)
            stream.write(bytes(-stream.tell() % 16))
            address = stream.tell()
            stream.write(replacement)
            struct.pack_into("<QQI", head, rows[filename] + 8, len(replacement), len(replacement), address)
    (target / header).write_bytes(head)


def build(install, game, log):
    """Publish only complete packages. The prior package stays available if a new build fails."""
    artwork = localmods._data_file("compasses.zip")
    archives = sorted((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in game.glob("*.bhd"))
    name = hashlib.sha256(b"nightreign-merchant-badges-v2" + artwork + json.dumps(archives).encode()).hexdigest()
    root = install / "iconpacks"
    root.mkdir(exist_ok=True, parents=True)
    package = root / name
    if installed(install) == package and (package / BADGE_MARKER).is_file():
        log("Archipelago compass icons and merchant item badges are already built.")
        return
    paths = ["/menu/" + f for q in "hl" for f in files(q)]
    codec = Kraken(game / "oo2core_9_win64.dll")
    with TemporaryDirectory(dir=root) as temp:
        work = Path(temp)
        localmods.extract(game, work / "source", paths, log)
        staged = work / "package"
        menu = staged / "menu"
        menu.mkdir(parents=True)
        with ZipFile(io.BytesIO(artwork)) as art:
            for q in "hl":
                build_quality(work / "source/menu", menu, q, art, codec)
        sizes = {p.name: p.stat().st_size for p in menu.iterdir()}
        (staged / "sizes.json").write_text(json.dumps(sizes))
        (staged / BADGE_MARKER).touch()
        if package.exists():
            # Repair this build one file at a time while the game is closed.
            (package / "menu").mkdir(exist_ok=True)
            for p in menu.iterdir():
                p.replace(package / "menu" / p.name)
            (staged / "sizes.json").replace(package / "sizes.json")
            (staged / BADGE_MARKER).replace(package / BADGE_MARKER)
        else:
            staged.rename(package)
        pointer = work / "active.txt"
        pointer.write_text(name, encoding="ascii")
        pointer.replace(root / "active.txt")
    log("Built the four Archipelago compass icons and the merchant badges for shop rows and item details.")
