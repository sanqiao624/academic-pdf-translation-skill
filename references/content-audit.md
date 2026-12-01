# Review translation against the original

## Prepare the source inventory

From the skill directory run:

```sh
python scripts/extract_source.py original.pdf work/source-inventory.json
```

The default command extracts native PDF text and records page types in `page_layout`. It proposes an order for each column and across spanning objects. Consecutive native fragments that appear to continue across a column or page share an item with separate source locations. Inspect each proposed join in `continuations`. Check attached footnote markers, review notes labeled `needs_review`, and confirm the repeated headers or page numbers listed in `excluded_margin_blocks`.

Open the original PDF and review every page before translating. The extraction supplies candidate text blocks, physical PDF page numbers starting at 1, and rectangles in PDF points. Confirm reading order, including columns and cross-page continuations. Remove running headers and repeated page furniture. Add any substantive material the extraction missed, such as figures, captions, formulae or footnotes, and give each source item a stable unique `id`. Preserve all page regions for a cross-page item. Where needed, position floats next to their discussion in the reviewed order.

Each item has `id`, `kind` and `locations`. Use `title`, `meta`, `heading`, `paragraph`, `equation`, `figure`, `table`, `footnote` or `reference`. Place the title first. Record every region as `{"page":1,"bbox":[48,60,520,102],"quote":"Source wording"}`. Quote the complete material covered by each text region. Give each reference its own item. For figures include the original figure area and the caption. Attach table captions and notes to their tables or record them as separate items when that matches the source.

The checker validates text quotes against their rectangles. For a confirmed visual region, such as a chart or scanned footnote, use `"visual":true` and verify the region and any transcribed quote directly on the page. The draft lists pages without extracted text as reminders to inspect them. Set `"reviewed":true` after confirming the complete inventory against the PDF. The source fingerprint binds the inventory to that file.

## Optional OCR for selected regions

Review raster candidates in the original PDF. Transcribe directly from the page where possible. For a region that you confirm needs OCR, opt in with a JSON list of physical PDF page numbers and regions:

```json
[
  {"page": 2, "bbox": [48, 172, 428, 221]},
  {"page": 3, "whole_page": true}
]
```

```sh
python scripts/extract_source.py original.pdf work/source-with-ocr.json --ocr-regions work/selected.json
```

OCR runs locally through Windows OCR for the selected regions. The default language tag is `en-US` and `--language` selects another installed recognition language. The rectangle uses the same unrotated PDF coordinates as the inventory. OCR lines carry `visual: true` and `needs_review: true`. Read them against the original and check numbers, units, alloy designations, subscripts, superscripts and signs. Combine OCR lines into paragraphs as appropriate. Use a fresh output filename on a retry.

## Link the translation to the source

Use the [PDF manifest](pdf-workflow.md). Set `title_source_id` to the original title's ID. Give each translated block `source_ids`, a list containing the IDs of the source items it renders. Represent a translated source footnote as a `note` block with its source ID. When a source item needs several translated blocks, repeat its ID in consecutive blocks. When combining adjacent source items in one translation block, list their IDs in original order.

A translator-added note uses `"editorial":true` with no `source_ids`. For a confirmed internal contradiction, record an inventory entry under `conflicts` with `id`, `source_ids` for the conflicting passages and a brief `summary`. Translate each passage faithfully. Add an explanatory editorial note with `addresses_conflicts` containing the conflict ID. Cross-check the wording of the note against both passages.

## Review high-risk claims

Compare the actual original and translated passages. Pay special attention to direction or specimen paired with its value, units and precision, uncertainty, negatives, comparisons, qualifiers, and table row or column labels. For selected high-risk claims record the original evidence and the acceptable translated wording after reviewing the pair:

```json
{
  "source_quote": "70 HV lower than the base material",
  "accepted": ["比母材低约 70 HV", "较母材低约 70 HV"],
  "label": "Retain a difference from the baseline"
}
```

Put this entry in the source item's `checks` list. The audit searches actual translated fields attached to the same source ID, preserving signs, digits and unit spelling. Use enough context in each accepted phrase to bind its value to the intended object. To check a specific cell use `"target_path":["rows",1,2]` and `"exact":true`. For a continued table, use the logical row index after dropping repeated headers. Set `source_location` to the zero-based index of the cell location in the source item. This binds the source quote to that rectangle and the translated row to its original fragment page. Check the corresponding row or column heading as well. For numeric bracketed citations in prose, the checker reports missing numbers. Set an explicit `citations` list on a source item when the notation needs manual disambiguation.

Run the audit before typesetting:

```sh
python scripts/audit_translation.py original.pdf work/source-inventory.json work/paper.json --report work/audit.json
```

Review findings at their source page and rectangle. Correct the actual translation or an erroneous source annotation, then rerun the audit. The tooling verifies coverage of reviewed source IDs and the evidence rules supplied. The translator must still read through the source and translation to find omissions within a block and meaning changes beyond the recorded checks. After the content review, run the PDF renderer and the PDF check. Keep working inventories and reports private unless the user asks for them.
