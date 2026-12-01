"""Audit a reviewed manifest, typeset it and validate the resulting PDF."""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from audit_translation import audit
from check_pdf import inspect
from paper import read_paper
from render_pdf import build


def finish(original, inventory, manifest, output, *, previews=None, font=None, bilingual=False):
    if output.resolve() in {path.resolve() for path in (original, inventory, manifest)}:
        raise ValueError("Translation output must differ from every input file")
    source = json.loads(inventory.read_text(encoding="utf-8-sig"))
    report = audit(original, source, read_paper(manifest))
    if report["findings"]:
        details = []
        for issue in report["findings"]:
            pages = sorted({loc["page"] for loc in issue["locations"]})
            target = issue.get("target_path", issue["block"])
            details.append(f"{issue['source_id']} | original pages {pages} | target {target} | {issue['message']}")
        raise ValueError("Resolve translation audit findings before rendering:\n" + "\n".join(details))
    bilingual_inventory = source if bilingual else None
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix="translation-") as work:
        candidate = Path(work) / "candidate.pdf"
        build(manifest, candidate, font, source_pdf=original, bilingual_inventory=bilingual_inventory)
        pages, errors = inspect(candidate, manifest, previews, source_pdf=original,
                                bilingual_inventory=bilingual_inventory)
        if errors:
            raise ValueError("Resolve PDF verification findings:\n" + "\n".join(errors))
        os.replace(candidate, output)
    return pages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("inventory", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--render-dir", type=Path, help="Render each verified page for visual review")
    parser.add_argument("--font", help="Embeddable Chinese TrueType file")
    parser.add_argument("--bilingual", action="store_true",
                        help="Include the reviewed English text and original PDF page numbers")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".pdf":
        parser.error("Output must have the .pdf extension")
    try:
        pages = finish(args.original, args.inventory, args.manifest, args.output,
                       previews=args.render_dir, font=args.font, bilingual=args.bilingual)
    except (ValueError, KeyError, OSError) as error:
        parser.exit(1, f"{error}\n")
    print(f"Verified {pages} pages against the reviewed source and manifest. Inspect the pages before delivery.")


if __name__ == "__main__":
    main()
