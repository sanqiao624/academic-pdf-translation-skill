"""Audit a translation manifest against a reviewed source inventory."""
import argparse
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

import pymupdf

from extract_source import fingerprint
from paper import inline, read_paper, text_fields


KINDS = {
    "title": {"title"}, "meta": {"meta"}, "heading": {"heading"},
    "paragraph": {"paragraph"}, "equation": {"paragraph"},
    "figure": {"figure"}, "table": {"table"}, "footnote": {"note"},
    "reference": {"reference"},
}


def compact(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", text)).replace("\u00ad", "")


def plain(text):
    return "".join(inline(text).itertext())


def citations(text):
    found = set()
    for match in re.finditer(r"\[([\d,; \t\n\r–—-]+)\]", text):
        for part in re.split(r"[,;]", match[1]):
            bits = re.split(r"\s*[-–—]\s*", part.strip())
            if not all(bit.isdecimal() for bit in bits):
                continue
            numbers = list(map(int, bits))
            if len(numbers) == 1:
                found.add(numbers[0])
            elif 0 <= numbers[1] - numbers[0] <= 500:
                found.update(range(numbers[0], numbers[1] + 1))
    return found


def validate_inventory(pdf, inventory):
    if inventory.get("reviewed") is not True:
        raise ValueError("Review the draft against the original PDF before setting reviewed to true")
    if inventory.get("source_sha256") != fingerprint(pdf):
        raise ValueError("Source inventory belongs to a different PDF")
    items = inventory["items"]
    seen = set()
    with pymupdf.open(pdf) as doc:
        if inventory["pages"] != len(doc):
            raise ValueError("Source inventory page count differs from PDF")
        for item in items:
            item_id = item["id"]
            if not isinstance(item_id, str) or not item_id.strip() or item_id in seen:
                raise ValueError(f"Invalid or repeated source ID: {item_id!r}")
            seen.add(item_id)
            if item["kind"] not in KINDS or not item["locations"]:
                raise ValueError(f"{item_id}: supply a source kind and a location")
            for location in item["locations"]:
                page = location["page"]
                if not isinstance(page, int) or not 1 <= page <= len(doc):
                    raise ValueError(f"{item_id}: invalid source page {page}")
                x0, y0, x1, y1 = location["bbox"]
                box = pymupdf.Rect(x0, y0, x1, y1)
                if box.is_empty or not doc[page - 1].rect.contains(box):
                    raise ValueError(f"{item_id}: invalid page {page} rectangle")
                quote = location.get("quote", "")
                if location.get("visual") is True:
                    # Visual evidence, for example scanned text or a chart, is reviewed on the page.
                    continue
                box += (-1, -1, 1, 1)
                extracted = doc[page - 1].get_text(clip=box, sort=False)
                if not compact(quote) or compact(quote) not in compact(extracted):
                    raise ValueError(f"{item_id}: quote not found at its location on source page {page}")
    titles = [item for item in items if item["kind"] == "title"]
    if len(titles) != 1 or items[0] != titles[0]:
        raise ValueError("Place one title first in the source inventory")
    return items


def target_text(block, path):
    if path is None:
        return "\n".join(plain(text) for text in text_fields(block))
    value = block
    for part in path:
        value = value[part]
    if not isinstance(value, str):
        raise ValueError("Target field must refer to a text value")
    return plain(value)


def audit(pdf, inventory, paper):
    items = validate_inventory(pdf, inventory)
    records = {item["id"]: item for item in items}
    order = {item["id"]: index for index, item in enumerate(items)}
    linked = defaultdict(list)
    findings = []
    used_text = set()
    conflict_notes = defaultdict(list)

    def finding(code, item_id, message, block=None, source_quote=None, target=None):
        locations = records.get(item_id, {}).get("locations", [])
        findings.append({
            "code": code, "source_id": item_id, "locations": locations,
            "block": block, "message": message,
            "source_quote": source_quote if source_quote is not None else
                " ".join(loc.get("quote", "") for loc in locations)[:420],
            "translation": target,
        })

    title = items[0]
    title_text = "\n".join(loc.get("quote", "") for loc in title["locations"])
    original_title = " ".join(unicodedata.normalize("NFC", title_text).split())
    translated_title = " ".join(unicodedata.normalize("NFC", paper["english_title"]).split())
    if paper.get("title_source_id") != title["id"] or translated_title != original_title:
        finding("title", title["id"], "English title differs from the reviewed source title",
                target=paper["english_title"])
    linked[title["id"]].append((None, None))

    # Reuse a source ID across adjacent translated blocks for a legitimate split.
    previous = []
    frontier = 0
    for number, block in enumerate(paper["blocks"], 1):
        actual = target_text(block, None)
        source_ids = block.get("source_ids", [])
        if block.get("editorial") is True and block["kind"] == "note" and not source_ids and actual.strip():
            for conflict_id in block.get("addresses_conflicts", []):
                conflict_notes[conflict_id].append(number)
            continue
        if not isinstance(source_ids, list) or not all(isinstance(i, str) for i in source_ids):
            raise ValueError(f"Translation block {number}: source_ids must be a list of IDs")
        if not source_ids or not actual.strip():
            finding("unmapped", None, "Unmapped or empty translation block", number, target=actual[:420])
            continue
        signature = (tuple(source_ids), compact(actual))
        if signature in used_text:
            finding("duplicate", source_ids[0], "Repeated translation for the same source IDs", number,
                    target=actual[:420])
        used_text.add(signature)
        if len(source_ids) != len(set(source_ids)):
            finding("duplicate-id", source_ids[0], "Repeated ID within a translation block", number)
        positions = []
        for item_id in dict.fromkeys(source_ids):
            item = records.get(item_id)
            if item is None:
                finding("unknown-id", item_id, "Source ID is absent from the original inventory", number)
            elif block["kind"] not in KINDS[item["kind"]]:
                finding("wrong-kind", item_id, "Source and translation block types do not correspond", number)
            else:
                position = order[item_id]
                positions.append(position)
                if position <= frontier and item_id not in previous:
                    finding("order", item_id, "Source ID is repeated non-consecutively or out of order", number)
                linked[item_id].append((number, block))
        if positions:
            if positions != list(range(positions[0], positions[0] + len(positions))):
                finding("merge", source_ids[0], "Merged source IDs must follow adjacent source items", number)
            frontier = max(frontier, *positions)
        previous = source_ids

    for item in items[1:]:
        item_id = item["id"]
        blocks = linked[item_id]
        if not blocks:
            finding("missing", item_id, "No corresponding translated content")
            continue
        source = "\n".join(loc.get("quote", "") for loc in item["locations"])
        combined = "\n".join(target_text(block, None) for _, block in blocks)
        if "citations" in item:
            expected_citations = set(item["citations"])
        elif item["kind"] in {"paragraph", "footnote", "equation"}:
            expected_citations = citations(source)
        else:
            expected_citations = set()
        missing = expected_citations - citations(combined)
        indices = [number for number, _ in blocks]
        if missing:
            finding("citation", item_id, f"Missing citations: {sorted(missing)}", indices,
                    target=combined[:420])
        for check in item.get("checks", []):
            source_quote = check["source_quote"]
            choices = [compact(phrase) for phrase in check["accepted"]]
            if not compact(source_quote) or compact(source_quote) not in compact(source):
                raise ValueError(f"{item_id}: evidence check does not quote the reviewed source")
            if not choices or not all(choices):
                raise ValueError(f"{item_id}: evidence check needs an accepted wording")
            path = check.get("target_path")
            try:
                observed = "\n".join(target_text(block, path) for _, block in blocks)
            except (IndexError, KeyError, TypeError, ValueError):
                finding("target-field", item_id, f"Missing target field: {path}", indices, source_quote)
                continue
            normalized = compact(observed)
            matches = (normalized in choices if check.get("exact") else
                       any(choice in normalized for choice in choices))
            if not matches:
                finding("evidence", item_id, check["label"], indices, source_quote, observed[:420])
    conflicts = []
    known_conflicts = set()
    for conflict in inventory.get("conflicts", []):
        key = conflict["id"]
        ids = conflict["source_ids"]
        if key in known_conflicts or len(set(ids)) < 2 or any(uid not in records for uid in ids):
            raise ValueError(f"{key}: a source conflict needs a unique ID and two known source items")
        known_conflicts.add(key)
        if not conflict_notes[key]:
            finding("conflict-note", ids[0], conflict["summary"])
            findings[-1]["locations"] = [
                loc for uid in ids for loc in records[uid]["locations"]
            ]
        conflicts.append({**conflict, "translation_note_blocks": conflict_notes[key]})
    unknown_conflicts = conflict_notes.keys() - known_conflicts
    if unknown_conflicts:
        raise ValueError(f"Unknown source conflicts in translator notes: {sorted(unknown_conflicts)}")
    return {
        "source_conflicts": conflicts,
        "source_items": len(items), "translation_blocks": len(paper["blocks"]),
        "evidence_checks": sum(len(item.get("checks", [])) for item in items),
        "findings": findings,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        inventory = json.loads(args.inventory.read_text(encoding="utf-8-sig"))
        report = audit(args.original, inventory, read_paper(args.manifest))
    except (ValueError, KeyError, TypeError, OSError) as error:
        parser.exit(2, f"Audit input error: {error}\n")
    if args.report:
        if args.report.resolve() in {p.resolve() for p in (args.original, args.inventory, args.manifest)}:
            parser.error("Report path must differ from the input paths")
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for issue in report["findings"]:
        pages = sorted({loc["page"] for loc in issue["locations"]})
        print(f"{issue['code']} | source {issue['source_id']} | pages {pages} | "
              f"translation blocks {issue['block']} | {issue['message']}")
        if issue["source_quote"]:
            print(f"  Source: {issue['source_quote']}")
        if issue["translation"]:
            print(f"  Translation: {issue['translation']}")
    for conflict in report["source_conflicts"]:
        print(f"Source conflict {conflict['id']}: {conflict['summary']}; "
              f"translator note blocks {conflict['translation_note_blocks']}")
    print(f"Audited {report['source_items']} source items, {report['translation_blocks']} translation "
          f"blocks and {report['evidence_checks']} evidence checks: {len(report['findings'])} findings.")
    return bool(report["findings"])


if __name__ == "__main__":
    raise SystemExit(main())
