# Reuse terminology and resume long translations

Use a persistent workspace for translations expected to span multiple sessions. Choose a new private directory with a stable name next to the requested output or in the project's working folder. On interruption, give the workspace path and the last reviewed section. Resume from that directory in the next session.

## Record terminology

A project glossary records preferences that apply to the current paper's field. Each entry has an English term, its Chinese rendering, and optional context.

```json
{
  "terms": [
    {
      "english": "additive friction stir deposition",
      "chinese": "搅拌摩擦沉积增材",
      "context": "工艺通称，缩写 AFSD"
    }
  ]
}
```

Use the paper's own definitions for abbreviations and directional labels. A paper glossary can override the same English term from the project glossary. `definition` records where the paper defines a term. For example, a reviewed inventory might have the following definition in the first location of `methods-3`.

```json
{
  "terms": [
    {
      "english": "BD",
      "chinese": "构建方向",
      "context": "按本文的取样方向定义，首次出现时保留 BD",
      "definition": {"source_id": "methods-3", "source_location": 0, "quote": "building direction (BD)"},
      "uses": [
        {"source_id": "methods-3", "source_location": 0, "quote": "building direction (BD)"}
      ]
    }
  ]
}
```

The workspace checks quoted evidence against the reviewed inventory and records the original page and rectangle. Each optional `uses` entry also requires the chosen wording in the translation of that source item. Select representative uses where the Chinese term belongs in the sentence. The model follows context when drafting and checks other occurrences during the terminology review.

## Start and resume

Review the [source inventory](content-audit.md) before starting. Use a Chinese title that you have checked against the original. Choose section boundaries so that each cross-page source item, table, and related translation blocks belong to one section. The default starts a section at each reviewed heading. To choose all later section starts explicitly, repeat `--start-at SOURCE_ID`.

```sh
python scripts/translation_workspace.py init original.pdf reviewed.json work --title-zh "论文中文题名" --project-glossary project-terms.json --paper-glossary paper-terms.json
python scripts/translation_workspace.py next work
```

Both glossary files are optional. The workspace saves its reviewed `source-inventory.json`, resolved `glossary.json`, section order and approvals. Changing either input glossary outside the workspace leaves the saved version available for the current translation. Use a new workspace for a different inventory or term version. If the same unmodified PDF moves, pass `--original new-path.pdf` to the resume commands.

The `next` command returns the next pending section's original items, page locations and terminology. Use the active model to translate and review those items against the PDF. Save the reviewed segment in UTF-8 JSON with the same blocks and source IDs as the [PDF manifest](pdf-workflow.md).

```json
{"blocks": [{"kind": "paragraph", "source_ids": ["methods-3"], "text": "试样沿构建方向（BD）取样。"}]}
```

```sh
python scripts/translation_workspace.py approve work section-001 reviewed-section.json
python scripts/translation_workspace.py status work
python scripts/translation_workspace.py next work
```

Approval checks coverage, order, citations, available source evidence and terminology checks for that section. Retry the same approved draft safely. To replace a saved section after reviewing a correction, supply its current `--revision` from `status`. Keep any referenced image files under the workspace and use paths relative to the workspace in the blocks.

After the last approval, assemble the complete manifest. The full audit also checks issues that span sections, such as a translator note explaining conflicting original statements.

```sh
python scripts/translation_workspace.py merge work
python scripts/finish_pdf.py original.pdf work/source-inventory.json work/paper.json translated.pdf --render-dir work/review
```

Merge again after correcting any section. Keep the workspace and previews local. Use the [bilingual PDF option](pdf-workflow.md#bilingual-pdf) for a user-requested comparison edition.
