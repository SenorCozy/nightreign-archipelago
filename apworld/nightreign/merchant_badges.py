"""Corner-marked variants of the ordinary merchant items, built from the player's textures."""
import struct

# Stock counter -> the actual item portrait. Multiple merchants can sell the same item.
STOCK_ART = {
    90100:680, 90110:2003, 90120:2007, 90130:2050, 90140:228, 90150:224,
    90160:587, 90170:419, 90180:425, 90190:18040, 90200:18280, 90210:18490,
    90330:50, 90340:3282, 90350:210, 90360:680, 90370:63, 90380:638,
    90390:2003, 90400:409, 90410:420, 90420:411, 90430:3282, 90440:210,
    90450:680, 90460:2003, 90470:2050, 90480:224, 90490:587, 90500:419,
    90510:425, 90660:25, 90670:25, 90680:80, 90690:25, 90700:80,
}
# Existing unused sprites, audited against vanilla icon fields and defaults.
VARIANT = dict(zip(sorted(set(STOCK_ART.values())), (
    18001, 18002, 18011, 18012, 18021, 18022, 18041, 18042, 18050, 18051,
    18060, 18061, 18070, 18080, 18090, 18100, 18171, 18181, 18191, 18201,
    18211, 18311), strict=True))


def solid_block(rgb):
    """Constant opaque BC7 mode-6 block with identical endpoints."""
    bits, shift = 1 << 6, 7
    for channel in (*rgb, 255):
        for _ in range(2):
            bits |= (channel >> 1) << shift
            shift += 7
    return (bits | (3 << shift)).to_bytes(16, "little")


def stamp(rows):
    """Draw a small eight-point compass in the upper left; quantities use the lower right."""
    size = len(rows)
    radius = max(4, round(size * .12))
    center = radius + max(1, size // 50)
    gold, light, dark = (solid_block(c) for c in ((201,162,83),(249,239,200),(27,35,46)))
    for y in range(-radius, radius + 1):
        for x in range(-radius, radius + 1):
            distance = x*x + y*y
            if distance > radius*radius:
                continue
            a, b = sorted((abs(x), abs(y)))
            color = dark
            if distance >= (radius-1)**2:
                color = gold
            elif b + 3*a < radius or (b < radius*.61 and b-a < radius*.18):
                color = light
            off = (center+x)*16
            rows[center+y][off:off+16] = color


def stamp_detail(dds):
    height, width = struct.unpack_from("<II", dds, 12)
    if width != height or dds[84:88] != b"DX10" or dds[128] not in (98,99) or len(dds) != 148+width*height:
        raise ValueError("Unexpected merchant portrait format")
    pixels = memoryview(dds)[148:]
    stamp([pixels[i:i+width*4] for i in range(0,len(pixels),width*4)])
