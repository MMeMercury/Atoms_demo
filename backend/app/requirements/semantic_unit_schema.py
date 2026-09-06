"""Typed intermediate representation before ontology mapping.

All seven fields are required. UNSPECIFIED preserves absent priority/scope;
normalization must preserve meaning and does not change explicitness.
NEGATIVE + V0 excludes a capability from V0, not necessarily forever.
TENTATIVE means the user is exploring an idea; INFERRED means AI-added meaning.
Neither is a confirmed requirement. Type names follow existing parser signals,
but this module does not map units into ontology or modify the build pipeline.

Use SemanticUnitBatch.model_validate(payload) at the extraction boundary to
verify every source_span against source_text. JSON Schema validates structure;
Python validators additionally check cross-field offsets and exact evidence.
Offsets are Python Unicode code points, zero-based, end-exclusive (not UTF-16
JavaScript indices). Overlapping spans are allowed for shared qualifiers.
"""
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SemanticType = Literal[
    "PRODUCT_IDEA", "USER_PROBLEM", "USER_GROUP", "USER_ROLE", "GOAL",
    "FEATURE", "WORKFLOW", "USAGE_SCENARIO", "BUSINESS_RULE", "CONSTRAINT",
    "SUCCESS_METRIC", "PRIORITY", "IN_SCOPE", "REJECTION", "REFERENCE_PRODUCT",
    "PREFERENCE", "CORRECTION", "EXAMPLE", "UNKNOWN",
]
Polarity = Literal["POSITIVE", "NEGATIVE", "UNSPECIFIED"]
Priority = Literal["P0", "P1", "P2", "P3", "UNSPECIFIED"]
Scope = Literal["V0", "FUTURE", "CURRENT", "UNSPECIFIED"]
Explicitness = Literal["EXPLICIT", "TENTATIVE", "INFERRED"]


class SourceSpan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    text: str = Field(min_length=1, pattern=r"\S", description="Exact source evidence, including relevant negation, version and tentative qualifiers.")
    start: int = Field(ge=0, description="Inclusive Unicode code-point offset.")
    end: int = Field(gt=0, description="Exclusive Unicode code-point offset.")

    @model_validator(mode="after")
    def check_length(self) -> Self:
        if self.end <= self.start or self.end - self.start != len(self.text):
            raise ValueError("source_span offsets must match the evidence length")
        return self


class SemanticUnit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    type: SemanticType = Field(description="Meaning-first signal type, before ontology mapping.")
    source_span: SourceSpan
    normalized_value: str = Field(min_length=1, pattern=r"\S", description="One independently meaningful proposition; keep conditions and qualifiers, never invent details.")
    polarity: Polarity = Field(description="NEGATIVE excludes/rejects; use UNSPECIFIED when the direction is unclear.")
    priority: Priority = Field(description="Only assign P0-P3 when supported; relative wording may remain in normalized_value with UNSPECIFIED.")
    scope: Scope = Field(description="V0 is first release, FUTURE is deferred, CURRENT is the current version; absent scope stays UNSPECIFIED.")
    explicitness: Explicitness = Field(description="EXPLICIT is a definite user statement; TENTATIVE is user exploration; INFERRED is AI-added meaning.")


class SemanticUnitBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    source_text: str = Field(min_length=1, pattern=r"\S")
    units: list[SemanticUnit] = Field(min_length=1, description="One input may produce multiple units with shared evidence spans.")

    @model_validator(mode="after")
    def check_evidence(self) -> Self:
        for unit in self.units:
            span = unit.source_span
            if span.end > len(self.source_text) or self.source_text[span.start:span.end] != span.text:
                raise ValueError("source_span must point to the exact original source_text")
        return self
