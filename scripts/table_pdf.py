"""Verify structured table cells at their rendered PDF positions."""
from collections import defaultdict

import pymupdf

from paper import inline
from pdf_regions import read_registry, write_registry


TABLE_KEY = "TranslationTableCells"


def save_table_cells(pdf, positions):
    with pymupdf.open(pdf) as doc:
        write_registry(doc, TABLE_KEY, positions)
        doc.saveIncr()


def inspect_table_cells(doc, tables):
    stored = read_registry(doc, TABLE_KEY)
    if stored is None:
        return {}, ["PDF is missing the structured table cell positions"]
    errors, bounds = [], {}
    if set(stored) != {str(number) for number in tables}:
        errors.append("Structured table block IDs differ from the manifest")
    for number, table in tables.items():
        caption = "".join(inline(table["caption"]).itertext()).strip()
        header_rows = table["header_rows"]
        expected = {
            (r, c): "".join("".join(inline(cell).itertext()).split())
            for r, row in enumerate(table["rows"]) for c, cell in enumerate(row)
            if cell.strip()
        }
        expected = {key: value for key, value in expected.items() if value}
        seen, rows, columns = defaultdict(list), defaultdict(list), defaultdict(list)
        stops = []
        body_pages = set()

        def issue(message):
            errors.append(f"Table block {number} ({caption}): {message}")

        for item in stored.get(str(number), []):
            row, column = item["row"], item["column"]
            page_index, rect = item["page"], pymupdf.Rect(item["bbox"])
            key = row, column
            if key not in expected:
                issue(f"unexpected cell rows[{row}][{column}]")
                continue
            if not 0 <= page_index < len(doc) or rect.is_empty or not doc[page_index].rect.contains(rect):
                issue(f"invalid placement for rows[{row}][{column}]")
                continue
            found = "".join(doc[page_index].get_text(clip=rect + (-0.75,-1.75,0.75,1.75)).split())
            if expected[key] != found:
                issue(f"output page {page_index+1} rows[{row}][{column}]: expected {expected[key]!r}, found {found!r}")
            stops.append((page_index, rect))
            seen[key].append(page_index)
            rows[page_index, row].append(rect.y0)
            columns[page_index, column].append(rect.x0)
            if row >= header_rows:
                body_pages.add(page_index)

        used_pages = {page for page, _ in stops}
        for (row, column), value in expected.items():
            pages = seen[row, column]
            if row < header_rows:
                if len(pages) != len(used_pages) or set(pages) != used_pages:
                    issue(f"header rows[{row}][{column}] missing or repeated on a table page")
            elif len(pages) != 1:
                issue(f"data rows[{row}][{column}] must appear exactly once: {value!r}")
        if body_pages and used_pages - body_pages:
            issue("a table page contains only repeated headers")
        for (page_index, row), tops in rows.items():
            if max(tops)-min(tops) > 2:
                issue(f"output page {page_index+1} row {row} is misaligned")
        for (page_index, column), lefts in columns.items():
            if max(lefts)-min(lefts) > 2:
                issue(f"output page {page_index+1} column {column} is misaligned")
        body_order = [(r,min(y),p) for (p,r),y in rows.items() if r>=header_rows]
        visual_rows = [r for r,_,_ in sorted(body_order, key=lambda x: (x[2],x[1]))]
        if visual_rows != sorted(set(visual_rows)):
            issue("data rows are split or out of order")
        for page_index in used_pages:
            visual_cols = [col for col,_ in sorted(
                ((col,min(x)) for (p,col),x in columns.items() if p == page_index), key=lambda item: item[1])]
            if visual_cols != sorted(visual_cols):
                issue(f"output page {page_index+1} columns are out of order")
            page_headers = [y for (p,row),y in rows.items() if p==page_index and row<header_rows]
            page_data = [y for (p,row),y in rows.items() if p==page_index and row>=header_rows]
            if page_headers and page_data and max(max(y) for y in page_headers) >= min(min(y) for y in page_data):
                issue(f"output page {page_index+1} header precedes the wrong rows")
        if stops:
            bounds[number] = (min((p, rect.y0) for p, rect in stops),
                              max((p, rect.y1) for p, rect in stops))
    return bounds, errors
