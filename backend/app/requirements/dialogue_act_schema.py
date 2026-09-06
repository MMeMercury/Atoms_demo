"""Dialogue actions describe intent, never mutate requirement state themselves.

REMOVE deletes an adopted requirement; REJECT declines a proposal. DEFER keeps
its meaning and moves it to FUTURE. UNKNOWN is a first-class safe result.
Evidence offsets use the same Unicode code-point convention as SemanticUnit.
Act confidence is confidence in classification, not target identity resolution.
"""
from typing import Literal, Self
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .semantic_unit_schema import SourceSpan, Priority, Scope

DialogueActType = Literal["ADD", "MODIFY", "REMOVE", "CONFIRM", "REJECT", "PRIORITIZE", "DEFER", "UNKNOWN"]

ACT_DEFINITIONS = {
    "ADD": {"definition": "提出新的需求或能力；不覆盖已有需求。", "examples": ["新增导出功能", "增加邮件提醒", "支持上传文件"]},
    "MODIFY": {"definition": "明确替换或调整已有需求的内容；旧目标与新值分别保留。", "examples": ["把目标用户从教师改为学生", "将响应时间改成1秒", "把列表替换为看板"]},
    "REMOVE": {"definition": "明确删除需求，或撤销已采纳的需求；与暂缓实现不同。", "examples": ["删除登录需求", "移除分享功能", "取消短信提醒"]},
    "CONFIRM": {"definition": "明确接受或确认需求、候选方案；不产生新的功能。", "examples": ["确认导出功能", "同意这个方案", "就按这个方案做"]},
    "REJECT": {"definition": "明确否定尚未采纳的方案或建议；不是从已确认状态中删除。", "examples": ["拒绝自动交易方案", "不同意这个建议", "不接受付费登录"]},
    "PRIORITIZE": {"definition": "调整重要程度或实现次序；未明确P级别时不猜测等级。", "examples": ["搜索优先级设为P0", "优先实现导出功能", "把登录优先级降到P2"]},
    "DEFER": {"definition": "保留需求但延后到未来版本，不能当成删除或拒绝。", "examples": ["登录以后再做", "把推荐功能延后到下一版", "暂缓社交功能"]},
    "UNKNOWN": {"definition": "动作不明确、试探性、引述或存在无法可靠区分的意图。", "examples": ["再看看吧", "这个不太对", "要不改一下？"]},
}


class DialogueAct(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    act: DialogueActType
    source_span: SourceSpan
    target_text: str = Field(min_length=1, pattern=r"\S", description="User wording for the affected requirement; may be an unresolved reference.")
    target_id: str | None = Field(default=None, min_length=1, description="Only populated by unambiguous matching against supplied context.")
    replacement: str | None = Field(default=None, min_length=1, pattern=r"\S", description="Explicit new value for MODIFY.")
    priority: Priority = "UNSPECIFIED"
    scope: Scope = "UNSPECIFIED"
    confidence: float = Field(ge=0, le=1)
    needs_resolution: bool = Field(description="True when a referenced target has not been unambiguously resolved; do not apply this action to state.")

    @model_validator(mode="after")
    def check_action(self) -> Self:
        if self.act == "MODIFY" and not self.replacement:
            raise ValueError("MODIFY requires an explicit replacement")
        if self.act != "MODIFY" and self.replacement is not None:
            raise ValueError("replacement belongs only to MODIFY")
        if self.act == "DEFER" and self.scope != "FUTURE":
            raise ValueError("DEFER must preserve the requirement in FUTURE")
        if self.act == "UNKNOWN" and self.confidence > 0.5:
            raise ValueError("UNKNOWN must remain low confidence")
        if self.needs_resolution and self.target_id is not None:
            raise ValueError("unresolved targets cannot carry a target_id")
        return self


class DialogueActBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    source_text: str = Field(min_length=1, pattern=r"\S")
    acts: list[DialogueAct] = Field(min_length=1)

    @model_validator(mode="after")
    def check_evidence(self) -> Self:
        for act in self.acts:
            span = act.source_span
            if span.end > len(self.source_text) or self.source_text[span.start:span.end] != span.text:
                raise ValueError("source_span must match the original input")
        return self


class RequirementTarget(BaseModel):
    """Optional trusted dialogue context; use exact labels, not fuzzy matching."""
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    id: str = Field(min_length=1, pattern=r"\S")
    text: str = Field(min_length=1, pattern=r"\S")
    status: Literal["CONFIRMED", "PROPOSED"]
