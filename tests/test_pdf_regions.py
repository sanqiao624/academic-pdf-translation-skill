"""Exercise composite PDF crops, equation numbering and visual verification."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_translation import audit
from check_pdf import inspect
from extract_source import fingerprint
from render_pdf import build


FIGURE = [60, 156, 480, 295]
EQUATION = [95, 385, 483, 453]


def make_source(path, annotation=False):
    with pymupdf.open() as source, pymupdf.open() as panel:
        p = source.new_page()
        p.insert_text((55, 74), "Composite figure and equation example", fontsize=16)
        p.insert_text((55, 136), "OUTSIDE THE FIGURE", fontsize=12)
        sample = panel.new_page(width=180, height=80)
        sample.draw_rect(sample.rect, color=None, fill=(0.8, 0.84, 0.88))
        sample.draw_circle((91, 43), 18, color=None, fill=(0.35, 0.5, 0.64))
        pix = sample.get_pixmap()
        p.insert_image((70, 181, 263, 269), pixmap=pix)
        p.insert_image((278, 181, 470, 269), pixmap=pix)
        p.insert_text((74, 176), "(a)")
        p.insert_text((282, 176), "(b)")
        p.draw_line((111, 192), (142, 218), color=(1, 0, 0), width=2.6)
        p.draw_line((227, 254), (255, 254), color=(0, 0, 0), width=2.3)
        p.insert_text((216, 249), "25 um", fontsize=9)
        p.insert_text((65, 313), "Fig. 1. Composite panels and scale bar.", fontsize=10)
        p.insert_text((55, 355), "The stress relation follows.", fontsize=11)
        p.insert_text((145, 419), "f(x) = ", fontsize=15)
        p.insert_text((260, 402), "a", fontsize=14)
        p.insert_text((270, 396), "2", fontsize=8)
        p.draw_line((243, 409), (290, 409), color=(0, 0, 0), width=1)
        p.insert_text((249, 429), "b - 1", fontsize=14)
        p.insert_text((451, 420), "(3)", fontsize=13)
        p.insert_text((55, 492), "The variables are defined below.", fontsize=11)
        if annotation:
            marker = p.add_freetext_annot(pymupdf.Rect(293, 193, 435, 220),
                                          "Visible annotation", fontsize=12,
                                          text_color=(1, 0.18, 0.2), fill_color=(1, 1, 0.65))
            marker.update()
        source.save(path)


class PDFRegionTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.directory = Path(work.name)
        self.source = self.directory / "original.pdf"
        self.output = self.directory / "translated.pdf"
        self.manifest = self.directory / "paper.json"
        self.paper = {
            "title_source_id": "title", "english_title": "Composite figure and equation example",
            "chinese_title": "组合图和公式示例",
            "blocks": [
                {"kind": "figure", "source_ids": ["figure"], "caption": "图 1　组合图与比例尺。",
                 "source_region": {"page": 1, "bbox": FIGURE}},
                {"kind": "paragraph", "source_ids": ["lead"], "text": "应力关系如下。"},
                {"kind": "equation", "source_ids": ["eq"], "width_pt": 360,
                 "source_region": {"page": 1, "bbox": EQUATION, "number": "(3)"}},
                {"kind": "paragraph", "source_ids": ["tail"], "text": "式中变量定义如下。"},
            ],
        }
        make_source(self.source)
        self.manifest.write_text(json.dumps(self.paper, ensure_ascii=False), encoding="utf-8")

    def render(self):
        build(self.manifest, self.output, source_pdf=self.source)

    def registry(self, doc):
        kind, target = doc.xref_get_key(doc.pdf_catalog(), "TranslationRegions")
        self.assertEqual(kind, "xref")
        return json.loads(doc.xref_stream(int(target.split()[0])))["placements"]

    def test_vector_composite_and_numbered_equation(self):
        self.render()
        pages, issues = inspect(self.output, self.manifest, self.directory / "preview", self.source)
        self.assertFalse(issues, issues)
        self.assertEqual(pages, 1)
        with pymupdf.open(self.output) as pdf:
            page = pdf[0]
            records = self.registry(pdf)
            if hasattr(page, "clip_to_rect"):
                self.assertEqual([r["mode"] for r in records.values()], ["vector", "vector"])
                visible = page.get_text()
                for label in ("(a)", "(b)", "25 um", "(3)"):
                    self.assertIn(label, visible)
                self.assertNotIn("OUTSIDE THE FIGURE", visible)
                self.assertEqual(len(page.get_image_info()), 2)
                self.assertTrue(any(d["color"] == (1.0, 0.0, 0.0) for d in page.get_drawings()))
            self.assertTrue(self.directory.joinpath("preview/page-001.png").is_file())

    def test_legacy_image_and_original_region_share_a_document(self):
        with pymupdf.open(self.source) as pdf:
            pdf[0].get_pixmap(clip=FIGURE).save(self.directory / "legacy.png")
        self.paper["blocks"].insert(2, {"kind": "figure", "caption": "图 2　独立图片。",
                                         "file": "legacy.png", "width_pt": 260})
        self.manifest.write_text(json.dumps(self.paper), encoding="utf-8")
        self.render()
        _, issues = inspect(self.output, self.manifest, source_pdf=self.source)
        self.assertFalse(issues, issues)

    def test_structured_tables_and_original_regions_share_the_pdf(self):
        self.paper["blocks"].append({
            "kind": "table", "caption": "表 1　样品数据。",
            "rows": [["样品", "性能", ""], ["编号", "硬度", "屈服强度"], ["A", "112", "425"]],
            "header_rows": 2, "spans": [[0,1,0,2]], "notes": ["注：用于排版测试。"],
        })
        self.manifest.write_text(json.dumps(self.paper, ensure_ascii=False), encoding="utf-8")
        self.render()
        _, issues = inspect(self.output, self.manifest, source_pdf=self.source)
        self.assertFalse(issues, issues)

    def test_visible_annotation_is_included(self):
        make_source(self.source, annotation=True)
        self.render()
        with pymupdf.open(self.output) as pdf:
            self.assertEqual(self.registry(pdf)["1"]["mode"], "raster")
        _, issues = inspect(self.output, self.manifest, source_pdf=self.source)
        self.assertFalse(issues, issues)

    def test_missing_number_is_rejected(self):
        self.paper["blocks"][2]["source_region"]["bbox"] = [95, 385, 440, 453]
        self.manifest.write_text(json.dumps(self.paper), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Equation number"):
            self.render()

    def test_blank_output_crop_is_detected(self):
        self.render()
        corrupt = self.directory / "blank.pdf"
        with pymupdf.open(self.output) as pdf:
            entry = self.registry(pdf)["1"]
            page = pdf[entry["page"]]
            page.draw_rect(entry["bbox"], color=None, fill=(1, 1, 1), overlay=True)
            pdf.save(corrupt)
        _, issues = inspect(corrupt, self.manifest, source_pdf=self.source)
        self.assertTrue(any("differs visibly" in issue for issue in issues), issues)

    def test_region_provenance_uses_inventory_coordinates(self):
        with pymupdf.open(self.source) as doc:
            page = doc[0]
            original = page.get_text("blocks")
            selectors = [("title", "title", original[0][:4], original[0][4]),
                         ("figure", "figure", FIGURE, None),
                         ("lead", "paragraph", page.search_for("The stress relation follows.")[0], "The stress relation follows."),
                         ("eq", "equation", EQUATION, None),
                         ("tail", "paragraph", page.search_for("The variables are defined below.")[0], "The variables are defined below.")]
        items = [{"id": uid, "kind": kind, "locations": [{"page": 1, "bbox": list(bbox),
                  **({"quote": quote} if quote else {"visual": True})}]}
                 for uid, kind, bbox, quote in selectors]
        inventory = {"reviewed": True, "pages": 1, "source_sha256": fingerprint(self.source), "items": items}
        self.assertFalse(audit(self.source, inventory, self.paper)["findings"])
        self.paper["blocks"][0]["source_region"]["bbox"] = [60, 156, 450, 295]
        findings = audit(self.source, inventory, self.paper)["findings"]
        self.assertTrue(any(issue["code"] == "source-region" for issue in findings))
