"""Typeset a translated paper using ReportLab."""
import argparse
import os
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, Image, KeepTogether,
                                LongTable, PageTemplate, Paragraph, Spacer, TableStyle)

from paper import inline, read_paper, text_fields

WIDTH, HEIGHT = A4
MARGIN = 48
COLUMN = WIDTH - 2 * MARGIN
BLUE = colors.HexColor("#215567")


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


def build(manifest, output, font=None):
    paper = read_paper(manifest)
    bold = fonts(font)
    def paragraph(text, size=10.8, color=colors.HexColor("#20282d"), face="CJK", **options):
        inline(text)
        style = ParagraphStyle("body", fontName=face, fontSize=size, leading=size * 1.55,
                               textColor=color, wordWrap="CJK", spaceAfter=5, **options)
        return Paragraph(text, style)

    story = [KeepTogether([
        paragraph(escape(paper["english_title"]), 14, BLUE),
        paragraph(escape(paper["chinese_title"]), 20, face=bold),
    ])]
    for block in paper["blocks"]:
        for field in text_fields(block):
            inline(field)
        kind = block["kind"]
        if kind == "heading":
            head = paragraph(block["text"], 13, BLUE, bold, keepWithNext=True, spaceBefore=7)
            head.outline_title = head.getPlainText()
            story.append(head)
        elif kind == "figure":
            root = manifest.parent.resolve()
            image_path = (root / block["file"]).resolve()
            if not image_path.is_relative_to(root):
                raise ValueError("Figure must be inside the manifest directory")
            pic = Image(str(image_path))
            pic._restrictSize(min(COLUMN, float(block.get("width_pt", COLUMN))), HEIGHT * 0.51)
            group = [Spacer(1, 5), pic, Spacer(1, 5), paragraph(block["caption"], 10, BLUE)]
            if block.get("key"):
                group.append(paragraph(block["key"], 9))
            story.append(KeepTogether(group))
        elif kind == "table":
            rows = block["rows"]
            if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
                raise ValueError("Table rows must have equal, positive length")
            caption = paragraph(block["caption"], 10, BLUE, keepWithNext=True)
            table = LongTable([[paragraph(cell, 9) for cell in row] for row in rows],
                              colWidths=[COLUMN / len(rows[0])] * len(rows[0]), repeatRows=1)
            table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e7eff1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, -1), (-1, -1), 0.6, BLUE)]))
            story.extend([caption, table, Spacer(1, 6)])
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
        os.replace(name, output)
    finally:
        Path(name).unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--font", help="Embeddable Chinese TrueType file")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".pdf":
        parser.error("Output must have the .pdf extension")
    build(args.manifest, args.output, args.font)
