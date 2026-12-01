"""Draft a source inventory with original-page coordinates and reading order."""
import argparse
import hashlib
import json
from pathlib import Path

import pymupdf

from source_layout import TABLE_CAPTION, Block, column_order, continuation, first_or_last_flow, margin_blocks, native_blocks
from source_ocr import original_rect, read_region


def fingerprint(pdf):
    digest = hashlib.sha256()
    with pdf.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def coordinates(rect):
    return [round(value, 3) for value in rect]


def location(page, block):
    entry = {"page": page.number + 1, "bbox": coordinates(block.rect), "quote": block.text}
    if block.ocr:
        entry.update(visual=True, needs_review=True, method="ocr")
    return entry


def intersects_text(rect, native, ratio):
    return any((b.rect & rect).get_area() > rect.get_area() * ratio for b in native)


def captioned(rect, native, page):
    view = rect * page.rotation_matrix
    for block in native:
        if block.kind not in {"figure", "table"}:
            continue
        text = block.display(page)
        horizontal = min(view.x1, text.x1) - max(view.x0, text.x0)
        vertical = min(abs(view.y1 - text.y0), abs(text.y1 - view.y0))
        if horizontal > min(view.width, text.width) * 0.5 and vertical <= 23:
            return True
    return False


def route_page(page, native, selected, language):
    bounds = original_rect(page)
    images = [pymupdf.Rect(spec["bbox"]) & bounds for spec in page.get_image_info()]
    area = bounds.get_area()
    dominant = any(img.get_area() >= area * 0.5 for img in images)
    native_chars = sum(c.isalnum() for b in native if b.kind == "paragraph" for c in b.text)
    whole_page = (not native and bool(images or page.get_drawings())) or (dominant and native_chars < 30)
    suggested = [(bounds, "full_page")] if whole_page else []
    review_regions = []
    if not whole_page:
        for rect in images:
            if (rect.get_area() < area * 0.006 or captioned(rect, native, page)
                    or any(region.contains(rect) for region in selected)):
                continue
            view = rect * page.rotation_matrix
            if intersects_text(rect, native, 0.12):
                continue
            if view.width >= view.height * 2.8 and view.height <= page.rect.height * 0.16:
                suggested.append((rect, "raster_text_candidate"))
            elif rect.get_area() >= area * 0.013:
                review_regions.append({"bbox": coordinates(rect), "reason": "unclassified_raster_region"})

    blocks = list(native)
    regions = [
        {"bbox": coordinates(rect), "reason": reason, "status": "needs_review",
         "detail": "Inspect the original region. OCR requires explicit selection."}
        for rect, reason in suggested if not any(selection.contains(rect) for selection in selected)
    ]
    for rect in selected:
        result = {"bbox": coordinates(rect), "reason": "selected", "status": "needs_review"}
        regions.append(result)
        try:
            lines = list(read_region(page, rect, language))
        except RuntimeError as error:
            result["detail"] = str(error)
            continue
        if not lines:
            result["detail"] = "OCR found no lines. Inspect the original region."
            continue
        new = [Block(text, box, ocr=True) for text, box in lines
               if text.strip() and not box.is_empty and not intersects_text(box, blocks, 0.55)]
        blocks.extend(new)
        result["lines"] = len(new)
        if new:
            result["status"] = "recognized"
        else:
            result["detail"] = "Recognized lines overlap the existing text. Inspect the region."
    mode = ("scan" if whole_page else "mixed" if selected or suggested or review_regions
            else "text" if native else "empty")
    return blocks, {"page": page.number+1, "mode": mode, "ocr_regions": regions,
                    "visual_review_regions": review_regions}


def selected_regions(doc, entries):
    by_page = {}
    for entry in entries:
        number = entry["page"]
        if not isinstance(number, int) or not 1 <= number <= len(doc):
            raise ValueError(f"Invalid OCR page {number}")
        bounds = original_rect(doc[number-1])
        if entry.get("whole_page") is True and "bbox" not in entry:
            rect = bounds
        elif "bbox" in entry and "whole_page" not in entry:
            rect = pymupdf.Rect(entry["bbox"])
        else:
            raise ValueError(f"Select a bbox or whole_page for page {number}")
        if rect.is_empty or not bounds.contains(rect):
            raise ValueError(f"OCR rectangle lies outside page {number}")
        page_regions = by_page.setdefault(number, [])
        if any(rect.intersects(existing) for existing in page_regions):
            raise ValueError(f"OCR regions overlap on page {number}. Combine them into one selection.")
        page_regions.append(rect)
    return by_page


def table_candidates(items):
    """Flag source captions for review, including duplicate IDs and continuations."""
    groups = {}
    for item in items:
        if item["kind"] != "table":
            continue
        location = item["locations"][0]
        marker = TABLE_CAPTION.match(location["quote"])
        if not marker:
            continue
        number = marker["number"]
        group = groups.setdefault(number.casefold(), {"table_number": number, "locations": []})
        group["locations"].append({"source_id": item["id"], "page": location["page"],
                                   "continued": bool(marker["continued"])})
    return list(groups.values())


def extract(pdf, *, language="en-US", regions=()):
    records, layouts, empty_pages, joins = [], [], [], []
    entry_by_block = {}
    suppressed_ids = set()
    with pymupdf.open(pdf) as doc:
        selected = selected_regions(doc, regions)
        native = [native_blocks(page) for page in doc]
        excluded = margin_blocks(doc, native)
        previous = None
        for page, page_native, removed in zip(doc, native, excluded):
            blocks, info = route_page(page, page_native, selected.get(page.number+1, []), language)
            ordered, columns = column_order(page, blocks)
            info["columns"] = columns
            info["excluded_margin_blocks"] = [
                {**location(page, block), "reason": reason} for block, reason in removed
            ]
            layouts.append(info)
            if not blocks:
                empty_pages.append(page.number+1)
                previous = None
            for index, (block, column) in enumerate(ordered, 1):
                item = {"id": f"p{page.number+1}-b{index}", "kind": block.kind,
                        "locations": [location(page, block)]}
                entry_by_block[id(block)] = item
                records.append(item)
                if column == "note":
                    anchors = [b for b in blocks if block.footnote_mark in b.marks]
                    item["footnote_marker"] = block.footnote_mark
                    item["anchor_status"] = "matched" if len(anchors) == 1 else "needs_review"
                    if len(anchors) == 1:
                        item["anchor_source_id"] = entry_by_block[id(anchors[0])]["id"]

            def join(tail, head, scope):
                if not continuation(tail, head):
                    return
                current, following = entry_by_block[id(tail)], entry_by_block[id(head)]
                from_page = current["locations"][-1]["page"]
                current["locations"].extend(following["locations"])
                suppressed_ids.add(following["id"])
                entry_by_block[id(head)] = current
                joins.append({"source_id": current["id"], "scope": scope,
                              "from_page": from_page, "to_page": following["locations"][0]["page"],
                              "next_bbox": following["locations"][0]["bbox"], "review": True})
                for item in records:
                    if item.get("anchor_source_id") == following["id"]:
                        item["anchor_source_id"] = current["id"]

            first = first_or_last_flow(ordered)
            if previous and first:
                join(previous[0], first[0], "page")
            # A move from left to right in the same band can continue a paragraph.
            left_end = None
            for block, column in ordered:
                if column == "left" and first_or_last_flow([(block, column)]):
                    left_end = block
                elif column == "spanning" and block.kind not in {"figure", "table"}:
                    left_end = None
                elif column == "right" and left_end is not None and first_or_last_flow([(block, column)]):
                    join(left_end, block, "column")
                    left_end = None
            previous = first_or_last_flow(ordered, reverse=True)
            # Keep previous blocks alive while IDs are used for cross-page associations.
            entry_by_block = {id(previous[0]): entry_by_block[id(previous[0])]} if previous else {}

        items = [item for item in records if item["id"] not in suppressed_ids]
        return {
            "source_sha256": fingerprint(pdf), "pages": len(doc), "reviewed": False,
            "pages_without_text": empty_pages, "page_layout": layouts, "continuations": joins,
            "items": items, "table_candidates": table_candidates(items),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("--language", default="en-US", help="Windows OCR language tag")
    parser.add_argument("--ocr-regions", type=Path, help="Opt in to OCR for these explicitly selected page regions")
    args = parser.parse_args()
    regions = json.loads(args.ocr_regions.read_text(encoding="utf-8-sig")) if args.ocr_regions else []
    draft = extract(args.original, language=args.language, regions=regions)
    with args.inventory.open("x", encoding="utf-8") as stream:
        json.dump(draft, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(f"Draft: {len(draft['items'])} items, {len(draft['continuations'])} possible continuations.")
    pending = [p["page"] for p in draft["page_layout"]
               if any(r["status"] == "needs_review" for r in p["ocr_regions"])]
    if pending:
        print(f"Pages with regions awaiting visual review: {pending}")
    print("Review the inventory against every original page.")
