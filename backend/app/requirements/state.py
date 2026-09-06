"""Merge validated turns, keeping evidence provenance and inference separate."""
from copy import deepcopy
from .ontology import ONTOLOGY_FIELDS


def merge_requirement_state(current, previous):
    result = deepcopy(current)
    old = previous.get("fact_extraction") or {}
    for key in ("validated_facts", "unmapped_facts", "candidate_assumptions"):
        values = []
        for origin in (old, current):
            for fact in origin.get(key) or []:
                if key == "validated_facts" and fact.get("status") not in {"explicit", "normalized_explicit"}:
                    continue
                item = deepcopy(fact)
                item.setdefault("source_text", origin.get("source_text", ""))
                corrections = current.get("corrections") or []
                if origin is old and any(c.get("field") == item.get("field") and c.get("previous_value") == item.get("value") for c in corrections):
                    continue
                signature = (item.get("field"), item.get("value", item.get("claim")), item.get("status"))
                if not any((v.get("field"), v.get("value", v.get("claim")), v.get("status")) == signature for v in values):
                    values.append(item)
        result[key] = values
    result["confirmed_facts"] = deepcopy(result["validated_facts"])
    result["user_facts"] = [f for f in result["validated_facts"] if f["status"] == "explicit"]
    result["normalized_facts"] = [f for f in result["validated_facts"] if f["status"] == "normalized_explicit"]
    result["missing_fields"] = sorted(ONTOLOGY_FIELDS - {f["field"] for f in result["validated_facts"]})
    return result
