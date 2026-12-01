import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys
import unittest

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from finish_pdf import finish
from translation_workspace import TranslationWorkspace, initialize, json_text, read_json

EXAMPLE = ROOT / "examples" / "short-paper"


class TranslationWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.directory = self.root / "translation"
        self.original = EXAMPLE / "source.pdf"
        self.inventory = EXAMPLE / "source-inventory.json"
        self.manifest = read_json(EXAMPLE / "translation.json")
        self.project = self.root / "project.json"
        self.project.write_text(json_text({"terms": [
            {"english": "microhardness", "chinese": "硬度"},
            {"english": "scale bar", "chinese": "比例尺"},
        ]}), encoding="utf-8")
        self.term = self.root / "paper-terms.json"
        evidence = {"source_id": "p1-b6", "quote": "microhardness is 112"}
        self.term.write_text(json_text({"terms": [
            {"english": "Microhardness", "chinese": "显微硬度", "definition": evidence,
             "uses": [evidence]},
        ]}), encoding="utf-8")
        self.work = initialize(self.original, self.inventory, self.directory, self.manifest["chinese_title"],
                               project=self.project, paper=self.term)

    def draft(self, section):
        scope = set(self.work.sections[section]["source_ids"])
        return {"blocks": [block.copy() for block in self.manifest["blocks"]
                           if scope.intersection(block.get("source_ids", []))]}

    def test_resume_after_process_restart_and_merge_exact_blocks(self):
        first = self.work.status()["next_section"]
        draft_file = self.root / "section.json"
        draft_file.write_text(json_text(self.draft(first)), encoding="utf-8")
        cli = [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "translation_workspace.py")]
        subprocess.run([*cli, "approve", str(self.directory), first, str(draft_file)],
                       check=True, capture_output=True)
        env = {**os.environ, "PYTHONIOENCODING": "gbk"}
        info = json.loads(subprocess.check_output([*cli, "next", str(self.directory)],
                                                  encoding="utf-8", env=env))
        self.assertNotEqual(info["section"]["id"], first)
        self.assertEqual(info["glossary"]["terms"][0]["chinese"], "显微硬度")
        self.assertEqual(info["glossary"]["terms"][0]["definition"]["page"], 1)
        resumed = TranslationWorkspace(self.directory)
        with self.assertRaisesRegex(ValueError, "pending sections"):
            resumed.merge()
        for key in list(resumed.sections)[1:]:
            resumed.approve(key, self.draft(key))
        self.assertEqual(read_json(resumed.merge()), self.manifest)
        self.assertEqual(resumed.next_section(), {"complete": True})

    def test_scope_evidence_and_conflicting_revision(self):
        key = next(key for key, value in self.work.sections.items() if "p1-b6" in value["source_ids"])
        bad = self.draft(key)
        for block in bad["blocks"]:
            if "p1-b6" in block["source_ids"]:
                block["text"] = block["text"].replace("显微硬度", "硬度")
        with self.assertRaisesRegex(ValueError, r"p1-b6.*pages \[1\].*显微硬度"):
            self.work.approve(key, bad)
        valid = self.draft(key)
        extra = self.draft(self.work.status()["next_section"])
        with self.assertRaisesRegex(ValueError, "outside-section"):
            self.work.approve(key, {"blocks": valid["blocks"] + extra["blocks"]})
        valid = self.draft(key)
        self.assertEqual(self.work.approve(key, valid)["revision"], 1)
        self.assertEqual(self.work.approve(key, valid)["status"], "already approved")
        corrected = self.draft(key)
        corrected["blocks"][0]["text"] += "（复核措辞）"
        with self.assertRaisesRegex(ValueError, "already approved"):
            self.work.approve(key, corrected)
        self.assertEqual(self.work.approve(key, corrected, revision=1)["revision"], 2)

    def test_concurrent_retry_keeps_a_single_approval(self):
        key = self.work.status()["next_section"]
        draft = self.draft(key)
        draft_file = self.root / "concurrent.json"
        draft_file.write_text(json_text(draft), encoding="utf-8")
        args = [sys.executable, str(ROOT / "scripts" / "translation_workspace.py"), "approve",
                str(self.directory), key, str(draft_file)]

        def submit(_):
            return json.loads(subprocess.check_output(args, encoding="utf-8"))

        with ThreadPoolExecutor(max_workers=2) as workers:
            approvals = list(workers.map(submit, range(2)))
        self.assertEqual(sorted(result["status"] for result in approvals), ["already approved", "approved"])
        self.assertEqual(self.work.status()["finished_sections"], 1)

    def test_source_and_saved_inputs_detect_changes(self):
        moved = self.root / "moved.pdf"
        moved.write_bytes(self.original.read_bytes())
        self.assertEqual(TranslationWorkspace(self.directory, moved).original, moved)
        moved.write_bytes(moved.read_bytes() + b"\n% different version\n")
        with self.assertRaisesRegex(ValueError, "Original PDF differs"):
            TranslationWorkspace(self.directory, moved)
        self.project.write_text(json_text({"terms": []}), encoding="utf-8")
        self.assertEqual(TranslationWorkspace(self.directory).glossary["terms"][0]["chinese"], "显微硬度")
        for name in ("source-inventory.json", "glossary.json"):
            snapshot = self.directory / name
            data = read_json(snapshot)
            snapshot.write_text(json_text({**data, "changed": True}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "snapshot has changed"):
                TranslationWorkspace(self.directory)
            snapshot.write_text(json_text(data), encoding="utf-8")


class BilingualPDFTests(unittest.TestCase):
    def test_preserves_native_english_baselines_and_single_figure_table(self):
        with TemporaryDirectory() as directory:
            work = Path(directory)
            original = EXAMPLE / "source.pdf"
            inventory = EXAMPLE / "source-inventory.json"
            manifest = EXAMPLE / "translation.json"
            for mode, name in ((False, "zh"), (True, "bilingual")):
                finish(original, inventory, manifest, work / f"{name}.pdf", bilingual=mode)
            with pymupdf.open(work / "zh.pdf") as doc:
                self.assertNotIn("The labelled phase", "".join(page.get_text() for page in doc))
            with pymupdf.open(work / "bilingual.pdf") as doc:
                raw = "".join(page.get_text() for page in doc)
                self.assertLess(raw.index("The labelled phase"), raw.index("将所标相"))
                self.assertEqual(raw.count("Fig. 1. Schematic aluminium cross section"), 1)
                self.assertEqual(raw.count("Table 1. Illustrative records."), 1)
                self.assertEqual(sum(len(page.get_image_info()) for page in doc), 1)
                lines = [line for page in doc for block in page.get_text("dict")["blocks"]
                         for line in block.get("lines", [])]
                chemical = next(line["spans"] for line in lines
                                if any("The labelled phase" in span["text"] for span in line["spans"]))
                base = chemical[0]["origin"][1]
                self.assertGreater(next(s["origin"][1] for s in chemical if s["text"] == "2"), base)
                self.assertLess(next(s["origin"][1] for s in chemical if s["text"] == "14"), base)

    def test_links_one_cross_page_english_passage_to_two_translated_blocks(self):
        from extract_source import fingerprint
        with TemporaryDirectory() as directory:
            work = Path(directory)
            original = work / "original.pdf"
            with pymupdf.open() as doc:
                page = doc.new_page()
                page.insert_text((55, 65), "Article title")
                page.insert_text((55, 95), "One paragraph starts here")
                page = doc.new_page()
                page.insert_text((55, 65), "and ends on the second page.")
                doc.save(original)

            with pymupdf.open(original) as doc:
                def location(page, text):
                    return {"page": page, "bbox": list(doc[page - 1].search_for(text)[0]), "quote": text}

                source = {"source_sha256": fingerprint(original), "reviewed": True, "pages": 2,
                          "items": [
                              {"id": "title", "kind": "title", "locations": [location(1, "Article title")]},
                              {"id": "text", "kind": "paragraph", "locations": [
                                  location(1, "One paragraph starts here"),
                                  location(2, "and ends on the second page."),
                              ]},
                          ]}
            paper = {"english_title": "Article title", "chinese_title": "论文标题", "title_source_id": "title",
                     "blocks": [{"kind": "paragraph", "source_ids": ["text"], "text": text}
                                for text in ("本段由此开始。", "本段在第二页结束。")]}
            for name, data in (("source", source), ("paper", paper)):
                (work / f"{name}.json").write_text(json_text(data), encoding="utf-8")
            output = work / "bilingual.pdf"
            finish(original, work / "source.json", work / "paper.json", output, bilingual=True)
            with pymupdf.open(output) as doc:
                text = doc[0].get_text()
            self.assertIn("原文第 1、2 页", text)
            self.assertEqual(text.count("One paragraph starts here"), 1)
            self.assertLess(text.index("and ends on the second page."), text.index("本段由此开始。"))
            self.assertLess(text.index("本段由此开始。"), text.index("本段在第二页结束。"))
