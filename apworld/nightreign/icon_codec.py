"""Readers and Kraken block packing for the local Nightreign menu icon build."""
import ctypes
import struct
import xml.etree.ElementTree as ET

def dcx(blob, decoder):
    if blob[:4] != b"DCX\0" or blob[40:44] != b"KRAK":
        raise ValueError("Expected PC DCX_KRAK")
    size, packed = struct.unpack_from(">II", blob, 28)
    payload = blob[blob.index(b"DCA\0") + 8:]
    output = ctypes.create_string_buffer(size)
    padding = payload[packed:]
    if len(payload) < packed or len(padding) > 15 or any(padding) or decoder(payload, packed, output, size, 1, 0, 0, None, 0,
                                         None, None, None, 0, 3) != size:
        raise ValueError("Invalid DCX payload")
    return output.raw


def wide(data, start):
    end = start
    while end + 2 <= len(data) and data[end:end+2] != bytes(2):
        end += 2
    return data[start:end].decode("utf-16le")


def binder(data):
    if data[:4] not in (b"BHF4", b"BND4") or struct.unpack_from("<Q", data, 32)[0] != 36:
        raise ValueError("Unexpected binder format")
    table = struct.unpack_from("<Q", data, 16)[0]
    entries = {}
    for i in range(struct.unpack_from("<I", data, 12)[0]):
        size, raw_size, offset, _, name = struct.unpack_from("<QQIII", data, table + 36*i + 8)
        key = wide(data, name).rsplit("\\", 1)[-1]
        if key in entries or size != raw_size:
            raise ValueError(f"Ambiguous or compressed binder member {key}")
        entries[key] = (offset, size)
    return entries


def textures(data):
    if data[:4] != b"TPF\0":
        raise ValueError("Expected TPF")
    result = {}
    for i in range(struct.unpack_from("<I", data, 8)[0]):
        offset, size, _, name = struct.unpack_from("<4I", data, 16 + i*20)
        key = wide(data, name)
        if key in result or offset + size > len(data):
            raise ValueError(f"Invalid texture {key}")
        result[key] = (offset, size)
    return result


def member(data, span):
    offset, size = span
    return data[offset:offset + size]


CLASSES = (("progression", 30000, 6032), ("useful", 30001, 6054),
           ("filler", 30002, 6057), ("trap", 30003, 6058))
SHEET = "SB_ItemIcon_0"


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Kraken:
    def __init__(self, library):
        lib = ctypes.CDLL(str(library.absolute()))
        ptr, size, integer = ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_int
        self.decode = lib.OodleLZ_Decompress
        self.decode.argtypes = [ptr,size,ptr,size,integer,integer,integer,ptr,size,ptr,ptr,ptr,size,integer]
        self.encode = lib.OodleLZ_Compress
        self.encode.argtypes = [integer,ptr,size,ptr,integer,ptr,ptr,ptr,ptr,size]
        self.decode.restype = self.encode.restype = size

    def compress(self, raw):
        output = ctypes.create_string_buffer(len(raw) + (len(raw)//262144+1)*128 + 65536)
        length = self.encode(8, bytes(raw), len(raw), output, 6, None,None,None,None,0)
        require(0 < length <= len(output), "Kraken compression failed")
        return output.raw[:length]

    def pack(self, template, raw, *, independent_blocks=False):
        header = bytearray(template[:template.index(b"DCA\0")+8])
        if independent_blocks:
            # Stock Common archives reset Kraken history every 256 KiB so the loader
            # can decode any block independently. One whole-file encode carries history.
            block_size = 256 * 1024
            view = memoryview(raw)
            packed = b"".join(self.compress(view[start:start+block_size])
                              for start in range(0, len(raw), block_size))
        else:
            packed = self.compress(raw)
        struct.pack_into(">II", header, 28, len(raw), len(packed))
        result = bytes(header) + packed
        result += bytes(-len(result) % 16)
        require(dcx(result, self.decode) == raw, "Repacked texture failed readback")
        return result


def sheet_sprites(bundle, name):
    atlas = ET.fromstring(member(bundle, binder(bundle)[name+".layout"]))
    return {e.attrib["name"]: tuple(int(e.attrib[k]) for k in ("x","y","width","height")) for e in atlas}


def grid_sprites(layout, codec):
    return sheet_sprites(dcx(layout, codec.decode), SHEET)


def grid_rows(dds, rectangle):
    x, y, w, h = rectangle
    height, width = struct.unpack_from("<II", dds, 12)
    require(dds[84:88] == b"DX10" and struct.unpack_from("<I", dds, 128)[0] in (98,99)
            and struct.unpack_from("<I", dds, 28)[0] == 1, "Expected single-mip BC7")
    require((w,h) == (160,160) and x%4 == y%4 == 0 and x+w <= width and y+h <= height,
            f"Unsupported sprite {rectangle}")
    start = 148 + ((y//4)*(width//4)+x//4)*16
    return [slice(start+i*width*4, start+i*width*4+w*4) for i in range(h//4)]


