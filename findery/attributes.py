"""Comparable physical details that semantic topic similarity can overlook."""

import re

ATTRIBUTES = {
    "color": {
        "black": "black charcoal", "white": "white ivory cream", "gray": "gray grey silver metallic",
        "green": "green olive forest", "blue": "blue navy sapphire teal cyan", "red": "red maroon burgundy crimson",
        "yellow": "yellow gold", "orange": "orange tangerine", "purple": "purple violet lavender plum",
        "brown": "brown tan caramel beige", "clear": "clear transparent translucent",
    },
    "fastener": {
        "zip": "zip zipper zippered zipped", "snap": "snap fastener|snap closure|side tabs|snap fasteners|button",
        "screw": "screw cap|twist cap|screw lid", "loop": "loop cap|loop lid|ring cap|ring lid",
        "straw": "straw spout|built-in straw|built in straw", "magnet": "magnetic closure|magnetic clasp",
        "elastic": "elastic closure|elastic band",
    },
    "material": {
        "metal": "metal steel metallic brass aluminum aluminium", "plastic": "plastic silicone rubber",
        "wood": "wood wooden", "fabric": "canvas fabric cloth woven knit knitted",
        "leather": "leather",
    },
    "marking": {
        "mountain": "mountain alpine", "flower": "flower floral", "animal": "cat dog paw",
        "bird": "bird crow eagle", "star": "star", "text": "printed name|initials|monogram",
    },
    "surface": {
        "smooth": "smooth glossy polished", "textured": "textured rough pebbled",
        "matte": "matte satin", "flexible": "flexible|padded|soft fabric|soft silicone|flexible rubber",
        "rigid": "hard shell|hard case|rigid|hard plastic",
    },
    "format": {
        "grid": "squared paper|squared graph|grid paper|graph paper|graph sheets",
        "ruled": "lined paper|ruled pages|ruled writing pages",
        "round": "round circular oval", "rectangular": "rectangular|oblong|box shaped|box-shaped",
        "square": "square",
    },
}
PENALTIES = {"color": 0.19, "fastener": 0.16, "material": 0.17, "marking": 0.19, "surface": 0.16, "format": 0.16}


def aliases(pattern):
    return pattern.split("|") if "|" in pattern else pattern.split()


PATTERNS = {
    group: {name: re.compile(r"\b(?:" + "|".join(re.escape(word) for word in aliases(pattern)) + r")\b")
            for name, pattern in values.items()}
    for group, values in ATTRIBUTES.items()
}


def describe(text):
    text = text.casefold()
    return {group: sorted(name for name, choices in values.items() if choices.search(text))
            for group, values in PATTERNS.items()}


def compare(left, right):
    left, right = left or {}, right or {}
    shared, conflicts = [], []
    for group in PATTERNS:
        first, second = set(left.get(group, ())), set(right.get(group, ()))
        if first and second:
            if first & second:
                shared.append(group)
            else:
                conflicts.append(group)
    return shared, conflicts
