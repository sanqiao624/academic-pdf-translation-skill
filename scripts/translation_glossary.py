"""Resolve project preferences and bind paper-specific terminology to reviewed evidence."""
from audit_translation import compact


def resolve_glossary(items, project, paper):
    records = {item["id"]: item for item in items}
    resolved = {}

    def evidence(reference):
        item_id = reference["source_id"]
        if item_id not in records:
            raise ValueError(f"Unknown glossary source ID: {item_id}")
        item = records[item_id]
        index = reference.get("source_location", 0)
        if type(index) is not int or not 0 <= index < len(item["locations"]):
            raise ValueError(f"{item_id}: glossary source_location is outside the item")
        location = item["locations"][index]
        quote = reference["quote"]
        if not isinstance(quote, str) or not compact(quote) or compact(quote) not in compact(location.get("quote", "")):
            raise ValueError(f"{item_id}: glossary evidence must quote the reviewed location")
        return {
            "source_id": item_id, "source_location": index, "quote": quote,
            "page": location["page"], "bbox": location["bbox"],
        }

    for origin, glossary in (("project", project), ("paper", paper)):
        terms = glossary.get("terms", [])
        if not isinstance(terms, list):
            raise ValueError("A glossary needs a terms list")
        seen = set()
        for term in terms:
            unknown = set(term) - {"english", "chinese", "context", "definition", "uses"}
            if unknown:
                raise ValueError(f"Unknown glossary fields: {sorted(unknown)}")
            english, chinese = (term[field] for field in ("english", "chinese"))
            if any(not isinstance(text, str) or not text.strip() for text in (english, chinese)):
                raise ValueError("Each glossary term needs its English text and Chinese rendering")
            key = " ".join(english.split()).casefold()
            if key in seen:
                raise ValueError(f"Repeated {origin} glossary term: {english}")
            seen.add(key)
            context = term.get("context", "")
            if not isinstance(context, str):
                raise ValueError(f"{english}: glossary context must be text")
            if origin == "project" and ("definition" in term or "uses" in term):
                raise ValueError("Record source locations in the paper glossary")
            entry = {"english": english.strip(), "chinese": chinese.strip(), "origin": origin}
            if context.strip():
                entry["context"] = context.strip()
            if "definition" in term:
                entry["definition"] = evidence(term["definition"])
            if "uses" in term:
                if not isinstance(term["uses"], list):
                    raise ValueError(f"{english}: glossary uses must be a list")
                entry["uses"] = [evidence(use) for use in term["uses"]]
            resolved[key] = entry

    for term in resolved.values():
        for use in term.get("uses", []):
            item = records[use["source_id"]]
            if item["kind"] == "title":
                raise ValueError("Term wording checks belong to translated content blocks")
            item.setdefault("checks", []).append({
                "source_quote": use["quote"], "source_location": use["source_location"],
                "accepted": [term["chinese"]],
                "label": f"Use the reviewed rendering of {term['english']}: {term['chinese']}",
            })
    return {"terms": list(resolved.values())}
