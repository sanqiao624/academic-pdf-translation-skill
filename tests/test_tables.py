"""Generate a two-page source table and check reflow, provenance, and corruption."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_translation import audit
from check_pdf import inspect
from extract_source import extract, fingerprint
from finish_pdf import finish
from pdf_regions import read_registry
from render_pdf import build
from table_manifest import prepare_tables
from table_pdf import TABLE_KEY


TITLE = "Illustrative properties table"
COLUMNS = ["specimen", "hardness", "yield", "rate"]
HEADER = [["批次", "力学性能", "", "扩散系数变化量"], ["", "硬度 HV<sub>0.2</sub>", "屈服强度 MPa", "m<super>2</super>/s"]]
HEADER_SPANS = [[0, 0, 1, 0], [0, 1, 0, 2]]
FIRST = "231.4"
SECOND = "451.6"


def create_example(directory):
    source, inventory_path, manifest = (directory / name for name in ("source.pdf", "source.json", "paper.json"))
    with pymupdf.open() as doc:
        regions, source_rows, data_fragments = [], [], []
        for index in range(2):
            page = doc.new_page()
            if index == 0:
                page.insert_text((48, 52), TITLE, fontsize=15)
                regions.append({"page": 1, "bbox": list(page.search_for(TITLE)[0]), "quote": TITLE})
            caption = "Table 2 (continued)" if index else "Table 2. Illustrative properties"
            page.insert_text((48, 100), caption, fontsize=12)
            source_rows.append({"page": index+1, "bbox": list(page.search_for(caption)[0]), "quote": caption})
            for x, label in [(52, "Batch"), (176, "Properties"), (403, "Change in diffusivity")]:
                page.insert_text((x, 125), label, fontsize=10)
            for x, label in [(176, "Hardness HV0.2"), (290, "Yield MPa"), (403, "m2/s")]:
                page.insert_text((x, 142), label, fontsize=10)
            fragment_rows = []
            for local_row in range(21):
                row = index*21 + local_row
                hardness = FIRST if row == 21 else f"{220+row}.3"
                strength = SECOND if row == 21 else f"{433+row}.7"
                batch = ("Group B" if index else "Group A") if local_row == 0 else "" if local_row == 1 else f"S{row+1}"
                y = 165+24*local_row
                for x, value in [(52, batch), (176, hardness), (290, strength), (403, "−1.08")]:
                    page.insert_text((x, y), value.replace("−","-"), fontsize=10)
                fragment_rows.append([batch.replace("Group ", "组 "), hardness, strength, "-1.08"])
            data_fragments.append(fragment_rows)
            if index == 1:
                for value in (FIRST, SECOND):
                    box, = page.search_for(value)
                    source_rows.append({"page": 2, "bbox": list(box), "quote": value})
                page.insert_text((48, 700), "a. Values give an illustrative test only.", fontsize=10)
                source_rows.append({"page": 2, "bbox": list(page.search_for("a. Values give an illustrative test only.")[0]),
                                    "quote": "a. Values give an illustrative test only."})
        doc.save(source)
    table = {
        "kind": "table",
        "source_ids": ["table-2"],
        "table_number": "2",
        "caption": "表 2　性能记录示例",
        "column_widths": [1.10, 1.55, 1.35, 1.10],
        "fragments": [
            {"page": index+1, "table_number": "2", **({"continued": True} if index else {}),
             "columns": COLUMNS, "rows": HEADER + rows, "header_rows": 2,
             "spans": HEADER_SPANS + [[2, 0, 3, 0]],
             "notes": ["注 a：表内数值用于测试。"] if index else []}
            for index, rows in enumerate(data_fragments)
        ],
    }
    source_inventory = {
        "reviewed": True, "pages": 2, "source_sha256": fingerprint(source),
        "items": [
            {"id": "title", "kind": "title", "locations": regions},
            {"id": "table-2", "kind": "table", "locations": source_rows,
             "checks": [
                 {"source_quote": n, "source_location": 2 + offset, "accepted": [n],
                  "label": name, "target_path": ["rows", 23, offset + 1], "exact": True}
                 for offset, (n, name) in enumerate([(FIRST, "Group B hardness"), (SECOND, "Group B yield strength")])
             ]},
        ],
    }
    paper = {"title_source_id": "title", "english_title": TITLE, "chinese_title": "跨页表格排版示例", "blocks": [table]}
    inventory_path.write_text(json.dumps(source_inventory, ensure_ascii=False), encoding="utf-8")
    manifest.write_text(json.dumps(paper, ensure_ascii=False), encoding="utf-8")
    return source, inventory_path, manifest


class TableTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.directory = Path(work.name)
        self.source, self.inventory_path, self.manifest = create_example(self.directory)
        self.inventory = json.loads(self.inventory_path.read_text(encoding="utf-8"))
        self.paper = json.loads(self.manifest.read_text(encoding="utf-8"))
        self.table = self.paper["blocks"][0]
        self.out = self.directory / "translated.pdf"

    def test_source_inventory_flags_same_number_continuation(self):
        draft = extract(self.source)
        table, = draft["table_candidates"]
        self.assertEqual(table["table_number"], "2")
        self.assertEqual([(x["page"], x["continued"]) for x in table["locations"]],
                         [(1, False), (2, True)])

    def test_translation_caption_keeps_source_identifier(self):
        self.table["caption"] = "表 3　性能记录示例"
        error, = audit(self.source, self.inventory, self.paper)["findings"]
        self.assertEqual(error["code"], "table-number")
        self.assertEqual(error["target_path"], ["caption"])

    def test_merge_preserves_header_body_spans_and_table_notes(self):
        table, = prepare_tables(self.paper)["blocks"]
        self.assertEqual(len(table["rows"]), 44)
        self.assertEqual(table["header_rows"], 2)
        self.assertEqual(table["spans"], HEADER_SPANS + [[2,0,3,0], [23,0,24,0]])
        self.assertEqual(table["rows"][23][1:3], [FIRST, SECOND])
        self.assertEqual(table["table_row_pages"][23], 2)
        self.assertEqual(table["notes"], ["注 a：表内数值用于测试。"])
        self.assertFalse(audit(self.source, self.inventory, self.paper)["findings"])

    def test_continuation_requires_reviewed_table_number_columns_and_headers(self):
        changes = [
            ("table_number", "3", "table number"),
            ("continued", False, "continuation"),
            ("columns", ["specimen", "yield", "hardness", "rate"], "column order"),
            ("rows", [["Batch", "Other", "", "Rate"]] + self.table["fragments"][1]["rows"][1:],
                "repeated table headers"),
        ]
        for key, value, message in changes:
            with self.subTest(key=key):
                paper = copy.deepcopy(self.paper)
                paper["blocks"][0]["fragments"][1][key] = value
                with self.assertRaisesRegex(ValueError, message):
                    prepare_tables(paper)

    def test_merging_without_a_repeated_source_header(self):
        continuation = self.table["fragments"][1]
        continuation["rows"] = continuation["rows"][2:]
        continuation["spans"] = [[0, 0, 1, 0]]
        continuation["header_rows"] = 0
        self.assertEqual(len(prepare_tables(self.paper)["blocks"][0]["rows"]), 44)
        self.assertFalse(audit(self.source, self.inventory, self.paper)["findings"])

    def test_swapped_translation_values_locate_both_original_cells(self):
        cells = self.table["fragments"][1]["rows"][2]
        cells[1], cells[2] = cells[2], cells[1]
        issues = audit(self.source, self.inventory, self.paper)["findings"]
        self.assertEqual([i["target_path"] for i in issues], [["rows", 23, 1], ["rows", 23, 2]])
        self.assertEqual([i["locations"][0]["page"] for i in issues], [2, 2])
        self.assertTrue(all(i["code"] == "evidence" for i in issues))

    def test_integrated_workflow_rejects_bad_table_before_replacing_output(self):
        cells = self.table["fragments"][1]["rows"][2]
        cells[1], cells[2] = cells[2], cells[1]
        self.manifest.write_text(json.dumps(self.paper, ensure_ascii=False), encoding="utf-8")
        self.out.write_bytes(b"existing PDF placeholder")
        with patch("finish_pdf.build") as render:
            with self.assertRaisesRegex(ValueError, "Group B hardness"):
                finish(self.source, self.inventory_path, self.manifest, self.out)
            render.assert_not_called()
        self.assertEqual(self.out.read_bytes(), b"existing PDF placeholder")

    def test_output_repeats_both_headers_with_values_and_footnote(self):
        pages = finish(self.source, self.inventory_path, self.manifest, self.out, previews=self.directory / "review")
        self.assertEqual(pages, 2)
        with pymupdf.open(self.out) as doc:
            cells = read_registry(doc, TABLE_KEY)["1"]
            pages_used = {c["page"] for c in cells if c["row"] >= 2}
            self.assertEqual(pages_used, {0, 1})
            for key in [(0,0), (0,1), (1,1), (1,2), (1,3)]:
                self.assertEqual({c["page"] for c in cells if (c["row"],c["column"]) == key}, pages_used)
            self.assertEqual(sum(p.get_text().count("表 2") for p in doc), 1)
            self.assertIn("表内数值用于测试", doc[-1].get_text())
        self.assertEqual(len(list((self.directory / "review").glob("page-*.png"))), pages)

    def test_pdf_cell_swap_is_detected_at_its_rendered_position(self):
        build(self.manifest, self.out)
        altered = self.directory / "swapped.pdf"
        with pymupdf.open(self.out) as doc:
            cells = [c for c in read_registry(doc, TABLE_KEY)["1"]
                     if c["row"] == 23 and c["column"] in {1,2}]
            self.assertEqual(len(cells), 2)
            page = doc[cells[0]["page"]]
            for cell in cells:
                page.add_redact_annot(cell["bbox"], fill=False)
            page.apply_redactions(images=0, graphics=0)
            for cell, value in zip(cells, (SECOND,FIRST)):
                x0,y0,_,_ = cell["bbox"]
                page.insert_text((x0, y0+8.7), value, fontsize=9)
            doc.save(altered)
        _, errors = inspect(altered, self.manifest)
        self.assertTrue(any("rows[23][1]" in e and f"found {SECOND!r}" in e for e in errors), errors)
        self.assertTrue(any("rows[23][2]" in e and f"found {FIRST!r}" in e for e in errors), errors)
