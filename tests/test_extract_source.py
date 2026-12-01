"""Regression tests for reading order and the installed OCR path."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from extract_source import extract
from source_ocr import read_region


def text(page, x, y, value, size=11):
    page.insert_text((x, y), value, fontsize=size)


def quotes(inventory):
    return [" ".join(region["quote"] for region in item["locations"])
            for item in inventory["items"]]


class SourceLayoutTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.pdf = Path(work.name) / "original.pdf"

    def test_two_columns_spanning_caption_and_page_continuation(self):
        with pymupdf.open() as doc:
            first = doc.new_page(width=600, height=800)
            text(first, 55, 32, "Repeated journal header", 8)
            text(first, 40, 100, "The left upper column comes first.")
            text(first, 323, 92, "The right upper column comes second.")
            text(first, 40, 200, "Fig. 1. A full width caption separates the upper and lower bands of this page.",
                 size=13)
            text(first, 40, 250, "The left lower column follows the figure.")
            text(first, 323, 248, "The last sentence on this page")
            text(first, 297, 774, "1", 9)
            second = doc.new_page(width=600, height=800)
            text(second, 55, 32, "Repeated journal header", 8)
            text(second, 40, 82, "continues on the next page without duplication.")
            text(second, 40, 192, "A separate paragraph starts after it.")
            text(second, 297, 774, "2", 9)
            doc.save(self.pdf)
        draft = extract(self.pdf)
        result = quotes(draft)
        self.assertEqual([p["columns"] for p in draft["page_layout"]], [2, 1])
        self.assertIn("upper column comes first", result[0])
        self.assertIn("upper column comes second", result[1])
        self.assertTrue(result[2].startswith("Fig. 1."))
        self.assertIn("left lower column", result[3])
        self.assertEqual(result[4], "The last sentence on this page continues on the next page without duplication.")
        self.assertEqual(len(result), 6)
        self.assertEqual([loc["page"] for loc in draft["items"][4]["locations"]], [1, 2])
        self.assertEqual(len(draft["continuations"]), 1)
        self.assertEqual(sum(len(p["excluded_margin_blocks"]) for p in draft["page_layout"]), 4)

    def test_footnote_marker_matches_body_and_reference_initial_stays_inline(self):
        with pymupdf.open() as doc:
            page = doc.new_page(width=600, height=800)
            page.insert_htmlbox((40, 80, 549, 130), "<p>An explicit note marker follows this sentence<sup>*</sup>.</p>")
            text(page, 40, 640, "T. Example, A reference entry must stay in body order.", 8)
            text(page, 40, 724, "* This note refers to the sentence above.", 8)
            doc.save(self.pdf)
        draft = extract(self.pdf)
        found = [item for item in draft["items"] if item["kind"] == "footnote"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["anchor_status"], "matched")
        self.assertEqual(found[0]["anchor_source_id"], draft["items"][0]["id"])
        self.assertIn("T. Example", quotes(draft)[1])

    def test_table_heading_does_not_continue_into_right_column(self):
        with pymupdf.open() as doc:
            p = doc.new_page(width=600, height=800)
            text(p, 40, 95, "The properties of the material are reported.")
            text(p, 323, 98, "the right column begins with a lower case word.")
            text(p, 40, 260, "Table 1")
            text(p, 40, 286, "Point Al Zn Cu Mg Mn Fe Si")
            doc.save(self.pdf)
        draft = extract(self.pdf)
        self.assertEqual(draft["page_layout"][0]["columns"], 2)
        self.assertFalse(draft["continuations"])
        self.assertIn("Point Al Zn Cu Mg Mn Fe Si", quotes(draft))

    def make_mixed(self):
        with pymupdf.open() as doc, pymupdf.open() as picture:
            page = doc.new_page(width=600, height=800)
            text(page, 48, 90, "This native text is searchable before any OCR.")
            image = picture.new_page(width=380, height=50)
            text(image, 9, 31, "Scanned caption: 112 HV after 1.08 h.", 14)
            page.insert_image((48, 171, 428, 221), pixmap=image.get_pixmap(matrix=pymupdf.Matrix(2, 2)))
            scan = doc.new_page(width=600, height=800)
            original = picture.new_page(width=600, height=800)
            text(original, 50, 112, "A full scanned page records a load of 425 MPa.", 16)
            scan.insert_image(scan.rect, pixmap=original.get_pixmap(matrix=pymupdf.Matrix(2, 2)))
            doc.save(self.pdf)

    def test_default_classifies_without_ever_calling_ocr(self):
        self.make_mixed()
        with patch("extract_source.read_region") as ocr:
            draft = extract(self.pdf)
        ocr.assert_not_called()
        self.assertEqual([p["mode"] for p in draft["page_layout"]], ["mixed", "scan"])
        self.assertEqual(draft["pages_without_text"], [2])
        self.assertEqual([p["ocr_regions"][0]["status"] for p in draft["page_layout"]],
                         ["needs_review", "needs_review"])
        self.assertFalse(draft["reviewed"])

    def test_explicit_crop_leaves_unselected_scanned_page_for_review(self):
        self.make_mixed()
        bbox = [48, 171, 428, 221]
        selections = []

        def recognize(page, rect, language):
            selections.append((page.number + 1, list(rect)))
            return [("Selected caption", pymupdf.Rect(60, 179, 280, 201))]

        with patch("extract_source.read_region", side_effect=recognize):
            draft = extract(self.pdf, regions=[{"page": 1, "bbox": bbox}])
        self.assertEqual(selections, [(1, bbox)])
        self.assertIn("Selected caption", quotes(draft))
        self.assertEqual(draft["pages_without_text"], [2])
        self.assertEqual(draft["page_layout"][1]["ocr_regions"][0]["status"], "needs_review")

    @unittest.skipUnless(os.name == "nt", "Windows OCR integration")
    def test_real_local_ocr_for_mixed_and_full_scan(self):
        self.make_mixed()
        draft = extract(self.pdf, regions=[
            {"page": 1, "bbox": [48, 171, 428, 221]},
            {"page": 2, "whole_page": True},
        ])
        statuses = [p["ocr_regions"][0] for p in draft["page_layout"]]
        if any("language unavailable" in row.get("detail", "") for row in statuses):
            self.skipTest("English Windows OCR language is unavailable")
        self.assertEqual([row["status"] for row in statuses], ["recognized", "recognized"], statuses)
        output = quotes(draft)
        self.assertEqual(sum("native text" in s for s in output), 1)
        caption = next(item for item in draft["items"] if "1.08" in item["locations"][0]["quote"])
        region, = caption["locations"]
        self.assertEqual(region["page"], 1)
        self.assertIn("112 HV", region["quote"])
        self.assertTrue(region["visual"] and region["needs_review"])
        self.assertTrue(pymupdf.Rect(48, 171, 428, 221).contains(pymupdf.Rect(region["bbox"])))
        self.assertTrue(any("425 MPa" in s for s in output))

    @unittest.skipUnless(os.name == "nt", "Windows OCR integration")
    def test_selected_crop_is_mapped_to_original_coordinates_on_rotation(self):
        with pymupdf.open() as doc, pymupdf.open() as source:
            raw = source.new_page(width=600, height=800)
            text(raw, 115, 250, "Check rotated image coordinates.", size=20)
            raw.set_rotation(270)
            page = doc.new_page(width=800, height=600)
            page.insert_image(page.rect, pixmap=raw.get_pixmap())
            page.set_rotation(90)
            region = pymupdf.Rect(215, 130, 266, 550)
            try:
                results = list(read_region(page, region, "en-US"))
            except RuntimeError as error:
                if "language unavailable" in str(error):
                    self.skipTest("English Windows OCR language is unavailable")
                raise
            self.assertTrue(any("rotated image coordinates" in line.lower() for line, _ in results), results)
            self.assertTrue(all(region.contains(rect) for _, rect in results))
