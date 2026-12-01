"""Typeset a translated paper using ReportLab."""
import argparse
import math
import os
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Flowable, Frame, Image, KeepTogether,
                                LongTable, PageTemplate, Paragraph, Spacer, TableStyle)

from bilingual_pdf import paired_sources
from paper import inline, read_paper, region_specs, text_fields
from table_manifest import grid, prepare_tables

WIDTH, HEIGHT = A4
MARGIN = 48
COLUMN = WIDTH - 2 * MARGIN
BLUE = colors.HexColor("#215567")
SOURCE_COLOR = colors.HexColor("#3e4b53")


def fonts(custom):
    fontdir = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    candidates = [Path(custom)] if custom else [
        fontdir / "msyh.ttc", fontdir / "simsun.ttc",
        Path("/System/Library/Fonts/STHeiti Medium.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc")]
    for path in candidates:
        if path.is_file():
            pdfmetrics.registerFont(TTFont("CJK", str(path), subfontIndex=0))
            break
    else:
        raise ValueError("Supply --font with an embeddable Chinese TrueType font (.ttf or TrueType .ttc)")
    bold = fontdir / "msyhbd.ttc"
    bold_name = "CJK"
    if not custom and path.name == "msyh.ttc" and bold.is_file():
        pdfmetrics.registerFont(TTFont("CJKBold", str(bold), subfontIndex=0))
        bold_name = "CJKBold"
    pdfmetrics.registerFontFamily("CJK", normal="CJK", bold=bold_name)
    return bold_name


class PaperDoc(BaseDocTemplate):
    def afterFlowable(self, flowable):
        if getattr(flowable, "outline_title", None):
            key = f"heading-{self.seq.nextf('heading')}"
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(flowable.outline_title, key)


class OriginalRegion(Flowable):
    def __init__(self, index, size, width, placements):
        super().__init__()
        self.index = index
        self.placements = placements
        self.hAlign = "CENTER"
        factor = min(width / size[0], HEIGHT * 0.51 / size[1])
        self.width, self.height = (edge * factor for edge in size)

    def draw(self):
        x, y = self.canv.absolutePosition(0, 0)
        self.placements[self.index] = (self.canv.getPageNumber() - 1,
            [x, HEIGHT - y - self.height, x + self.width, HEIGHT - y])


class TableCell(Paragraph):
    def draw(self):
        super().draw()
        x, y = self.canv.absolutePosition(0, 0)
        placements, row, column = self.cell_position
        placements.append({"row": row, "column": column, "page": self.canv.getPageNumber() - 1,
                           "bbox": [x, HEIGHT - y - self.height, x + self.width, HEIGHT - y]})


def build(manifest, output, font=None, source_pdf=None, *, bilingual_inventory=None):
    paper = prepare_tables(read_paper(manifest))
    specs = region_specs(paper)
    sources = paired_sources(paper, bilingual_inventory, source_pdf)
    dimensions, placements, table_cells = {}, {}, {}
    if source_pdf is not None and Path(source_pdf).resolve() == output.resolve():
        raise ValueError("The translated output must differ from the original PDF")
    if specs:
        if source_pdf is None:
            raise ValueError("Supply --source-pdf for figures or equations cropped from the original")
        import pymupdf
        from pdf_regions import source_box
        with pymupdf.open(source_pdf) as source:
            for index, spec in specs.items():
                _, rect = source_box(source, spec)
                dimensions[index] = rect.width, rect.height
    bold = fonts(font)
    def paragraph(text, size=10.8, color=colors.HexColor("#20282d"), face="CJK", cell_position=None, **options):
        inline(text)
        options.setdefault("wordWrap", "CJK")
        options.setdefault("spaceAfter", 5)
        style = ParagraphStyle("body", fontName=face, fontSize=size, leading=size * 1.55,
                               textColor=color, **options)
        if cell_position is None:
            return Paragraph(text, style)
        cell = TableCell(text, style)
        cell.cell_position = cell_position
        return cell

    story = [KeepTogether([
        paragraph(escape(paper["english_title"]), 14, BLUE),
        paragraph(escape(paper["chinese_title"]), 20, face=bold),
    ])]
    for number, block in enumerate(paper["blocks"], 1):
        for field in text_fields(block):
            inline(field)
        kind = block["kind"]
        original_text = []
        if number in sources:
            label, english = sources[number]
            original_text.append(paragraph(escape(label), 8.4, BLUE, keepWithNext=True,
                                           spaceBefore=4, spaceAfter=2))
            if english:
                original_text.append(paragraph(english, 9.6, SOURCE_COLOR, wordWrap=None,
                                               keepWithNext=kind in {"heading", "table"}))
        if kind not in {"figure", "equation", "table"}:
            story.extend(original_text)
        if kind == "heading":
            head = paragraph(block["text"], 13, BLUE, bold, keepWithNext=True, spaceBefore=7)
            head.outline_title = head.getPlainText()
            story.append(head)
        elif kind in {"figure", "equation"}:
            width = float(block.get("width_pt", COLUMN))
            if not math.isfinite(width) or width <= 0:
                raise ValueError(f"Block {number}: width_pt must be positive and finite")
            width = min(COLUMN, width)
            if number in dimensions:
                pic = OriginalRegion(number, dimensions[number], width, placements)
            else:
                root = manifest.parent.resolve()
                image_path = (root / block["file"]).resolve()
                if not image_path.is_relative_to(root):
                    raise ValueError("Figure must be inside the manifest directory")
                pic = Image(str(image_path))
                pic._restrictSize(width, HEIGHT * 0.51)
            group = [Spacer(1, 5), pic, Spacer(1, 5), *original_text]
            if kind == "figure":
                group.append(paragraph(block["caption"], 10, BLUE))
                if block.get("key"):
                    group.append(paragraph(block["key"], 9))
            story.append(KeepTogether(group))
        elif kind == "table":
            rows = grid(block["rows"])
            headers = block.get("header_rows", 1)
            weights = block.get("column_widths", [1] * len(rows[0]))
            style = [("VALIGN", (0, 0), (-1, -1), "TOP"),
                     ("LINEBELOW", (0, -1), (-1, -1), 0.6, BLUE)]
            if "header_rows" in block:
                tracked = table_cells.setdefault(str(number), [])
                # Make the caption a non-repeating row so long tables can fill this page.
                caption = paragraph(block["caption"], 10, BLUE)
                if original_text:
                    caption = [*original_text, caption]
                style.extend([("BACKGROUND", (0, 1), (-1, headers), colors.HexColor("#e7eff1")),
                              ("LINEBELOW", (0, headers), (-1, headers), 0.35, BLUE),
                              ("LEFTPADDING", (0, 0), (-1, 0), 0),
                              ("TOPPADDING", (0, 0), (-1, 0), 0),
                              ("BOTTOMPADDING", (0, 0), (-1, 0), 5)])
                if len(rows[0]) > 1:
                    style.append(("SPAN", (0, 0), (-1, 0)))
                style.extend(("SPAN", (c0, r0+1), (c1, r1+1)) for r0,c0,r1,c1 in block["spans"])
                cells = [[caption] + [""] * (len(rows[0])-1)]
                cells.extend([paragraph(cell, 9, cell_position=(tracked, r, c))
                              if "".join(inline(cell).itertext()).strip() else ""
                              for c, cell in enumerate(row)] for r, row in enumerate(rows))
                repeated = tuple(range(1, headers+1))
            else:
                style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e7eff1")))
                story.extend(original_text)
                story.append(paragraph(block["caption"], 10, BLUE, keepWithNext=True))
                cells = [[paragraph(cell, 9) for cell in row] for row in rows]
                repeated = 1
            table = LongTable(cells, colWidths=[COLUMN * (w / sum(weights)) for w in weights],
                              repeatRows=repeated, style=TableStyle(style))
            story.append(table)
            if block.get("notes"):
                story.append(Spacer(1, 3))
                story.extend(paragraph(note, 9) for note in block["notes"])
            story.append(Spacer(1, 6))
        else:
            size = {"paragraph": 10.8, "note": 9, "reference": 9.2, "meta": 9.4}[kind]
            story.append(paragraph(block["text"], size, BLUE if kind == "note" else colors.black))

    def footer(canvas, doc):
        canvas.setFont("CJK", 8)
        canvas.setFillColor(BLUE)
        canvas.drawRightString(WIDTH - MARGIN, 25, str(doc.page))

    output.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=output.parent, suffix=".pdf")
    os.close(fd)
    try:
        doc = PaperDoc(name, pagesize=A4, title=paper["chinese_title"])
        frame = Frame(MARGIN, MARGIN, COLUMN, HEIGHT - 2*MARGIN, 0, 0, 0, 0)
        doc.addPageTemplates(PageTemplate("article", [frame], onPage=footer))
        doc.build(story)
        if specs:
            from pdf_regions import insert_all
            insert_all(name, source_pdf, specs, placements)
        if table_cells:
            from table_pdf import save_table_cells
            save_table_cells(name, table_cells)
        os.replace(name, output)
    finally:
        Path(name).unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--font", help="Embeddable Chinese TrueType file")
    parser.add_argument("--source-pdf", type=Path, help="Original PDF for region-based figures and equations")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".pdf":
        parser.error("Output must have the .pdf extension")
    build(args.manifest, args.output, args.font, args.source_pdf)
