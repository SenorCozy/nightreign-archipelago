"""Minimal 64-bit EMEVD (DS3 / ER / Nightreign layout) reader / writer, enough to append whole new events and
InitializeEvent calls to a reviewed common.emevd (0.0.88: the Noklateo Revive item). parse() -> serialize() must give
back the identical bytes for the reviewed input (checked by setpieces before any edit).

Layout: 0x90-byte header; events (48 bytes: id, instruction count, instruction byte offset, parameter count,
parameter byte offset or -1, rest behaviour u32, pad); instructions (32 bytes: bank i32, id i32, argument length,
argument offset, layer offset or -1); layers; arguments; parameters (32 bytes, event-relative instruction index);
linked files; strings."""
import struct
from typing import List, Optional


class Instr:
    __slots__ = ("bank", "cmd", "args", "layer", "arg_off")

    def __init__(self, bank: int, cmd: int, args: bytes = b"", layer: int = -1, arg_off: Optional[int] = None):
        self.bank, self.cmd, self.args, self.layer, self.arg_off = bank, cmd, args, layer, arg_off


class Event:
    __slots__ = ("eid", "rest", "instrs", "params", "pad")

    def __init__(self, eid: int, rest: int, instrs: List[Instr], params: bytes = b"", pad: int = 0):
        self.eid, self.rest, self.instrs, self.params, self.pad = eid, rest, instrs, params, pad


class Emevd:
    def __init__(self, head: bytes, events: List[Event], layers: bytes, unk: bytes, linked: bytes, strings: bytes,
                 args_len: int, arg_blob: bytes):
        self.head, self.events, self.layers, self.unk = head, events, layers, unk
        self.linked, self.strings, self.args_len, self.arg_blob = linked, strings, args_len, arg_blob


def _q(b, o):
    return struct.unpack_from("<q", b, o)[0]


def parse(buf: bytes) -> Emevd:
    if buf[:4] != b"EVD\0" or buf[5] != 0xFF:
        raise ValueError("not a 64-bit EMEVD")
    n_ev, ev_off = _q(buf, 0x10), _q(buf, 0x18)
    n_in, in_off = _q(buf, 0x20), _q(buf, 0x28)
    n_unk, unk_off = _q(buf, 0x30), _q(buf, 0x38)
    n_lay, lay_off = _q(buf, 0x40), _q(buf, 0x48)
    n_par, par_off = _q(buf, 0x50), _q(buf, 0x58)
    n_lnk, lnk_off = _q(buf, 0x60), _q(buf, 0x68)
    a_len, a_off = _q(buf, 0x70), _q(buf, 0x78)
    s_len, s_off = _q(buf, 0x80), _q(buf, 0x88)
    if n_unk:
        raise ValueError("unexpected unknown-section entries")
    events = []
    for e in range(n_ev):
        p = ev_off + 48 * e
        eid, icount, ioff, pcount, poff = (_q(buf, p + 8 * i) for i in range(5))
        rest, pad = struct.unpack_from("<II", buf, p + 40)
        instrs = []
        for i in range(icount):
            ip = in_off + ioff + 32 * i
            bank, cmd = struct.unpack_from("<ii", buf, ip)
            alen, aoff, layer = _q(buf, ip + 8), _q(buf, ip + 16), _q(buf, ip + 24)
            instrs.append(Instr(bank, cmd, buf[a_off + aoff:a_off + aoff + alen] if alen > 0 else b"", layer, aoff))
        params = buf[par_off + poff:par_off + poff + 32 * pcount] if pcount > 0 else b""
        events.append(Event(eid, rest, instrs, params, pad))
    return Emevd(buf[:0x90], events, buf[lay_off:lay_off + 0x20 * n_lay] if n_lay else b"",
                 buf[unk_off:unk_off], buf[lnk_off:lnk_off + 8 * n_lnk], buf[s_off:s_off + s_len], a_len,
                 buf[a_off:a_off + a_len])


def serialize(m: Emevd) -> bytes:
    """Rebuild the file. Existing instructions keep their argument offsets (the original blob is kept as is);
    instructions without one (new) get theirs appended, 4-byte aligned."""
    blob = bytearray(m.arg_blob)
    for ev in m.events:
        for ins in ev.instrs:
            if ins.arg_off is None:
                if ins.args:
                    blob += b"\0" * (-len(blob) % 4)
                    ins.arg_off = len(blob)
                    blob += ins.args
                else:
                    ins.arg_off = -1  # as the game's own no-argument instructions
    blob += b"\0" * (-len(blob) % 4)
    n_in = sum(len(ev.instrs) for ev in m.events)
    ev_off = 0x90
    in_off = ev_off + 48 * len(m.events)
    lay_off = in_off + 32 * n_in
    a_off = lay_off + len(m.layers)
    par_off = a_off + len(blob)
    n_par = sum(len(ev.params) // 32 for ev in m.events)
    lnk_off = par_off + 32 * n_par
    s_off = lnk_off + len(m.linked)
    events, instrs, params = bytearray(), bytearray(), bytearray()
    for ev in m.events:
        ioff = len(instrs)
        for ins in ev.instrs:
            instrs += struct.pack("<iiqqq", ins.bank, ins.cmd, len(ins.args), ins.arg_off, ins.layer)
        pcount = len(ev.params) // 32
        poff = len(params) if pcount else -1
        params += ev.params
        events += struct.pack("<qqqqqII", ev.eid, len(ev.instrs), ioff, pcount, poff, ev.rest, ev.pad)
    head = bytearray(m.head)
    struct.pack_into("<qqqqqqqqqqqqqqqq", head, 0x10, len(m.events), ev_off, n_in, in_off, 0, lay_off,
                     len(m.layers) // 0x20, lay_off, n_par, par_off, len(m.linked) // 8, lnk_off, len(blob), a_off,
                     len(m.strings), s_off)
    out = bytes(head) + bytes(events) + bytes(instrs) + bytes(m.layers) + bytes(blob) + bytes(params) + \
        bytes(m.linked) + bytes(m.strings)
    struct.pack_into("<I", bytearray(out), 0x0C, len(out))
    out = bytearray(out)
    struct.pack_into("<I", out, 0x0C, len(out))
    return bytes(out)


# ---- instruction builders (layouts checked against the reviewed common.emevd's own instructions)
MAIN, AND_01, OR_01 = 0, 1, -1


def if_event_flag(group: int, on: bool, flag: int) -> Instr:
    """3[00] IF Event Flag(group, state, Event Flag, id)."""
    return Instr(3, 0, struct.pack("<bBBxI", group, 1 if on else 0, 0, flag))


def if_has_speffect(group: int, entity: int, speffect: int, has: bool) -> Instr:
    """4[05] IF Character Has SpEffect(group, entity, id, should have, Equal, 1.0)."""
    return Instr(4, 5, struct.pack("<bxxxIiBBxxf", group, entity, speffect, 1 if has else 0, 0, 1.0))


def if_hp_above_zero(group: int, entity: int) -> Instr:
    """4[14] IF Character HP Value(group, entity, Greater (2), 0, Equal, 1.0)."""
    return Instr(4, 14, struct.pack("<bxxxIBxxxfBxxxf", group, entity, 2, 0.0, 0, 1.0))


def if_group(result: int, passed: bool, target: int) -> Instr:
    """0[00] IF Condition Group(result, PASS/FAIL, target)."""
    return Instr(0, 0, struct.pack("<bBbx", result, 1 if passed else 0, target))


def set_speffect(entity: int, speffect: int) -> Instr:
    """2004[08] Set SpEffect(entity, id)."""
    return Instr(2004, 8, struct.pack("<Ii", entity, speffect))


def set_event_flag(flag: int, on: bool) -> Instr:
    """2003[66] Set Event Flag(Event Flag, id, state)."""
    return Instr(2003, 66, struct.pack("<BxxxIBxxx", 0, flag, 1 if on else 0))


def network_sync_off() -> Instr:
    """2000[02] Set Network Sync State(Disabled)."""
    return Instr(2000, 2, struct.pack("<Bxxx", 0))


def skip_if_has_speffect(lines: int, entity: int, speffect: int, has: bool) -> Instr:
    """1004[00] SKIP IF Character Has SpEffect(lines, entity, id, should have, Equal, 1)."""
    return Instr(1004, 0, struct.pack("<BxxxIiBBxxi", lines, entity, speffect, 1 if has else 0, 0, 1))


def wait_seconds(seconds: float) -> Instr:
    """1001[00] WAIT Fixed Time (Seconds)."""
    return Instr(1001, 0, struct.pack("<f", seconds))


def if_player_has_item(group: int, item_type: int, item: int, owns: bool) -> Instr:
    """3[04] IF Player Has/Doesn't Have Item(group, type, id, Owns/Doesn't Own); layout of common event 1340."""
    return Instr(3, 4, struct.pack("<bBxxiBxxx", group, item_type, item, 1 if owns else 0))


def remove_item_from_player(item_type: int, item: int, number: int) -> Instr:
    """2003[24] Remove Item From Player(type, id, number); layout of common event 1180."""
    return Instr(2003, 24, struct.pack("<Bxxxii", item_type, item, number))


def end_restart() -> Instr:
    """1000[04] END Unconditionally(Restart)."""
    return Instr(1000, 4, struct.pack("<Bxxx", 1))


def initialize_event(slot: int, eid: int) -> Instr:
    """2000[00] Initialize Event(slot, event id, 0): an event with no parameters."""
    return Instr(2000, 0, struct.pack("<iII", slot, eid, 0))
