"""Compare a typeset PDF with its translation manifest and render pages for review."""
import argparse
import re
from pathlib import Path
from xml.sax.saxutils import escape

import pymupdf

from bilingual_pdf import paired_sources
from paper import inline, read_paper, region_specs, text_fields
from table_manifest import prepare_tables


def compact(text):
    return re.sub(r"\s+", "", text)


def inspect(pdf, manifest, previews=None, source_pdf=None, *, bilingual_inventory=None):
    expected = prepare_tables(read_paper(manifest))
    specs = region_specs(expected)
    sources = paired_sources(expected, bilingual_inventory, source_pdf)
    tables = {i: block for i, block in enumerate(expected["blocks"], 1)
              if block["kind"] == "table" and "header_rows" in block}
    errors, placements, table_bounds = [], {}, {}
    chars, positions, images, links = [], [], [], set()
    if previews:
        previews.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(pdf) as doc:
        if specs:
            if source_pdf is None:
                raise ValueError("Supply --source-pdf to verify the original regions")
            from pdf_regions import inspect_regions
            placements, errors = inspect_regions(doc, source_pdf, specs)
        if tables:
            from table_pdf import inspect_table_cells
            table_bounds, issues = inspect_table_cells(doc, tables)
            errors.extend(issues)
        for index, page in enumerate(doc):
            crops = [rect for p, rect in placements.values() if p == index]
            lines = page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
            start = len(chars)
            for block in lines["blocks"]:
                for line in block["lines"]:
                    for span in line["spans"]:
                        for char in span["chars"]:
                            box = char["bbox"]
                            if box[1] > page.rect.height - 40 or char["c"].isspace():
                                continue
                            center = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
                            if any(rect.contains(center) for rect in crops):
                                continue
                            chars.append(char["c"])
                            positions.append((index, box[1], box[3]))
            if len(chars) == start and not crops:
                errors.append(f"Page {index+1}: no searchable body text")
            for span in page.get_texttrace():
                for code, gid, origin, _ in span["chars"]:
                    if not gid and not chr(code).isspace():
                        if not any(rect.contains(origin) for rect in crops):
                            errors.append(f"Page {index+1}: missing glyph U+{code:04X}")
            links.update(x["uri"] for x in page.get_links() if x.get("uri"))
            images.extend((index, image["bbox"]) for image in page.get_image_info()
                          if not any(rect.intersects(pymupdf.Rect(image["bbox"])) for rect in crops))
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
    image_index, figure_count = 0, 0
    last_position, region_end = None, None
    for number, block in enumerate(expected["blocks"], 1):
        kind = block["kind"]
        visual = placements.get(number)
        if kind == "figure":
            figure_count += 1
            if number not in specs:
                if image_index < len(images):
                    page_no, bbox = images[image_index]
                    visual = page_no, pymupdf.Rect(bbox)
                image_index += 1
        if visual and number in specs:
            page_no, rect = visual
            if last_position and (page_no, rect.y0 + 2) < last_position:
                errors.append(f"Block {number}: original region is out of order")
            region_end = last_position = (page_no, rect.y1 - 2)
        table = table_bounds.get(number)
        first_note = (1 + len(block["rows"]) * len(block["rows"][0])) if table else None
        label, english = sources.get(number, ("", ""))
        fields = [(None, field) for field in (escape(label), english) if field]
        fields.extend(enumerate(text_fields(block)))
        for field_index, field in fields:
            root = inline(field)
            needle = compact("".join(root.itertext()))
            if not needle:
                continue
            begin = body.find(needle, offset)
            if begin < 0:
                errors.append(f"Block {number} ({kind}): missing or reordered text: {needle[:55]}")
            else:
                offset = begin + len(needle)
                first, last = positions[begin], positions[offset-1]
                if region_end is not None:
                    if (first[0], first[1]) < region_end:
                        errors.append(f"Block {number}: text precedes its original region")
                    region_end = None
                if number in sources and field_index in {None, 0} and last_position:
                    if (first[0], first[1] + 2) < last_position:
                        errors.append(f"Block {number}: bilingual text is out of reading order")
                last_position = (last[0], last[2])
                if table and field_index == 0:
                    top, _ = table
                    if last[0] != top[0] or last[2] > top[1] + 2:
                        errors.append(f"Table block {number}: detached caption")
                if first_note is not None and field_index is not None and field_index >= first_note:
                    end_page, end_y = table[1]
                    if (first[0], first[1] + 2) < (end_page, end_y):
                        errors.append(f"Table block {number}: note precedes its final row")
                if kind == "figure" and field_index in {None, 0} and visual:
                    page_no, image_box = visual
                    if first[0] != page_no or last[0] != page_no or first[1] < image_box.y1 - 2:
                        errors.append(f"Figure {figure_count}: detached caption")
            for link in root.iter("link"):
                if link.attrib["href"] not in links:
                    errors.append(f"Block {number}: missing link {link.attrib['href']}")
    if len(images) != image_index:
        errors.append(f"Expected {image_index} file-based image placements, found {len(images)}")
    return pages, list(dict.fromkeys(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--render-dir", type=Path, help="Use a fresh directory for this review")
    parser.add_argument("--source-pdf", type=Path, help="Original PDF for region verification")
    args = parser.parse_args()
    pages, problems = inspect(args.pdf, args.manifest, args.render_dir, args.source_pdf)
    if problems:
        raise SystemExit("\n".join(problems))
    print(f"Verified {pages} pages against the manifest.")
