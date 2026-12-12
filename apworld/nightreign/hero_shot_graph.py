"""Compile the two Single Shot selectors from a supported stock behavior graph."""
from pathlib import Path
import struct
from . import hero_hktag as hktag

NODE_TYPES = {"hkbStateMachine::StateInfo", "hkbManualSelectorGenerator"}

class Graph:
    def __init__(self, path):
        self.t = t = hktag.TagFile(Path(path).read_bytes())
        self.mem = {}
        _, sd_at = t.objects("hkbBehaviorGraphStringData")[0]
        self.variables = self._strarray(sd_at, "hkbBehaviorGraphStringData", "variableNames")

    def m(self, tname, field):
        key = (tname, field)
        if key not in self.mem:
            self.mem[key] = self.t.all_members(self.t.by_name[tname])[field][0]
        return self.mem[key]

    def ptr(self, at):
        return self.t.u64(at)

    def item(self, idx):
        ti, _, at, count = self.t.items[idx]
        return self.t.types[ti].name, at, count

    def array(self, at):
        # In a TAG0 file the array field holds an ITEM index; the element count lives in that ITEM.
        idx = self.ptr(at)
        if not idx:
            return None, 0, 0
        tname, base, count = self.item(idx)
        return tname, base, count

    def _strarray(self, at, tname, field):
        _, base, size = self.array(at + self.m(tname, field))
        return [self.t.string(self.ptr(base + 8 * k)) for k in range(size)]

    def i32(self, at):
        return struct.unpack_from("<i", self.t.d, at)[0]

    def name(self, idx):
        tname, at, _ = self.item(idx)
        try:
            return self.t.string(self.ptr(at + self.m(tname, "name")))
        except KeyError:
            return None

    def bindings(self, idx):
        tname, at, _ = self.item(idx)
        try:
            vbs = self.ptr(at + self.m(tname, "variableBindingSet"))
        except KeyError:
            return []
        if not vbs:
            return []
        _, vat, _ = self.item(vbs)
        btn, base, size = self.array(vat + self.m("hkbVariableBindingSet", "bindings"))
        out = []
        for k in range(size):
            b = base + 40 * k
            path = self.t.string(self.ptr(b))
            var = self.i32(b + 28)
            out.append((path, self.variables[var] if 0 <= var < len(self.variables) else var))
        return out

    def children(self, idx):
        kind, at, _ = self.item(idx)
        if kind == "hkbStateMachine::StateInfo":
            return [self.ptr(at + self.m(kind, "generator"))]
        if kind not in ("CustomManualSelectorGenerator", "hkbManualSelectorGenerator"):
            raise ValueError(f"Unsupported Single Shot selector {kind}.")
        _, start, count = self.array(at + self.m(kind, "generators"))
        return [self.ptr(start + 8 * k) for k in range(count)]

    def by_name(self, name):
        return [i for i, (ti, _, _, _) in enumerate(self.t.items)
                if ti and self.t.types[ti].name in NODE_TYPES and self.name(i) == name]

def section(tag, body, leaf=True):
    return struct.pack(">I", (0x40000000 if leaf else 0) | (8+len(body))) + tag + body


def build_graph(source, destination):
    graph = Graph(source)
    tag = graph.t
    def payload(name):
        start, stop = tag.sections[name]
        return tag.d[start:stop]
    data = bytearray(payload(b"DATA"))
    items = list(struct.iter_unpack("<III", payload(b"ITEM")))
    patches = {}
    pos, end = tag.sections[b"PTCH"]
    while pos < end:
        kind, count = struct.unpack_from("<II", tag.d, pos)
        patches[kind] = list(struct.unpack_from(f"<{count}I", tag.d, pos+8))
        pos += 8+4*count
    assert pos == end
    def allocate(source_id, raw=None, *, count=None, relocations=None):
        flags, previous, source_count = items[source_id]
        typ = tag.resolve(tag.types[flags & 0xffffff])
        if raw is None:
            raw = bytes(data[previous:previous+typ.size*source_count])
        size = len(raw)
        if relocations is None:
            relocations = {k:[v-previous for v in offsets if previous<=v<previous+size] for k, offsets in patches.items()}
        data.extend(bytes(-len(data)%max(16, typ.align or 1)))
        offset = len(data)
        data.extend(raw)
        for kind, offsets in relocations.items():
            patches[kind].extend(offset+i for i in offsets)
        items.append((flags,offset,source_count if count is None else count))
        return len(items)-1
    def put(index, name, fmt, value):
        kind, offset, _ = items[index]
        field = graph.m(tag.types[kind & 0xffffff].name,name)
        struct.pack_into(fmt,data,offset+field,value)
    def get(index,name):
        kind, offset, _ = items[index]
        return struct.unpack_from("<Q",data,offset+graph.m(tag.types[kind & 0xffffff].name,name))[0]
    def text(source_id, name):
        raw = name.encode()+b"\0"
        return allocate(source_id, raw, count=len(raw), relocations={})
    def pointers(source_id, children):
        kind = items[source_id][0] & 0xffffff
        raw = struct.pack(f"<{len(children)}Q",*children)
        return allocate(source_id,raw,count=len(children),relocations={kind:range(0,len(raw),8)})
    template, = graph.by_name("BlinkStakeStart Selector")
    strings, _ = tag.objects("hkbBehaviorGraphStringData")[0]
    names_id = get(strings,"animationNames")
    _, at, n = items[names_id]
    names = list(struct.unpack_from(f"<{n}Q",data,at))
    expected_existing = bytearray(payload(b"DATA"))
    def replace_reference(index, field, target):
        put(index,field,"<Q",target)
        kind, offset, _ = items[index]
        location=offset+graph.m(tag.types[kind & 0xffffff].name,field)
        struct.pack_into("<Q",expected_existing,location,target)
    for state_name, paid, bonus in (("LongBowSnipeStart",620000,620010),("LongBowSnipeCancelEarly",620005,620015)):
        state, = graph.by_name(state_name)
        original = get(state,"generator")
        original_clip, = graph.children(original)
        clip = allocate(original_clip)
        for field in ("name","animationName"):
            key = get(original_clip,field)
            original_string = tag.string(key)
            assert str(paid) in original_string
            put(clip,field,"<Q",text(key,original_string.replace(str(paid),str(bonus))))
        original_track, = [key for key in names[:n] if f"a902_{paid}.hkx" in (tag.string(key) or "")]
        put(clip,"animationInternalId","<h",len(names))
        names.append(text(original_track,tag.string(original_track).replace(str(paid),str(bonus))))
        cmsg = allocate(original)
        put(cmsg,"generators","<Q",pointers(get(original,"generators"),[clip]))
        put(cmsg,"animId","<i",bonus)
        put(cmsg,"name","<Q",text(get(original,"name"),state_name+"Bonus_CMSG"))
        select = allocate(template)
        put(select,"name","<Q",text(get(template,"name"),state_name+" Bonus Selector"))
        put(select,"generators","<Q",pointers(get(template,"generators"),[original,cmsg]))
        replace_reference(state,"generator",select)
    replace_reference(strings,"animationNames",pointers(names_id,names))
    assert data[:len(expected_existing)] == expected_existing
    data.extend(bytes(-len(data)%8))
    patch_bytes = bytearray()
    for kind, offsets in patches.items():
        assert len(offsets)==len(set(offsets))
        patch_bytes.extend(struct.pack(f"<{2+len(offsets)}I",kind,len(offsets),*sorted(offsets)))
    indices = section(b"ITEM",b"".join(struct.pack("<III",*item) for item in items))+section(b"PTCH",patch_bytes)
    type_a,type_b = tag.sections[b"TYPE"]
    dest = section(b"TAG0",section(b"SDKV",payload(b"SDKV"))+section(b"DATA",data)+tag.d[type_a-8:type_b]+section(b"INDX",indices,False),False)
    destination.write_bytes(dest)
    checked = Graph(destination)
    assert len(checked.t.items)==len(items)
    old_names = graph._strarray(graph.item(strings)[1],"hkbBehaviorGraphStringData","animationNames")
    new_names = checked._strarray(checked.item(strings)[1],"hkbBehaviorGraphStringData","animationNames")
    assert new_names[:-2] == old_names
    for name,paid,bonus in (("LongBowSnipeStart",620000,620010),("LongBowSnipeCancelEarly",620005,620015)):
        state,=checked.by_name(name)
        select,=checked.children(state)
        assert checked.bindings(select)==[("selectedGeneratorIndex","IsBonusUlt")]
        for branch, animation in zip(checked.children(select),(paid,bonus),strict=True):
            assert checked.i32(checked.item(branch)[1]+checked.m("CustomManualSelectorGenerator","animId"))==animation
            clip,=checked.children(branch)
            _, clip_offset, _ = checked.item(clip)
            assert checked.t.string(checked.ptr(clip_offset+checked.m("hkbClipGenerator","animationName"))) == f"a902_{animation}"
            binding = struct.unpack_from("<h",checked.t.d,checked.item(clip)[1]+checked.m("hkbClipGenerator","animationInternalId"))[0]
            assert new_names[binding].endswith(f"\\a902_{animation}.hkx")
