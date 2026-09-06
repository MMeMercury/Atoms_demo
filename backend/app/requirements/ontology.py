"""Single source of truth for requirement fields and signal mapping."""
import json
from pathlib import Path

ONTOLOGY = json.loads(Path(__file__).with_name("requirement_ontology.json").read_text())
FIELDS = {field["key"]: field for category in ONTOLOGY["categories"] for field in category["fields"]}
ONTOLOGY_FIELDS = set(FIELDS) - {"UNMAPPED"}
SIGNAL_TO_ONTOLOGY = {signal: field["key"] for field in FIELDS.values() for signal in field.get("signals", [])}
MAPPING_THRESHOLD = ONTOLOGY["mapping_confidence_threshold"]

def field_label(key):
    return FIELDS.get(key, FIELDS["UNMAPPED"])["name"]
