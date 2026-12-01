"""Reading-order candidates for native and OCR text blocks."""
import re
from collections import Counter
from dataclasses import dataclass

import pymupdf


HEADINGS = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+[A-Z]|abstract$|references$|acknowledg[e]?ments$|"
    r"(?:data|code) availability$|(?:CRediT )?authorship contribution statement$|"
    r"declaration of competing interest$)",
    re.IGNORECASE,
)
FIGURE_CAPTION = re.compile(r"^Fig(?:ure)?[. ]\s*\d+[a-z]?[ \t]*(?:[.:\n]|$)", re.IGNORECASE)
TABLE_CAPTION = re.compile(
    r"^Table[ \t]+(?P<number>[A-Z]?\d+[a-z]?|[IVXLCDM]+)"
    r"(?:(?P<continued>[ \t]*(?:[–—:\-][ \t]*)?(?:\(cont(?:inued|\.)\)|continued|cont\.))(?=[\s.:]|$)"
    r"|[ \t]*(?=[.:\n]|$))",
    re.IGNORECASE,
)
FOOTNOTE = re.compile(r"^([*†‡]+|[a-z0-9]{1,2}\.|[A-Za-z0-9]{1,2}\))\s+")
TERMINAL = re.compile(r"[.!?。！？][\s\"'”’\)\]]*$")


@dataclass
class Block:
    text: str
    rect: pymupdf.Rect
    kind: str = "paragraph"
    marks: tuple = ()
    footnote_mark: str = ""
    ocr: bool = False

    def display(self, page):
        return self.rect * page.rotation_matrix


def split_columns(page, lines):
    gutter = page.rect.width / 2
    # The PDF extractor can group short left and right lines at nearby heights.
    left, right = [], []
    for line in lines:
        rect = pymupdf.Rect(line["bbox"]) * page.rotation_matrix
        if rect.x1 <= gutter - 8:
            left.append(line)
        elif rect.x0 >= gutter + 7:
            right.append(line)
        else:
            return [lines]
    return [left, right] if left and right else [lines]


def native_blocks(page):
    """Retain native spelling and separate headings or columns fused in a block."""
    frames = page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
    blocks = []
    for frame in frames["blocks"]:
        for lines in split_columns(page, frame["lines"]):
            first = "".join(span["text"] for span in lines[0]["spans"]).strip()
            style = lines[0]["spans"][0]["flags"]
            letter_spaced = first.replace(" ", "").casefold()
            heading = (letter_spaced == "abstract" or
                       (len(first) <= 135 and HEADINGS.match(first)
                        and (style & 18 or not first[:1].isdigit())))
            groups = [lines[:1], lines[1:]] if heading and len(lines) > 1 else [lines]
            for index, group in enumerate(groups):
                text = "\n".join("".join(span["text"] for span in line["spans"]) for line in group).strip()
                if not text:
                    continue
                rect = pymupdf.Rect()
                marks = []
                for line in group:
                    rect |= pymupdf.Rect(line["bbox"])
                    for span in line["spans"]:
                        mark = span["text"].strip()
                        if span["flags"] & 1 and re.fullmatch(r"[*†‡]+|[A-Za-z0-9]", mark):
                            marks.append(mark)
                kind = "heading" if heading and index == 0 else "paragraph"
                if TABLE_CAPTION.match(text):
                    kind = "table"
                elif FIGURE_CAPTION.match(text):
                    kind = "figure"
                if page.number == 0 and (re.match(r"^(?:https://doi\.org/|Available online|©|Keywords:)", text)
                                         or text.replace(" ", "").casefold() == "articleinfo"):
                    kind = "meta"
                match = FOOTNOTE.match(text)
                mark = ""
                marker_is_symbol = match and match[1][0] in "*†‡"
                if (kind == "paragraph" and match and (rect * page.rotation_matrix).y0 > page.rect.height * 0.73
                        and (marker_is_symbol or group[0]["spans"][0]["size"] <= 9)):
                    kind, mark = "footnote", match[1].rstrip(".)")
                blocks.append(Block(text, rect, kind, tuple(marks), mark))
    return blocks


def margin_blocks(doc, pages):
    def at_margin(block, page):
        rect = block.display(page)
        return rect.y1 <= page.rect.height * 0.072 or rect.y0 >= page.rect.height * 0.943

    def key(block):
        return " ".join(block.text.split()).casefold()

    occurrences = Counter()
    for page, blocks in zip(doc, pages):
        occurrences.update({key(b) for b in blocks if at_margin(b, page) and b.kind != "footnote"})
    excluded = []
    for page, blocks in zip(doc, pages):
        removed = []
        for b in list(blocks):
            rect = b.display(page)
            number = (rect.y0 >= page.rect.height * 0.943 and b.text == str(page.number + 1)
                      and abs((rect.x0 + rect.x1) / 2 - page.rect.width / 2) < page.rect.width * 0.1)
            if number or (at_margin(b, page) and b.kind != "footnote" and occurrences[key(b)] > 1):
                blocks.remove(b)
                removed.append((b, "page_number" if number else "repeated_margin"))
        excluded.append(removed)
    return excluded


def column_order(page, blocks):
    """Find a two-column gutter and sort each band around spanning objects."""
    view = {id(block): block.display(page) for block in blocks}

    def box(block):
        return view[id(block)]

    def vertical(block):
        rect = box(block)
        return rect.y0, rect.x0

    notes = [b for b in blocks if b.kind == "footnote"]
    body = [b for b in blocks if b.kind != "footnote"]
    width = page.rect.width
    # Candidate gutters near the page centre. Support must come from real text in both columns.
    prose = [b for b in body if b.kind == "paragraph" and
             len(re.findall(r"[A-Za-z]{3,}", b.text)) >= 4]
    best = None
    for fraction in (0.5, 0.48, 0.52, 0.46, 0.54, 0.44, 0.56):
        gutter = width * fraction
        left = [box(b) for b in prose if box(b).x0 < gutter - 36 and box(b).x1 <= gutter + 2]
        right = [box(b) for b in prose if box(b).x0 >= gutter - 2 and box(b).x1 > gutter + 36]
        if not left or not right:
            continue
        overlap = min(max(r.y1 for r in left), max(r.y1 for r in right)) - max(
            min(r.y0 for r in left), min(r.y0 for r in right))
        if overlap < 3:
            continue
        rank = (min(len(left), len(right)), len(left) + len(right), -abs(fraction - 0.5))
        if best is None or rank > best[0]:
            best = rank, gutter
    if best is None:
        return [(b, "single") for b in sorted(body, key=vertical)] + [(b, "note") for b in notes], 1

    gutter = best[1]
    spanning = sorted([b for b in body if box(b).x0 < gutter - 5 and box(b).x1 > gutter + 5], key=vertical)
    narrow = sorted([b for b in body if b not in spanning], key=vertical)
    ordered = []
    start = 0
    for barrier in [*spanning, None]:
        limit = box(barrier).y0 if barrier is not None else float("inf")
        end = start
        while end < len(narrow) and box(narrow[end]).y0 < limit:
            end += 1
        band = narrow[start:end]
        ordered.extend((b, "left") for b in band if box(b).x0 < gutter - 5)
        ordered.extend((b, "right") for b in band if box(b).x0 >= gutter - 5)
        if barrier is not None:
            ordered.append((barrier, "spanning"))
        start = end
    if page.number == 0:
        # A wide abstract may sit to the right of a narrow keywords box.
        abstract = next((b for b, _ in ordered if b.text.replace(" ", "").casefold() == "abstract"), None)
        keywords = next((b for b, _ in ordered if b.text.startswith("Keywords:")), None)
        if abstract and keywords and box(keywords).x1 < box(abstract).x0:
            k = next(i for i, (b, _) in enumerate(ordered) if b is keywords)
            entry = ordered.pop(k)
            a = next(i for i, (b, _) in enumerate(ordered) if b is abstract)
            ordered.insert(a, entry)
    return ordered + [(b, "note") for b in sorted(notes, key=vertical)], 2


def is_prose(block):
    text = block.text.lstrip()
    return (block.kind == "paragraph" and not re.match(r"^\[\d+\]|^\(\d+\)", text)
            and len(re.findall(r"[A-Za-z]{3,}", text)) >= 4)


def continuation(tail, head):
    """Only combine conspicuous prose continuations, retaining both regions."""
    if tail.ocr or head.ocr or not (is_prose(tail) and is_prose(head)):
        return False
    end = tail.text.rstrip()
    if TERMINAL.search(end) or end[-1:] in ":;":
        return False
    start = head.text.lstrip().lstrip("‘“")
    return bool(re.match(r"^[a-z]+\b", start) or
                (re.match(r"^\d", start) and re.search(r"(?:\bwith|\bof|\bto|,)\s*$", end)))


def first_or_last_flow(ordered, reverse=False):
    for block, column in (reversed(ordered) if reverse else ordered):
        if block.kind in {"figure", "table", "footnote", "meta"}:
            continue
        if block.kind == "paragraph" and not is_prose(block) and not block.text.startswith("["):
            continue
        return block, column
    return None
