"""Text and photo features plus an explainable ranking model."""

import colorsys
import math
import re
import struct
import unicodedata
import zlib

PHOTO_SIZE = 160
PHOTO_BYTES = PHOTO_SIZE * PHOTO_SIZE * 3
MATCH_THRESHOLD = 0.63
WINDOW_HOURS = 30 * 24
CLOCK_GRACE_HOURS = 6
ZONES = {
    "Central Library": (0, 0),
    "Student Center": (1, 0),
    "Science Hall": (1, 1),
    "Engineering Block": (2, 1),
    "Sports Complex": (4, 2),
    "North Residence": (2, 4),
    "Main Entrance": (0, 2),
    "Other": None,
}
CATEGORIES = {
    "Bottle": ("Describe the sticker or marking on the bottle.",
               "Describe the cap, latch, or a detail on the underside.",
               "Describe a scratch or dent and where it is."),
    "Electronics": ("Describe a mark or engraving on the device.",
                    "Describe a distinguishing detail of the case or cover.",
                    "Describe a setting, accessory, or paired device name."),
    "Wallet": ("Describe a distinctive detail inside the wallet.",
               "Describe a non-sensitive item in a specific pocket.",
               "Describe an unusual mark, stitch, or lining detail."),
    "ID": ("Describe the holder or lanyard in detail.",
           "Describe a sticker or attachment on the holder.",
           "Describe a distinctive mark on the back of the holder."),
    "Book": ("Describe a note or mark on the inside cover.",
             "Describe a bookmark or object tucked inside.",
             "Describe a distinguishing detail on a particular page."),
    "Accessory": ("Describe a distinctive marking or pattern.",
                  "Describe an unusual fastener, lining, or attachment.",
                  "Describe a scratch or defect and where it is."),
    "Bag": ("Describe a distinctive detail inside a pocket.",
            "Describe a zipper pull, patch, or attachment.",
            "Describe a mark or defect and where it is."),
    "Other": ("Describe a distinguishing mark on the item.",
              "Describe a specific detail that is hidden from view.",
              "Describe an attachment or an unusual material."),
}
SYNONYMS = {
    "earphones": "earbuds", "airpods": "earbuds", "headphones": "earbuds",
    "flask": "bottle", "tumbler": "bottle", "thermos": "bottle",
    "decal": "sticker", "decals": "sticker", "stickers": "sticker",
    "grey": "gray", "navy": "blue", "sapphire": "blue",
    "burgundy": "red", "maroon": "red", "notepad": "notebook",
    "zipper": "zip", "zipped": "zip", "zippered": "zip",
    "rucksack": "backpack", "billfold": "wallet", "bifold": "wallet",
    "caps": "cap", "lid": "cap", "lids": "cap",
}
STOP = set("a an and as at be by for from had has i in is it its my of on or that the there this "
           "to was were with near lost found missing around inside outside item next last".split())
GENERIC = set("bottle electronics wallet id book accessory bag other device case".split())


def normalize(value):
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.findall(r"[^\W_]+", normalized))


def terms(value):
    words = normalize(value).split()
    return sorted({SYNONYMS.get(word, word) for word in words if word not in STOP and len(word) > 1})


def text_similarity(left, right):
    left, right = set(left), set(right)
    if not left or not right:
        return 0.0
    weighted_overlap = sum(0.24 if word in GENERIC else 1 for word in left & right)
    total = sum(0.24 if word in GENERIC else 1 for word in left | right)
    overlap = weighted_overlap / total
    shorter = min(sum(0.24 if word in GENERIC else 1 for word in side) for side in (left, right))
    return (0.62 * overlap + 0.38 * weighted_overlap / shorter) * min(1, weighted_overlap / 2)


def photo_features(rgb):
    """Pool centered HSV color and a small luminance-gradient fingerprint."""
    histogram = [0.0] * 16
    grid = [[0.0 for _ in range(9)] for _ in range(8)]
    counts = [[0 for _ in range(9)] for _ in range(8)]
    for y in range(0, PHOTO_SIZE, 4):
        for x in range(0, PHOTO_SIZE, 4):
            position = (y * PHOTO_SIZE + x) * 3
            red, green, blue = (component / 255 for component in rgb[position:position + 3])
            hue, saturation, value = colorsys.rgb_to_hsv(red, green, blue)
            weight = 1.0 if 36 <= x <= 124 and 36 <= y <= 124 else 0.20
            if saturation < 0.16 or value < 0.15:
                bucket = 12 + min(3, int(value * 4))
                weight *= 0.40
            else:
                bucket = int((hue + 1 / 24) * 12) % 12
            histogram[bucket] += weight
            row, col = y * 8 // PHOTO_SIZE, x * 9 // PHOTO_SIZE
            grid[row][col] += 0.2126 * red + 0.7152 * green + 0.0722 * blue
            counts[row][col] += 1
    total = sum(histogram)
    pooled = [[value / count for value, count in zip(row, sizes)] for row, sizes in zip(grid, counts)]
    gradients = [
        round(max(-1, min(1, (current - previous) * 5)), 3)
        for row in pooled for previous, current in zip(row, row[1:])
    ]
    return {"hist": [round(value / total, 5) for value in histogram], "grad": gradients}


def photo_similarity(left, right):
    color = sum(min(a, b) for a, b in zip(left["hist"], right["hist"]))
    shape = 1 - sum(abs(a - b) for a, b in zip(left["grad"], right["grad"])) / 128
    return min(1.0, 0.79 * color + 0.21 * shape)


def png_image(rgb):
    """Serve only server-produced PNGs, with no supplied filenames or metadata."""
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    size = PHOTO_SIZE
    stride = size * 3
    scanlines = b"".join(b"\0" + rgb[offset:offset + stride] for offset in range(0, len(rgb), stride))
    header = struct.pack(">2I5B", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(scanlines)) + chunk(b"IEND", b"")


def compare(lost, found):
    elapsed = (found["event_at"] - lost["event_at"]) / 3600
    if lost["category"] != found["category"] or not -CLOCK_GRACE_HOURS <= elapsed <= WINDOW_HOURS:
        return None
    words = text_similarity(lost["terms"], found["terms"])
    photo = None
    if lost["visual"] and found["visual"]:
        photo = photo_similarity(lost["visual"], found["visual"])
    if words < 0.30 and (photo is None or photo < 0.70):
        return None
    location = 0.35
    first, second = ZONES[lost["zone"]], ZONES[found["zone"]]
    if first is not None and second is not None:
        location = 1 / (1 + 0.52 * math.dist(first, second))
    timing = 0.75 if elapsed < 0 else math.exp(-elapsed / (10 * 24))
    evidence = {"description": words, "photo": photo, "location": location, "time": timing}
    if photo is None:
        score = 0.68 * words + 0.20 * location + 0.12 * timing
    else:
        score = 0.44 * words + 0.34 * photo + 0.14 * location + 0.08 * timing
    if score < MATCH_THRESHOLD:
        return None
    return round(score * 100), {key: None if value is None else round(value * 100)
                                for key, value in evidence.items()}
