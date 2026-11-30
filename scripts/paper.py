"""Read the translation manifest. Inline formatting is deliberately limited."""
import json
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET


def inline(text):
    root = ET.fromstring("<text>" + text + "</text>")
    for node in root.iter():
        if node is root:
            continue
        if node.tag == "link":
            if set(node.attrib) != {"href"} or urlsplit(node.attrib["href"]).scheme not in {"http", "https", "mailto"}:
                raise ValueError("Links require an http, https or mailto href")
        elif node.tag not in {"b", "sub", "super"} or node.attrib:
            raise ValueError(f"Unsupported inline markup: {node.tag}")
    return root


def read_paper(path):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    for name in ("english_title", "chinese_title"):
        if not isinstance(data.get(name), str) or not data[name].strip():
            raise ValueError(f"Missing {name}")
    if not isinstance(data.get("blocks"), list) or not data["blocks"]:
        raise ValueError("Provide ordered content blocks")
    return data


def text_fields(block):
    kind = block["kind"]
    if kind == "figure":
        yield block["caption"]
        if block.get("key"):
            yield block["key"]
    elif kind == "table":
        yield block["caption"]
        for row in block["rows"]:
            yield from row
    elif kind in {"heading", "paragraph", "meta", "reference", "note"}:
        yield block["text"]
    else:
        raise ValueError(f"Unknown block kind: {kind}")
