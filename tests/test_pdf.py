"""Run with python -m unittest discover -s tests (ReportLab and PyMuPDF)."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from check_pdf import inspect
from render_pdf import build


class PaperTest(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.dir = Path(self.work.name)
        sample = ROOT / "examples" / "short-paper"
        self.manifest = self.dir / "translation.json"
        self.manifest.write_bytes((sample / self.manifest.name).read_bytes())
        (self.dir / "section.png").write_bytes((sample / "section.png").read_bytes())
        self.data = json.loads(self.manifest.read_text(encoding="utf-8"))
        self.pdf = self.dir / "paper.pdf"
        build(self.manifest, self.pdf)

    def test_fixture(self):
        pages, errors = inspect(self.pdf, self.manifest, self.dir / "review")
        self.assertFalse(errors, errors)
        self.assertEqual(len(list((self.dir / "review").glob("*.png"))), pages)

    def test_swapped_titles(self):
        swapped = copy.deepcopy(self.data)
        swapped["english_title"], swapped["chinese_title"] = swapped["chinese_title"], swapped["english_title"]
        alternate = self.dir / "swapped.json"
        alternate.write_text(json.dumps(swapped), encoding="utf-8")
        build(alternate, self.pdf)
        self.assertTrue(any("title" in e for e in inspect(self.pdf, self.manifest)[1]))

    def test_missing_title(self):
        altered = self.dir / "missing-title.pdf"
        with pymupdf.open(self.pdf) as doc:
            page = doc[0]
            boxes = page.search_for(self.data["english_title"])
            self.assertTrue(boxes)
            for box in boxes:
                page.add_redact_annot(box)
            page.apply_redactions()
            doc.save(altered)
        self.assertTrue(any("title" in e for e in inspect(altered, self.manifest)[1]))

    def test_missing_link(self):
        altered = self.dir / "missing-link.pdf"
        with pymupdf.open(self.pdf) as doc:
            for page in doc:
                for link in page.get_links():
                    page.delete_link(link)
            doc.save(altered)
        self.assertTrue(any("missing link" in e for e in inspect(altered, self.manifest)[1]))
