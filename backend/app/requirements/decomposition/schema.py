from typing import Literal, Self
from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = '2.0'
SemanticType = Literal['PRODUCT','USER','ROLE','PROBLEM','GOAL','FEATURE','WORKFLOW','CONSTRAINT','PREFERENCE','DATA','INTEGRATION','METRIC','EXAMPLE','UNKNOWN']
Polarity = Literal['POSITIVE','NEGATIVE','UNKNOWN']
Priority = Literal['HIGH','NORMAL','LOW','UNSPECIFIED']
Scope = Literal['V0','FUTURE','UNSPECIFIED']
Explicitness = Literal['EXPLICIT','TENTATIVE','EXAMPLE']

class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)

class CandidateUnit(StrictModel):
    type: SemanticType
    source_span: str = Field(min_length=1, pattern=r'\S')
    normalized_value: str = Field(min_length=1, pattern=r'\S')
    polarity: Polarity
    priority: Priority
    scope: Scope
    explicitness: Explicitness
    start_offset: int | None = Field(default=None, ge=0, description='Optional raw Unicode code-point position to disambiguate repeated evidence.')

class ExtractorOutput(StrictModel):
    units: list[CandidateUnit]

class SemanticUnit(CandidateUnit):
    id: str = Field(min_length=1)
    start_offset: int = Field(ge=0)
    end_offset: int = Field(gt=0)

    @model_validator(mode='after')
    def check_offsets(self) -> Self:
        if self.end_offset - self.start_offset != len(self.source_span):
            raise ValueError('Evidence offsets do not match its raw length')
        return self

class Correction(StrictModel):
    unit_id: str
    polarity: Polarity | None = None
    scope: Scope | None = None

class VerifierOutput(StrictModel):
    unsupported_unit_ids: list[str]
    missing_spans: list[str]
    corrections: list[Correction]

class OffsetRange(StrictModel):
    start: int = Field(ge=0)
    end: int = Field(gt=0)

class ProcessedText(StrictModel):
    raw_text: str
    normalized_text: str
    offset_mapping: list[OffsetRange]
    raw_to_normalized: list[int]

class RejectedUnit(StrictModel):
    value: str
    reason: str

class DecompositionResult(StrictModel):
    schema_version: str = SCHEMA_VERSION
    status: Literal['ok','degraded','unavailable']
    model: str | None = None
    model_schema_valid: bool = False
    processed: ProcessedText
    units: list[SemanticUnit]
    rejected: list[RejectedUnit] = Field(default_factory=list)
    removed_duplicates: list[str] = Field(default_factory=list)
    verifier_used: bool = False
    verifier_missing_spans: list[str] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)

    @model_validator(mode='after')
    def raw_evidence(self) -> Self:
        for unit in self.units:
            if self.processed.raw_text[unit.start_offset:unit.end_offset] != unit.source_span:
                raise ValueError('Final evidence must equal the raw source slice')
        return self
