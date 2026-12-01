"""Save, resume and assemble reviewed sections of an academic PDF translation."""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from audit_translation import audit, validate_inventory
from extract_source import fingerprint
from translation_glossary import resolve_glossary


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def json_text(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def digest(data):
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def quote(item):
    return " ".join(" ".join(loc.get("quote", "").split()) for loc in item["locations"]).strip()


def plan_sections(items, starts):
    body = items[1:]
    if not body:
        raise ValueError("A resumable translation needs at least one content item")
    if starts is None:
        starts = [item["id"] for item in body if item["kind"] == "heading"]
    if set(starts) - {item["id"] for item in body}:
        raise ValueError("Each section start must be a non-title ID from the reviewed inventory")
    starts = set(starts) | {body[0]["id"]}
    boundaries = [i for i, item in enumerate(body) if item["id"] in starts] + [len(body)]
    sections = []
    for start, end in zip(boundaries, boundaries[1:]):
        group = body[start:end]
        sections.append({
            "id": f"section-{len(sections) + 1:03d}",
            "label": quote(group[0])[:100] if group[0]["kind"] == "heading" else group[0]["id"],
            "source_ids": [item["id"] for item in group],
            "pages": sorted({loc["page"] for item in group for loc in item["locations"]}),
        })
    return sections


def initialize(original, inventory, work, chinese_title, *, project=None, paper=None, starts=None):
    if work.exists():
        raise ValueError("Choose a new workspace directory or resume the existing one")
    if not chinese_title.strip():
        raise ValueError("Provide the reviewed Chinese title")
    source = read_json(inventory)
    items = validate_inventory(original, source)
    english_title = quote(items[0])
    if not english_title:
        raise ValueError("Record the reviewed English title in the source inventory")
    glossary = resolve_glossary(items, read_json(project) if project else {}, read_json(paper) if paper else {})
    state = {
        "version": 1, "original": str(original.resolve()), "source_sha256": source["source_sha256"],
        "inventory_digest": digest(source), "glossary_digest": digest(glossary),
        "title": {
            "english_title": english_title,
            "chinese_title": chinese_title.strip(),
            "title_source_id": items[0]["id"],
        },
        "sections": plan_sections(items, starts),
    }
    work.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=work.parent, prefix=".translation-") as temp:
        pending = Path(temp) / "workspace"
        pending.mkdir()
        (pending / "source-inventory.json").write_text(json_text(source), encoding="utf-8")
        (pending / "glossary.json").write_text(json_text(glossary), encoding="utf-8")
        with closing(sqlite3.connect(pending / "progress.sqlite3")) as db, db:
            db.execute("CREATE TABLE settings (data TEXT NOT NULL)")
            db.execute("INSERT INTO settings VALUES (?)", (json_text(state),))
            db.execute("CREATE TABLE approvals (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, blocks TEXT NOT NULL)")
        pending.rename(work)
    return TranslationWorkspace(work)


class TranslationWorkspace:
    def __init__(self, work, original=None):
        self.directory = work.resolve()
        self.database = self.directory / "progress.sqlite3"
        if not self.database.is_file():
            raise ValueError(f"No translation workspace at {work}")
        with closing(self._connect()) as db:
            self.state = json.loads(db.execute("SELECT data FROM settings").fetchone()[0])
        if self.state["version"] != 1:
            raise ValueError("Unsupported translation workspace version")
        self.original = original.resolve() if original else Path(self.state["original"])
        if not self.original.is_file():
            raise ValueError("Original PDF is unavailable. If moved, supply its new path with --original")
        if fingerprint(self.original) != self.state["source_sha256"]:
            raise ValueError("Original PDF differs from the one used to start this translation")
        self.source = read_json(self.directory / "source-inventory.json")
        self.glossary = read_json(self.directory / "glossary.json")
        if (digest(self.source) != self.state["inventory_digest"] or
                digest(self.glossary) != self.state["glossary_digest"]):
            raise ValueError("The reviewed inventory or glossary snapshot has changed. Start a new workspace for the revised inputs")
        self.sections = {section["id"]: section for section in self.state["sections"]}

    def _connect(self):
        return sqlite3.connect(self.database, timeout=30)

    def status(self):
        with closing(self._connect()) as db:
            revisions = dict(db.execute("SELECT id, revision FROM approvals"))
        sections = [{**section, "revision": revisions.get(key, 0),
                     "status": "approved" if key in revisions else "pending"}
                    for key, section in self.sections.items()]
        upcoming = next((section["id"] for section in sections if section["status"] == "pending"), None)
        return {
            "original": str(self.original),
            "inventory": str(self.directory / "source-inventory.json"),
            "glossary": str(self.directory / "glossary.json"),
            "finished_sections": len(revisions), "total_sections": len(sections),
            "next_section": upcoming, "sections": sections,
        }

    def next_section(self):
        key = self.status()["next_section"]
        if key is None:
            return {"complete": True}
        section = self.sections[key]
        selected = set(section["source_ids"])
        return {"section": section, "glossary": self.glossary,
                "items": [item for item in self.source["items"] if item["id"] in selected]}

    def _audit(self, blocks, section_ids=None):
        manifest = {**self.state["title"], "blocks": blocks}
        report = audit(self.original, self.source, manifest, section_ids=section_ids)
        if report["findings"]:
            rows = []
            for issue in report["findings"]:
                pages = sorted({loc["page"] for loc in issue["locations"]})
                target = issue.get("target_path", issue["block"])
                rows.append(f"{issue['code']} | {issue['source_id']} | pages {pages} | target {target} | {issue['message']}")
            raise ValueError("Resolve translation findings before saving:\n" + "\n".join(rows))
        return manifest

    def approve(self, key, draft, revision=None):
        if key not in self.sections:
            raise ValueError(f"Unknown section: {key}")
        if not isinstance(draft.get("blocks"), list) or not draft["blocks"]:
            raise ValueError("Provide a section draft with its translated blocks")
        blocks = draft["blocks"]
        self._audit(blocks, self.sections[key]["source_ids"])
        payload = json.dumps(blocks, ensure_ascii=False, sort_keys=True)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT revision, blocks FROM approvals WHERE id = ?", (key,)).fetchone()
            if current and current[1] == payload:
                return {"id": key, "revision": current[0], "status": "already approved"}
            if current and revision != current[0]:
                raise ValueError(f"{key} is already approved at revision {current[0]}. "
                                 "Supply that revision to apply a reviewed correction")
            if current is None and revision is not None:
                raise ValueError(f"{key} has no approved revision to replace")
            updated = (current[0] + 1) if current else 1
            db.execute("INSERT OR REPLACE INTO approvals VALUES (?, ?, ?)", (key, updated, payload))
        return {"id": key, "revision": updated, "status": "approved"}

    def merge(self):
        output = self.directory / "paper.json"
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            saved = dict(db.execute("SELECT id, blocks FROM approvals"))
            pending = set(self.sections) - saved.keys()
            if pending:
                raise ValueError("Finish the pending sections before merging: " + ", ".join(sorted(pending)))
            blocks = [block for key in self.sections for block in json.loads(saved[key])]
            manifest = self._audit(blocks)
            with TemporaryDirectory(dir=self.directory, prefix=".merge-") as temp:
                candidate = Path(temp) / "paper.json"
                candidate.write_text(json_text(manifest), encoding="utf-8")
                os.replace(candidate, output)
        return output


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("init", help="Open a new workspace with a reviewed inventory")
    for field in ("original", "inventory", "work"):
        new.add_argument(field, type=Path)
    new.add_argument("--title-zh", required=True)
    new.add_argument("--project-glossary", type=Path)
    new.add_argument("--paper-glossary", type=Path)
    new.add_argument("--start-at", action="append", metavar="SOURCE_ID",
                     help="Start a new section at this source ID, repeat to select all boundaries")
    for name, help_text in (
        ("status", "List approved and pending sections"),
        ("next", "Print the next pending section, its original evidence and glossary"),
        ("approve", "Audit and save a reviewed section"),
        ("merge", "Audit all sections and write the assembled paper.json"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("work", type=Path)
        command.add_argument("--original", type=Path, help="Location of the same PDF if it has moved")
        if name == "approve":
            command.add_argument("section")
            command.add_argument("draft", type=Path)
            command.add_argument("--revision", type=int, help="Replace the specified approved revision")
    args = parser.parse_args()
    try:
        if args.command == "init":
            work = initialize(args.original, args.inventory, args.work, args.title_zh,
                              project=args.project_glossary, paper=args.paper_glossary, starts=args.start_at)
            result = work.status()
        else:
            work = TranslationWorkspace(args.work, args.original)
            if args.command == "status":
                result = work.status()
            elif args.command == "next":
                result = work.next_section()
            elif args.command == "approve":
                result = work.approve(args.section, read_json(args.draft), args.revision)
            else:
                result = {"manifest": str(work.merge()), "inventory": str(work.directory / "source-inventory.json"),
                          "original": str(work.original)}
        print(json_text(result), end="")
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
