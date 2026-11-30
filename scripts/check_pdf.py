"""Compare a typeset PDF with its translation manifest and render pages for review."""
import argparse
import re
from pathlib import Path

import pymupdf

from paper import inline, read_paper, text_fields


def compact(text):
    return re.sub(r"\s+", "", text)


def inspect(pdf, manifest, previews=None):
    expected = read_paper(manifest)
    errors = []
    chars, positions, images, links = [], [], [], set()
    if previews:
        previews.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(pdf) as doc:
        for index, page in enumerate(doc):
            lines = page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
            start = len(chars)
            for block in lines["blocks"]:
                for line in block["lines"]:
                    for span in line["spans"]:
                        for char in span["chars"]:
                            box = char["bbox"]
                            if box[1] > page.rect.height - 40 or char["c"].isspace():
                                continue
                            chars.append(char["c"])
                            positions.append((index, box[1], box[3]))
            if len(chars) == start:
                errors.append(f"Page {index+1}: no searchable body text")
            for span in page.get_texttrace():
                for code, gid, _, _ in span["chars"]:
                    if not gid and not chr(code).isspace():
                        errors.append(f"Page {index+1}: missing glyph U+{code:04X}")
            links.update(x["uri"] for x in page.get_links() if x.get("uri"))
            images.extend((index, image["bbox"]) for image in page.get_image_info())
            if previews:
                page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5), alpha=False).save(
                    previews / f"page-{index+1:03}.png")
        pages = len(doc)

    body = "".join(chars)
    en, zh = (compact(expected[k]) for k in ("english_title", "chinese_title"))
    if not body.startswith(en + zh):
        errors.append("First-page title missing, out of order, or interrupted")
    else:
        top = positions[:len(en)]
        bottom = positions[len(en):len(en)+len(zh)]
        if bottom[-1][0] != 0 or max(x[2] for x in top) > min(x[1] for x in bottom) + 1:
            errors.append("English title must be physically above the Chinese title on page 1")
    offset = len(en + zh) if body.startswith(en + zh) else 0
    figure_count = 0
    for number, block in enumerate(expected["blocks"], 1):
        kind = block["kind"]
        for field_index, field in enumerate(text_fields(block)):
            root = inline(field)
            needle = compact("".join(root.itertext()))
            if not needle:
                continue
            begin = body.find(needle, offset)
            if begin < 0:
                errors.append(f"Block {number} ({kind}): missing or reordered text: {needle[:55]}")
            else:
                offset = begin + len(needle)
                if kind == "figure" and field_index == 0 and figure_count < len(images):
                    page_no, image_box = images[figure_count]
                    caption = positions[begin:offset]
                    if (caption[0][0] != page_no or caption[-1][0] != page_no
                            or caption[0][1] < image_box[3] - 2):
                        errors.append(f"Figure {figure_count+1}: detached caption")
            for link in root.iter("link"):
                if link.attrib["href"] not in links:
                    errors.append(f"Block {number}: missing link {link.attrib['href']}")
        if kind == "figure":
            figure_count += 1
    if len(images) != figure_count:
        errors.append(f"Expected {figure_count} image placements, found {len(images)}")
    return pages, list(dict.fromkeys(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--render-dir", type=Path, help="Use a fresh directory for this review")
    args = parser.parse_args()
    pages, problems = inspect(args.pdf, args.manifest, args.render_dir)
    if problems:
        raise SystemExit("\n".join(problems))
    print(f"Verified {pages} pages against the manifest.")
