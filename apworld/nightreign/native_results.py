"""Read native solo expedition summaries linked to the current seed's result cache."""
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile
import struct
import zlib

from . import nr_save
from .game_data import NIGHTLORDS

READ_ERRORS = (OSError, ValueError, OverflowError, struct.error, zlib.error, nr_save.SaveError)


def read_records(path: Path) -> list:
    if (not path.name.startswith("NR_AP") or path.resolve().name != path.name
            or not path.name.endswith((".sl2", ".nrap", ".sl2.bak", ".nrap.bak"))):
        raise ValueError("A per-seed solo AP save is required.")
    save = nr_save.Save.load(path)
    save.validate()
    profile = memoryview(save.entries[10].plain)[4:-28]
    cache = memoryview(save.entries[12].plain)[4:-28]
    if not any(cache):
        return []
    if (len(cache) != 0x400000 or len(profile) != 0x60000 or bytes(cache[:8]) != b"RSLT\x06\0\0\0"
            or struct.unpack_from("<I", cache, 8)[0] != 0x36b1a0):
        raise ValueError("Unsupported native expedition record format.")
    targets = {n.menu_row: n for n in NIGHTLORDS}
    rows = []
    for slot in range(100):
        off = 0x10 + slot * 0x8c04
        size, = struct.unpack_from("<I", cache, off)
        if not size:
            continue
        block = cache[off+4:off+4+size]
        if (not 0x4c < size <= 0x8c00 or bytes(block[:4]) != b"DCX\0"
                or bytes(block[0x28:0x2c]) != b"DFLT" or bytes(block[0x44:0x48]) != b"DCA\0"):
            raise ValueError(f"Unsupported native result slot {slot}.")
        raw_size, comp_size = struct.unpack_from(">II", block, 0x1c)
        if not 8 <= raw_size <= 4 * 1024 * 1024 or comp_size != len(block) - 0x4c:
            raise ValueError(f"Invalid native result slot {slot}.")
        codec = zlib.decompressobj()
        raw = codec.decompress(block[0x4c:], raw_size+1)
        if not codec.eof or codec.unused_data or len(raw) != raw_size:
            raise ValueError(f"Incomplete native result slot {slot}.")
        version, serial = struct.unpack_from("<II", raw)
        pos = 0x54a8 + slot * 0x750
        summary_id, filetime = struct.unpack_from("<IQ", profile, pos)
        if version != 9 or summary_id != serial:
            continue  # An unsupported record or a summary for another ring entry.
        target_id, kills, great, treasure = struct.unpack_from("<HIII", profile, pos+0x2a)
        target = targets.get(target_id)
        cleared = profile[pos+0x28]
        if cleared not in (0, 1):
            continue
        try:
            date = datetime(1601, 1, 1) + timedelta(microseconds=filetime//10)
        except OverflowError:
            continue
        rows.append(dict(slot=slot, serial=serial, stamp=filetime, target=target.boss if target else "",
                         expedition=target.expedition if target else f"Target {target_id}",
                         date=date.strftime("%Y-%m-%d %H:%M"), cleared=bool(cleared), kills=kills,
                         great_kills=great, treasure=treasure))
    return sorted(rows, key=lambda row: row["serial"])


def seed_records(rows, history, baseline=None):
    """A seed save can inherit 100 older replays. Only show attributable results."""
    if baseline is not None:
        old = {(r["serial"], r["stamp"]) for r in baseline}
        return [r for r in rows if (r["serial"], r["stamp"]) not in old]
    selected = []
    for event in history:
        if event.get("quit") or not event.get("time"):
            continue
        try:
            end = datetime.fromisoformat(event["time"])
        except (TypeError, ValueError):
            continue
        matches = [r for r in rows if r["target"] == event.get("target") and r["cleared"] == event.get("won")
                   and r["kills"] == event.get("kills") and r["great_kills"] == event.get("great_kills")
                   and timedelta(minutes=-2) <= end-datetime.fromisoformat(r["date"]) <= timedelta(hours=5)]
        if len(matches) == 1 and matches[0] not in selected:
            selected.append(matches[0])
    return selected


def render_html(rows, campaign):
    cards = []
    for row in reversed(rows):
        title = escape(row["expedition"])
        boss = escape(row["target"])
        cards.append(f'<details><summary><b>{title}</b><span>{row["date"]}</span>'
                     f'<strong>{"Cleared" if row["cleared"] else "Uncleared"}</strong></summary>'
                     f'<p>{boss} · Native record {row["serial"]}</p><dl>'
                     f'<dt>Enemies felled</dt><dd>{row["kills"]}</dd><dt>Great enemies felled</dt>'
                     f'<dd>{row["great_kills"]}</dd><dt>Treasure found</dt><dd>{row["treasure"]}</dd></dl></details>')
    body = "".join(cards) if cards else "<p>No native expedition records matched this seed yet.</p>"
    return """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Expedition results</title><style>
:root{color-scheme:dark}body{font:17px system-ui;background:#15191d;color:#f0ece2;max-width:52rem;margin:4rem auto;padding:0 1rem}
h1{font:2.5rem Georgia,serif}h1,p{margin:1rem 0}details{border-block-start:1px solid #565551;padding:1rem 0}
summary{cursor:pointer}summary span,summary strong{margin-left:1rem;font-size:.85em}summary span,p{color:#bdc1c5}
strong{color:#d5c089}dl{display:grid;grid-template-columns:13em auto;gap:.4rem}dd{margin:0}
</style><main><h1>Expedition results</h1>""" + f'<p>{escape(campaign)} · {len(rows)} records</p>{body}</main></html>'


def game_history(rows):
    """Compact native dialog plus one expandable summary/details pair per native record."""
    dialog = ["Expedition results"]
    panel = []
    for index, row in enumerate(reversed(rows)):
        result = "Cleared" if row["cleared"] else "Uncleared"
        title = f"{row['expedition']} - {result}"
        details = (f"{row['date']} | {row['kills']} enemies felled | {row['great_kills']} great enemies"
                   f" | {row['treasure']} treasure found")
        panel.append(f"{row['serial']}\t{title}\t{details}")
        if index < 3:
            dialog.append(title)
    if not panel:
        dialog.append("No saved expedition results for this seed yet.")
    else:
        dialog.append("Full history: overlay options (default F5) > Result History")
    return "\n".join(dialog), "\n".join(panel)


def write_report(path, rows, campaign):
    if path.suffix.lower() != ".html":
        raise ValueError("Choose an HTML output file.")
    report = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, suffix=".html", delete=False)
    temp = Path(report.name)
    try:
        with report:
            report.write(render_html(rows, campaign))
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
