"""Create a draft source inventory from a searchable PDF."""
import argparse
import hashlib
import json
from pathlib import Path

import pymupdf


def fingerprint(pdf):
    digest = hashlib.sha256()
    with pdf.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def extract(pdf):
    records = []
    empty_pages = []
    with pymupdf.open(pdf) as doc:
        for page in doc:
            text_found = False
            blocks = page.get_text("blocks", sort=True)
            for index, block in enumerate(blocks, 1):
                quote = block[4].strip()
                if block[6] != 0 or not quote:
                    continue
                text_found = True
                records.append({
                    "id": f"p{page.number+1}-b{index}",
                    "kind": "paragraph",
                    "locations": [{
                        "page": page.number + 1,
                        "bbox": [round(x, 3) for x in block[:4]],
                        "quote": quote,
                    }],
                })
            if not text_found:
                empty_pages.append(page.number + 1)
        return {
            "source_sha256": fingerprint(pdf),
            "pages": len(doc),
            "reviewed": False,
            "pages_without_text": empty_pages,
            "items": records,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("inventory", type=Path)
    args = parser.parse_args()
    draft = extract(args.original)
    with args.inventory.open("x", encoding="utf-8") as stream:
        json.dump(draft, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(f"Draft has {len(draft['items'])} text blocks. Review it against every original page.")
    if draft["pages_without_text"]:
        print(f"Pages without extracted text: {draft['pages_without_text']}")
