"""Preserve verified original PDF regions and check their appearance."""
import json
from pathlib import Path

import pymupdf
from PIL import Image, ImageChops, ImageFilter, ImageStat

from extract_source import fingerprint
from source_ocr import original_rect


CATALOG_KEY = "TranslationRegions"


def source_box(source, spec):
    page_number = spec["page"]
    if type(page_number) is not int or not 1 <= page_number <= len(source):
        raise ValueError(f"Invalid original PDF page: {page_number}")
    page = source[page_number - 1]
    rect = pymupdf.Rect(spec["bbox"])
    if rect.is_empty or rect.is_infinite or not original_rect(page).contains(rect):
        raise ValueError(f"Source region lies outside original page {page_number}")
    if spec.get("number") and not page.search_for(spec["number"], clip=rect):
        raise ValueError(f"Equation number {spec['number']!r} not found in original region on page {page_number}")
    return page, rect * page.rotation_matrix


def pixels(page, rect, size):
    scale_x, scale_y = size[0] / rect.width, size[1] / rect.height
    matrix = pymupdf.Matrix(scale_x, 0, 0, scale_y, -rect.x0 * scale_x, -rect.y0 * scale_y)
    bmp = page.get_pixmap(matrix=matrix, clip=rect, alpha=False)
    img = Image.frombytes("RGB", (bmp.width, bmp.height), bmp.samples)
    if img.size == size and (bmp.x, bmp.y) == (0, 0):
        return img
    aligned = Image.new("RGB", size, "white")
    aligned.paste(img, (bmp.x, bmp.y))
    return aligned


def compare_appearance(original, crop, target, box, *, strict=False):
    factor = min(2, 900 / max(crop.width, crop.height))
    size = (max(4, round(crop.width * factor)), max(4, round(crop.height * factor)))
    a = pixels(original, crop, size)
    b = pixels(target, box, size)
    if strict:
        return ImageChops.difference(a, b).getbbox() is None
    # Transforming thin plot lines can change subpixel sampling at the output scale.
    blurred_a = a.filter(ImageFilter.GaussianBlur(2))
    blurred_b = b.filter(ImageFilter.GaussianBlur(2))
    difference = ImageStat.Stat(ImageChops.difference(blurred_a, blurred_b)).mean
    source_ink = sum(255 - channel for channel in ImageStat.Stat(blurred_a).mean)
    target_ink = sum(255 - channel for channel in ImageStat.Stat(blurred_b).mean)
    return ((source_ink < 0.05 or target_ink >= source_ink * 0.67)
            and sum(difference) <= max(0.38, source_ink * 0.18))


def put_region(target, source, page, clip, box):
    annotations = [a.rect for a in page.annots() or []]
    widgets = [w.rect for w in page.widgets() or []]
    has_overlay = any((rect * page.rotation_matrix).intersects(clip) for rect in annotations + widgets)
    # Clip the copy before wrapping it in a Form to omit page content outside the region.
    if not has_overlay and not page.rotation and hasattr(page, "clip_to_rect"):
        with pymupdf.open() as trimmed:
            trimmed.insert_pdf(source, from_page=page.number, to_page=page.number,
                               links=False, annots=False, widgets=False)
            crop = trimmed[0]
            crop.clip_to_rect(clip)
            crop = trimmed.reload_page(crop)
            if compare_appearance(page, clip, crop, clip, strict=True):
                target.show_pdf_page(box, trimmed, 0, clip=clip)
                return "vector"
    scale = min(5, 4500 / max(clip.width, clip.height))
    image = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False, annots=True)
    target.insert_image(box, pixmap=image, keep_proportion=False)
    return "raster"


def write_registry(doc, key, data):
    xref = doc.get_new_xref()
    doc.update_object(xref, "<<>>")
    doc.update_stream(xref, json.dumps(data).encode("utf-8"))
    doc.xref_set_key(doc.pdf_catalog(), key, f"{xref} 0 R")


def read_registry(doc, key):
    kind, value = doc.xref_get_key(doc.pdf_catalog(), key)
    return json.loads(doc.xref_stream(int(value.split()[0]))) if kind == "xref" else None


def insert_all(pdf, source_path, specs, placements):
    if specs.keys() != placements.keys():
        raise ValueError("The layout did not place every original region")
    with pymupdf.open(pdf) as doc, pymupdf.open(source_path) as source:
        entries = {}
        for number, spec in specs.items():
            page, clip = source_box(source, spec)
            index, coords = placements[number]
            target, box = doc[index], pymupdf.Rect(coords)
            mode = put_region(target, source, page, clip, box)
            entries[str(number)] = {"page": index, "bbox": coords, "mode": mode}
        write_registry(doc, CATALOG_KEY, {
            "source_sha256": fingerprint(Path(source_path)), "placements": entries
        })
        doc.saveIncr()


def inspect_regions(doc, source_path, specs):
    registry = read_registry(doc, CATALOG_KEY)
    if registry is None:
        return {}, ["PDF is missing the original-region placement records"]
    if registry["source_sha256"] != fingerprint(Path(source_path)):
        return {}, ["Original PDF does not match the one used to typeset the regions"]
    items = registry["placements"]
    errors, positions = [], {}
    if {str(number) for number in specs} != items.keys():
        errors.append("Original-region placement count or block IDs differ from the manifest")
    with pymupdf.open(source_path) as source:
        for number, spec in specs.items():
            item = items.get(str(number))
            if item is None:
                continue
            index, box = item["page"], pymupdf.Rect(item["bbox"])
            if not (0 <= index < len(doc) and doc[index].rect.contains(box) and not box.is_empty):
                errors.append(f"Block {number}: invalid region placement")
                continue
            page, clip = source_box(source, spec)
            target = doc[index]
            positions[number] = index, box
            if not compare_appearance(page, clip, target, box):
                errors.append(f"Block {number}: output crop differs visibly from original page {spec['page']}")
            if item["mode"] == "vector":
                forms = [pymupdf.Rect(bounds) * target.transformation_matrix
                         for _, _, owner, bounds in target.get_xobjects() if owner == 0]
                if not any(max(abs(a-b) for a,b in zip(box, form)) < 2 for form in forms):
                    errors.append(f"Block {number}: missing original PDF object at its placement")
                if spec.get("number") and not target.search_for(spec["number"], clip=box + (-1,-1,1,1)):
                    errors.append(f"Block {number}: equation number {spec['number']} not found")
    return positions, errors
