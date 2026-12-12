"""Minimal read-only Havok 2018 TAG0 tagfile reader (enough to walk FromSoftware behavior graphs).

Sections: TAG0{SDKV, DATA, TYPE{TPTR, TSTR, TNA1, FSTR, TBDY, THSH, TPAD}, INDX{ITEM, PTCH}}.
Pointer, string and array fields in DATA hold an ITEM index; ITEM rows give (type, offset, count).
"""
import struct


def _varint(d, o):
    b = d[o]
    if b < 0x80:
        return b, o + 1
    n = {0x10: 1, 0x11: 1, 0x12: 1, 0x13: 1, 0x14: 1, 0x15: 1, 0x16: 1, 0x17: 1,
         0x18: 2, 0x19: 2, 0x1A: 2, 0x1B: 2, 0x1C: 3, 0x1D: 4, 0x1E: 7, 0x1F: 8}[b >> 3]
    mask = {1: 0x3FFF, 2: 0x1FFFFF, 3: 0x7FFFFFF, 4: 0x7FFFFFFFF, 7: (1 << 59) - 1, 8: (1 << 64) - 1}[n]
    v = b
    for k in range(n):
        v = (v << 8) | d[o + 1 + k]
    return v & mask, o + 1 + n


class Type:
    def __init__(self, idx):
        self.idx, self.name, self.templates = idx, None, []
        self.parent = 0
        self.format = self.subtype = self.version = self.size = self.align = self.flags = None
        self.members = []  # (name, flags, offset, type)

    def __repr__(self):
        return f"<{self.name} #{self.idx}>"


class TagFile:
    def __init__(self, data):
        self.d = data
        self.sections = {}
        self._walk(0, len(data))
        self.data_at = self.sections[b"DATA"][0]
        self._types()
        self._items()

    def _walk(self, o, end):
        while o < end:
            h, = struct.unpack_from(">I", self.d, o)
            size, tag = h & 0x3FFFFFFF, self.d[o + 4:o + 8]
            self.sections[tag] = (o + 8, o + size)
            if tag in (b"TAG0", b"TYPE", b"INDX"):
                self._walk(o + 8, o + size)
            o += size

    def _strings(self, tag):
        a, b = self.sections[tag]
        return self.d[a:b].split(b"\0")

    def _types(self):
        tstr = [s.decode("latin-1") for s in self._strings(b"TSTR")]
        fstr = [s.decode("latin-1") for s in self._strings(b"FSTR")]
        d = self.d
        o, end = self.sections[b"TNA1"]
        count, o = _varint(d, o)
        self.types = [Type(i) for i in range(count)]
        for i in range(1, count):
            t = self.types[i]
            n, o = _varint(d, o)
            t.name = tstr[n]
            tc, o = _varint(d, o)
            for _ in range(tc):
                tn, o = _varint(d, o)
                tv, o = _varint(d, o)
                t.templates.append((tstr[tn], tv))
        o, end = self.sections[b"TBDY"]
        while o < end:
            ti, o = _varint(d, o)
            if ti == 0:
                continue
            t = self.types[ti]
            t.parent, o = _varint(d, o)
            opts, o = _varint(d, o)
            if opts & 1:
                t.format, o = _varint(d, o)
            if opts & 2:
                t.subtype, o = _varint(d, o)
            if opts & 4:
                t.version, o = _varint(d, o)
            if opts & 8:
                t.size, o = _varint(d, o)
                t.align, o = _varint(d, o)
            if opts & 0x10:
                t.flags, o = _varint(d, o)
            if opts & 0x20:
                mc, o = _varint(d, o)
                for _ in range(mc & 0xFFFF):  # high bits are not extra entries
                    mn, o = _varint(d, o)
                    mf, o = _varint(d, o)
                    mo, o = _varint(d, o)
                    mt, o = _varint(d, o)
                    t.members.append((fstr[mn], mf, mo, mt))
            if opts & 0x40:
                ic, o = _varint(d, o)
                for _ in range(ic):
                    _, o = _varint(d, o)
                    _, o = _varint(d, o)
            if opts & 0x80:
                _, o = _varint(d, o)
        self.by_name = {}
        for t in self.types[1:]:
            self.by_name.setdefault(t.name, t)

    def _items(self):
        a, b = self.sections[b"ITEM"]
        self.items = []
        for o in range(a, b, 12):
            flags, off, count = struct.unpack_from("<III", self.d, o)
            self.items.append((flags & 0xFFFFFF, flags >> 24, self.data_at + off, count))

    # --- helpers --------------------------------------------------------------------------------
    def all_members(self, t):
        """Members including parents, as {name: (offset, type)}."""
        chain = []
        while t and t.idx:
            chain.append(t)
            t = self.types[t.parent] if t.parent else None
        out = {}
        for c in reversed(chain):
            for name, _, off, mt in c.members:
                out[name] = (off, self.types[mt])
        return out

    def resolve(self, t):
        """Follow typedef-like wrappers (no format/members, has parent) to a concrete type."""
        seen = 0
        while t.format is None and not t.members and t.parent and seen < 20:
            t = self.types[t.parent]
            seen += 1
        return t

    def string(self, item):
        if not item or item >= len(self.items):
            return None
        _, _, at, count = self.items[item]
        return self.d[at:at + count].split(b"\0")[0].decode("latin-1")

    def u64(self, at):
        return struct.unpack_from("<Q", self.d, at)[0]

    def objects(self, type_name):
        out = []
        for idx, (ti, fl, at, count) in enumerate(self.items):
            if ti and self.types[ti].name == type_name:
                t = self.types[ti]
                size = self.resolve(t).size or 0
                for k in range(count):
                    out.append((idx, at + k * size))
        return out
