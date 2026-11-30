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
| `figure` | `file` (local PNG/JPEG relative to the manifest), `caption` with source number | `key` for translated labels, `width_pt` for display width |
| `table` | `caption`, rectangular `rows` of strings, with column headers in the first row | |

Use `meta` blocks for author names, affiliations, bibliographic details and keywords. In block text, captions, keys and table cells use XML-escaped text and only these inline elements: `<b>`, `<sub>`, `<super>`, and `<link href="https://…">`. Links also support HTTP and mailto. For example, write `Al<sub>2</sub>CuMg`. Encode literal ampersands and less-than signs as `&amp;` and `&lt;`. For a complex equation or a merged-cell table that this template cannot express faithfully, use a suitable typesetting method for that content and verify it against the original.

## Render and verify

```sh
python scripts/render_pdf.py work/paper.json work/translated.pdf
python scripts/check_pdf.py work/paper.json work/translated.pdf --render-dir work/review
```

Use a fresh preview directory for each run. The checker matches titles, their positions, ordered text and table entries, figure placements with captions, links and missing glyphs against the manifest. Compare the manifest's title and content directly to the source as well. Open every numbered page image. Inspect long titles, scale bars, captions, table rows and the actual baselines of chemical subscripts and exponents. Fix the manifest or layout and rerun until both checks pass.

## Reproduce the smoke test

```sh
python scripts/audit_translation.py examples/short-paper/source.pdf examples/short-paper/source-inventory.json examples/short-paper/translation.json
python scripts/render_pdf.py examples/short-paper/translation.json example-zh.pdf
python scripts/check_pdf.py examples/short-paper/translation.json example-zh.pdf --render-dir example-review
python -m unittest discover -s tests -v
```

The two-page English source in the same example directory is an original teaching fixture with illustrative values. To exercise skill discovery separately, give a fresh session only `source.pdf` and request “翻译这篇论文”. Inspect its delivered PDF against the source. The fixed Chinese manifest above is for repeatable layout and error-detection tests.
