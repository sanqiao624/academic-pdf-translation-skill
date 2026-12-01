# Produce a translated PDF

Use a private work directory for the input manifest, figure assets and page previews. Write the final PDF to the user's requested folder. When no destination is specified, use the source folder if writable and choose a distinct Chinese filename. Rebuild in the work directory before copying the verified result to the destination. Never point the output at the original paper.

## Runtime

Use Python 3.10 or later. The renderer imports ReportLab, and the checker imports PyMuPDF. Check these imports in available runtimes first. They can run in different interpreters. Codex Desktop may supply ReportLab through its bundled document runtime. In a new isolated environment install the dependencies with `python -m pip install -r requirements.txt`. Run the commands from the skill directory or use absolute script paths.

The renderer looks for installed Chinese TrueType fonts on Windows, macOS and Linux. Pass `--font path/to/font.ttf` for an embeddable Chinese TrueType face or a TrueType collection (first face). Verify the selected font covers the paper's Chinese and technical symbols during page inspection.

## Manifest

Follow the [content audit](content-audit.md) before typesetting. Review the source inventory, link the translated blocks to source IDs, and resolve findings against the original. Save UTF-8 JSON with `english_title` and `chinese_title` as plain strings and `blocks` in reading order. Place both titles only in the title fields. Copy the source's visible English wording, joining typographic line wraps. For the complete example see [translation.json](../examples/short-paper/translation.json).

| Block kind | Required fields | Optional fields |
| --- | --- | --- |
| `heading`, `paragraph`, `meta`, `note`, `reference` | `text` | |
| `figure` | `caption` with source number and either `file` (local PNG/JPEG) or `source_region` | `key` for translated labels, `width_pt` for display width |
| `equation` | `source_region` covering the original formula and any printed equation number | `width_pt` |
| `table` | `caption` with the original table number, and either `rows` or `table_number` with `fragments` | `header_rows`, `spans`, `notes`, `column_widths` |

Use `meta` blocks for author names, affiliations, bibliographic details and keywords. In block text, captions, keys and table cells use XML-escaped text and only these inline elements: `<b>`, `<sub>`, `<super>`, and `<link href="https://…">`. Links also support HTTP and mailto. For example, write `Al<sub>2</sub>CuMg`. Encode literal ampersands and less-than signs as `&amp;` and `&lt;`.

## Original figures and displayed equations

Review the full visual on its actual page before choosing a region. Include every panel, letter, scale bar, arrow, plotted label and legend in the figure rectangle. Use the original area as an inventory location with `visual: true` and link the output block through `source_ids`. Put the translated figure caption below the entire area. Use the figure's `key` for Chinese label explanations when helpful. Translate the prose introducing or explaining an equation in separate paragraphs.

Set `source_region` to the original page number and a box in unrotated PDF coordinates. For a numbered equation, include the printed number in the crop. When the number is searchable, include its exact text under `number` so typesetting and the PDF check can verify it.

```json
{
  "kind": "equation",
  "source_ids": ["p5-eq3"],
  "source_region": {"page": 5, "bbox": [78, 224, 511, 291], "number": "(3)"}
}
```

Use the same original PDF for content audit, rendering and verification. The original-region path uses ReportLab, PyMuPDF and Pillow in the same interpreter. The renderer keeps the original PDF objects when the cropped page reproduces the original region. It uses a high-resolution rendered crop for a region with visible annotations or widgets, a rotated page, or a PDF runtime without the required clipping support.

```sh
python scripts/render_pdf.py work/paper.json work/translated.pdf --source-pdf original.pdf
python scripts/check_pdf.py work/paper.json work/translated.pdf --source-pdf original.pdf --render-dir work/review
```

Inspect the side-by-side originals and output pages, especially for small scale bars, subscripts, fraction bars, minus signs and equation numbers.

## Continued tables and merged cells

Use the source inventory's `table_candidates` to locate captions with the same table number. Confirm the continuation, column identity, headers, and units directly on the pages. Record the whole original table as one inventory item with a location per fragment and additional cell locations for key values. For a regular table, supply a rectangular `rows` grid. For a continued table, record the reviewed fragments in original page order. Each fragment needs the same `table_number`, stable `columns` identifiers in the same order, original `page`, its translated rectangular `rows`, and the number of header rows printed on that page. A reviewed continuation sets `continued` to true. Use `header_rows: 0` for a continuation with data rows only.

```json
{
  "kind": "table",
  "caption": "表 2　硬度与强度",
  "source_ids": ["table-2"],
  "table_number": "2",
  "fragments": [
    {"page": 4, "table_number": "2", "columns": ["batch", "hardness", "yield"],
     "header_rows": 2,
     "rows": [["批次", "力学性能", ""], ["", "硬度 HV<sub>0.2</sub>", "屈服强度 MPa"], ["A", "112", "425"]],
     "spans": [[0, 0, 1, 0], [0, 1, 0, 2]]},
    {"page": 5, "table_number": "2", "continued": true, "columns": ["batch", "hardness", "yield"],
     "header_rows": 0, "rows": [["B", "120", "440"]], "notes": ["注：保留源表所示单位。"]}
  ]
}
```

A span is `[first_row, first_column, last_row, last_column]`, using inclusive zero-based indices. Write the text in the top-left cell and leave the covered cells blank. Put per-fragment spans in the fragment. Top-level spans refer to the merged table. Keep the header group separate from body merges so it can repeat as a unit. If a continuation prints its header, transcribe the repeated header rows and their spans. Confirm the actual grid before resolving a header mismatch. The renderer drops the repeated source header rows from the merged data and repeats the full header after output page breaks. Notes follow the final data row, and optional `column_widths` provide relative widths.

Audit table evidence using `["rows", r, c]` after merging and removing repeated source headers. For the example, the second batch is row 3, so its yield strength is `["rows", 3, 2]`. See [the source evidence workflow](content-audit.md) for a cell's original page and rectangle. Compare the final grid with the original visuals and review the units, signs, footnotes and superscripts. An indivisible row group must fit a page. Adjust the layout or keep the source's reviewed continuation break when that group is too tall.

## Render and verify

After building and reviewing the source and translation manifests, run the checks and render in one command:

```sh
python scripts/finish_pdf.py original.pdf work/source-inventory.json work/paper.json work/translated.pdf --render-dir work/review
```

This command uses ReportLab, PyMuPDF and Pillow in the same Python environment. It audits the source and translation, builds a candidate, then checks the PDF before moving it to the requested working output path. For separate Python environments, run `audit_translation.py`, `render_pdf.py` and `check_pdf.py` in that order. Use `--source-pdf` on the renderer and checker when the manifest uses original regions.

Use a fresh preview directory for each run. The checker matches titles, their positions, ordered text, repeated structured table headers and physical cell positions, figure placements with captions, links and missing glyphs against the manifest. Compare the manifest's title and content directly to the source as well. Open every numbered page image. Inspect long titles, scale bars, captions, table rows and the actual baselines of chemical subscripts and exponents. Fix the manifest or layout and rerun until both checks pass.

## Bilingual PDF

Use the reviewed inventory and the same translated manifest as the Chinese edition.

```sh
python scripts/finish_pdf.py original.pdf work/source-inventory.json work/paper.json work/bilingual.pdf --bilingual --render-dir work/bilingual-review
```

The PDF shows physical original page numbers and puts the reviewed English above its corresponding translation. Consecutive translated blocks linked to the same original item share one English passage. The English text uses the original PDF's text spans to restore native superscripts and subscripts where the quotation aligns with those spans. Check mathematical notation and chemical formulas against the original page in the visual review.

Figures and tables each have one copy with English and Chinese captions. Equations remain in their reviewed original form. The reference list appears once, in its original language. Check that each original caption is quoted in the inventory, including when the crop itself has no searchable text. A conventional `Fig. 1` or `Table 1` caption is recognized from the first matching location. Set `caption_locations` to zero-based indices of the verified caption locations for other styles or a caption spanning several locations. For an object with no original caption, use an empty list to show only its page label.

## Reproduce the smoke test

```sh
python scripts/finish_pdf.py examples/short-paper/source.pdf examples/short-paper/source-inventory.json examples/short-paper/translation.json example-zh.pdf --render-dir example-review
python -m unittest discover -s tests -v
```

The two-page English source in the same example directory is an original teaching fixture with illustrative values. To exercise skill discovery separately, give a fresh session only `source.pdf` and request “翻译这篇论文”. Inspect its delivered PDF against the source. The fixed Chinese manifest above is for repeatable layout and error-detection tests.
