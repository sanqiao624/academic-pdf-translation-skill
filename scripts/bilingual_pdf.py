"""Pair reviewed English source items with their translated PDF blocks."""
from itertools import groupby
import re
from xml.sax.saxutils import escape

from paper import inline


CAPTIONS = {
    "figure": re.compile(r"^Fig(?:ure)?\.?\s*[A-Za-z]?\d", re.IGNORECASE),
    "table": re.compile(r"^Table\s+[A-Za-z]?\d", re.IGNORECASE),
}


def reflow(text):
    return " ".join(re.sub(r"\u00ad\s*", "", text).split())


def native_styles(doc, location):
    """Align the source span baselines with the reviewed quotation."""
    quote = location.get("quote", "")
    expected = re.sub(r"[\s\u00ad]+", "", quote)
    if not expected or location.get("visual"):
        return [None] * len(expected)
    import pymupdf

    box = pymupdf.Rect(location["bbox"]) + (-1, -1, 1, 1)
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    blocks = doc[location["page"] - 1].get_text("dict", clip=box, flags=flags)["blocks"]
    characters, styles = [], []
    for block in blocks:
        for line in block["lines"]:
            spans = line["spans"]
            if not spans:
                continue
            base = max(spans, key=lambda span: (not span["flags"] & pymupdf.TEXT_FONT_SUPERSCRIPT,
                                                span["size"], len(span["text"])))
            for span in spans:
                style = None
                if span["flags"] & pymupdf.TEXT_FONT_SUPERSCRIPT:
                    style = "super"
                elif span["size"] < base["size"] * 0.95 and abs(line["dir"][1]) < 0.1:
                    offset = span["origin"][1] - base["origin"][1]
                    if abs(offset) > base["size"] * 0.1:
                        style = "sub" if offset > 0 else "super"
                text = re.sub(r"[\s\u00ad]+", "", span["text"])
                characters.append(text)
                styles.extend([style] * len(text))
    observed = "".join(characters)
    at = observed.find(expected)
    if at >= 0 and observed.find(expected, at + 1) < 0:
        return styles[at:at + len(expected)]
    return [None] * len(expected)


def source_markup(doc, locations):
    plain = reflow("\n".join(loc.get("quote", "") for loc in locations))
    styles = iter(style for location in locations for style in native_styles(doc, location))
    characters = ((char, None if char.isspace() else next(styles)) for char in plain)
    output = []
    for style, group in groupby(characters, key=lambda pair: pair[1]):
        escaped = escape("".join(char for char, _ in group))
        output.append(f"<{style}>{escaped}</{style}>" if style else escaped)
    return "".join(output)


def caption_locations(item):
    locations = item["locations"]
    if "caption_locations" in item:
        indices = item["caption_locations"]
        if (not isinstance(indices, list) or
                any(type(i) is not int or not 0 <= i < len(locations) for i in indices) or
                len(set(indices)) != len(indices)):
            raise ValueError(f"{item['id']}: invalid original caption locations")
        if any(not reflow(locations[i].get("quote", "")) for i in indices):
            raise ValueError(f"{item['id']}: supply the reviewed English caption wording")
        return [locations[i] for i in indices]
    pattern = CAPTIONS[item["kind"]]
    for location in locations:
        if pattern.match(reflow(location.get("quote", ""))):
            return [location]
    raise ValueError(f"{item['id']}: mark the reviewed English caption with caption_locations")


def linked_groups(blocks, records):
    final_block = {key: number for number, block in enumerate(blocks, 1)
                   for key in block.get("source_ids", [])}
    first = 1
    while first <= len(blocks):
        # Keep adjacent translations sharing a source ID in the same group.
        end, number = first, first
        ids = {}
        while number <= end:
            for key in blocks[number - 1].get("source_ids", []):
                ids[key] = records[key]
                end = max(end, final_block[key])
            number += 1
        yield first, blocks[first - 1:end], ids.values()
        first = end + 1


def paired_sources(paper, inventory, original):
    if inventory is None:
        return {}
    if original is None:
        raise ValueError("Supply the original PDF for bilingual typesetting and verification")
    import pymupdf

    records = {item["id"]: item for item in inventory["items"]}
    pairs = {}
    with pymupdf.open(original) as doc:
        for first, blocks, items in linked_groups(paper["blocks"], records):
            kind = blocks[0]["kind"]
            if not items or kind == "reference":
                continue
            pages = sorted({loc["page"] for item in items for loc in item["locations"]})
            label = "原文第 " + "、".join(map(str, pages)) + " 页"
            if kind in CAPTIONS:
                locations = [loc for item in items for loc in caption_locations(item)]
            else:
                locations = [loc for item in items if item["kind"] != "equation" for loc in item["locations"]]
            english = source_markup(doc, locations)
            if kind == "meta":
                target = " ".join("".join(inline(block["text"]).itertext())
                                  for block in blocks if block["kind"] == "meta")
                if reflow(target) == "".join(inline(english).itertext()):
                    english = ""
            pairs[first] = (label, english)
    return pairs
