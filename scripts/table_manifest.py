"""Combine reviewed table fragments into one rectangular layout grid."""
import math
import re


OPTIONS = {"fragments", "header_rows", "spans", "notes", "column_widths"}


def grid(rows):
    if (not isinstance(rows, list) or not rows or not isinstance(rows[0], list) or not rows[0]
            or any(not isinstance(row, list) or len(row) != len(rows[0])
                   or any(not isinstance(cell, str) for cell in row) for row in rows)):
        raise ValueError("Table rows must form a non-empty rectangular grid of strings")
    return rows


def valid_header(count, rows, minimum=1):
    if type(count) is not int or not minimum <= count <= len(rows):
        raise ValueError("Invalid number of table header rows")
    return count


def spans_in_grid(spans, rows, headers):
    if not isinstance(spans, list):
        raise ValueError("Table spans must be a list")
    occupied = set()
    results = []
    for span in spans:
        if not isinstance(span, list) or len(span) != 4 or any(type(n) is not int for n in span):
            raise ValueError("A table span needs four integer row and column indexes")
        r0, c0, r1, c1 = span
        if (not 0 <= r0 <= r1 < len(rows) or not 0 <= c0 <= c1 < len(rows[0])
                or (r0, c0) == (r1, c1) or r0 < headers <= r1):
            raise ValueError("A table span must belong entirely to the header or data rows")
        for row in range(r0, r1+1):
            for col in range(c0, c1+1):
                position = row, col
                if position in occupied:
                    raise ValueError("Table spans overlap")
                if position != (r0, c0) and rows[row][col].strip():
                    raise ValueError("A covered table cell must be empty")
                occupied.add(position)
        results.append(span)
    return results


def notes_list(value):
    if not isinstance(value, list) or any(not isinstance(note, str) or not note.strip() for note in value):
        raise ValueError("Table notes must be a list of non-empty strings")
    return value


def header_signature(rows):
    return [[re.sub(r"\s+", "", cell) for cell in row] for row in rows]


def merge_fragments(block):
    fragments = block["fragments"]
    number = block.get("table_number")
    if "rows" in block or not isinstance(number, str) or not number.strip() or not isinstance(fragments, list) or not fragments:
        raise ValueError("Supply a table_number and a non-empty list of fragments in place of rows")
    columns = fragments[0].get("columns")
    if (not isinstance(columns, list) or not columns or any(not isinstance(c, str) or not c.strip() for c in columns)
            or len(columns) != len(set(columns))):
        raise ValueError("A continued table needs unique column identifiers in reading order")
    rows, spans, notes, source_pages, row_pages = [], [], [], [], []
    headers = None
    for index, fragment in enumerate(fragments):
        page = fragment.get("page")
        if type(page) is not int or page < 1 or (source_pages and page <= source_pages[-1]):
            raise ValueError("Table fragments must follow increasing original PDF page numbers")
        if (fragment.get("table_number") != number or fragment.get("columns") != columns
                or (index > 0 and fragment.get("continued") is not True)):
            raise ValueError(f"Page {page}: verify the table number, continuation and column order")
        fragment_rows = grid(fragment["rows"])
        if len(fragment_rows[0]) != len(columns):
            raise ValueError(f"Page {page}: table fragment width does not match its column identifiers")
        repeated = valid_header(fragment["header_rows"], fragment_rows, minimum=0 if index else 1)
        fragment_spans = spans_in_grid(fragment.get("spans", []), fragment_rows, repeated)
        if index == 0:
            headers = repeated
            rows.extend(fragment_rows)
            row_pages.extend([page] * len(fragment_rows))
            spans.extend(fragment_spans)
        else:
            first_matching_header = headers - repeated
            if (first_matching_header < 0 or
                    header_signature(rows[first_matching_header:headers]) != header_signature(fragment_rows[:repeated])):
                raise ValueError(f"Page {page}: repeated table headers differ from the reviewed first fragment")
            if repeated:
                carried_spans = [s for s in spans if first_matching_header <= s[0] and s[2] < headers]
                crosses_header_excerpt = any(s[0] < first_matching_header <= s[2] < headers for s in spans)
                checked_spans = [[r0 + first_matching_header,c0,r1 + first_matching_header,c1]
                                 for r0,c0,r1,c1 in fragment_spans if r1 < repeated]
                if crosses_header_excerpt or sorted(carried_spans) != sorted(checked_spans):
                    raise ValueError(f"Page {page}: repeated table header spans differ")
            start = len(rows) - repeated
            spans.extend([[r0+start,c0,r1+start,c1]
                          for r0,c0,r1,c1 in fragment_spans if r0 >= repeated])
            rows.extend(fragment_rows[repeated:])
            row_pages.extend([page] * (len(fragment_rows) - repeated))
        notes.extend(notes_list(fragment.get("notes", [])))
        source_pages.append(page)
    if "header_rows" in block and block["header_rows"] != headers:
        raise ValueError("Use the first original table fragment's header row count")
    return rows, headers, spans, notes, source_pages, row_pages


def prepare_tables(paper):
    blocks = []
    for block in paper["blocks"]:
        if block["kind"] != "table" or not (OPTIONS & block.keys()):
            blocks.append(block)
            continue
        if "fragments" in block:
            rows, headers, spans, notes, source_pages, row_pages = merge_fragments(block)
        else:
            rows = grid(block["rows"])
            headers = valid_header(block.get("header_rows", 1), rows)
            spans, notes, source_pages, row_pages = [], [], [], []
        spans += block.get("spans", [])
        spans = spans_in_grid(spans, rows, headers)
        notes += notes_list(block.get("notes", []))
        weights = block.get("column_widths", [1] * len(rows[0]))
        if (not isinstance(weights, list) or len(weights) != len(rows[0])
                or any(type(w) not in {int, float} or not math.isfinite(w) or w <= 0 for w in weights)):
            raise ValueError("Table column_widths must supply a positive finite weight for each column")
        normalized = {k: v for k, v in block.items() if k != "fragments"}
        normalized.update(rows=rows, header_rows=headers, spans=spans, notes=notes,
                          column_widths=weights, table_source_pages=source_pages, table_row_pages=row_pages)
        blocks.append(normalized)
    return {**paper, "blocks": blocks}
