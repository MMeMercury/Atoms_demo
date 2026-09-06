"""Conservative global workflow selection; separate from build authorization.

Confidence is a deterministic rule score, not a calibrated probability.
"""
import re
from typing import Literal, Self
from pydantic import BaseModel, ConfigDict, Field, model_validator

Intent = Literal["REQUIREMENT", "CODING", "UNKNOWN"]
Workflow = Literal["REQUIREMENT_DISCOVERY", "CODING_WORKSPACE", "CLARIFICATION"]
WORKFLOWS = {"REQUIREMENT":"REQUIREMENT_DISCOVERY","CODING":"CODING_WORKSPACE","UNKNOWN":"CLARIFICATION"}

class RoutingContext(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    has_workspace: bool = False
    answer_options: list[str] = Field(default_factory=list)
    requirement_question_pending: bool = False

class IntentRoute(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    primary_intent: Intent
    confidence: float = Field(ge=0,le=1)
    secondary_intent: Literal["REQUIREMENT","CODING"] | None = None
    workflow: Workflow
    reason: str

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.workflow != WORKFLOWS[self.primary_intent]:
            raise ValueError("Intent and workflow disagree")
        if self.secondary_intent == self.primary_intent:
            raise ValueError("Secondary intent must differ")
        if self.primary_intent == "UNKNOWN" and (self.confidence>.5 or self.secondary_intent is not None):
            raise ValueError("UNKNOWN must be low confidence without speculative secondary intent")
        return self

_REQUIREMENT = re.compile(r"需求|目标用户|业务目标|业务规则|用户痛点|产品范围|功能范围|优先级|第一版|MVP|V0|PRD|产品方案|使用场景|验收标准|核心功能|面向|服务于|角色|暂不包含|以后再做|未来版本|暂缓|不需要|不做登录|权限规则",re.I)
_PRODUCT = re.compile(r"(?:想|希望|需要|帮我|请)?(?:做|设计|规划|开发|创建|搭建)(?:一个|一款|个|一套)?.{0,45}(?:工具|应用|系统|平台|网站|小程序|助手|页面|管理器|仪表盘)|(?:支持|需要|新增|增加|添加|取消|删除|保留).{1,30}(?:功能|任务|提醒|报表|登录|导出|搜索|支付|记录|订单)|(?:希望|目标是).{0,40}(?:提高|降低|减少)|(?:预算|响应时间|准确率|并发|部署环境)|(?:必须使用|必须部署)|(?:作为|用户是)|(?:界面|页面).{0,15}(?:简洁|简单|风格)",re.I)
_CODING = re.compile(r"(?:写|编写|生成|修改|审查|解释|优化|重构|检查).{0,20}(?:代码|函数|组件|单元测试|测试用例|SQL|脚本|接口)|(?:修复|调试|排查|定位|解决).{1,35}(?:bug|错误|报错|白屏|崩溃|异常|失败|问题|泄漏)|(?:运行|执行).{0,18}(?:测试|构建|npm|pytest|脚本)|(?:实现|修复|重构).{0,15}(?:函数|组件|接口|算法)|(?:代码|函数|组件|接口).{0,18}(?:报错|重构|实现|修复)|(?:npm|pytest|tsc|编译|构建).{0,12}(?:失败|报错)|TypeError|ReferenceError|SyntaxError|Traceback|```|(?:修复|修改|检查).{0,35}\.(?:py|tsx?|jsx?|vue|sql)|(?:部署|发布).{0,12}(?:当前|现有|这个|已完成).{0,15}(?:项目|应用|网站)|(?:git diff|pull request).{0,12}(?:审查|检查)|(?:开始构建|开始写代码|直接实现)|(?:测试).{0,10}(?:不通过|失败)",re.I)
_PLAN_ONLY = re.compile(r"(?:先|只|仅)(?:帮我|给我)?(?:讨论|梳理|分析|确认|定义|设计|规划).{0,12}(?:需求|范围|方案|功能)|(?:不要|别|暂不|不用|不需要).{0,6}(?:写代码|编写代码|修改代码|实现功能|开始构建)",re.I)
_CHANGE = re.compile(r"(?:增加|添加|删除|移除|修改|改成|换成|调整|改为).{1,35}(?:按钮|颜色|背景|布局|字体|表单|页面|筛选|排序|任务|功能|提醒|报表|登录|导出|搜索|记录)|(?:按钮|背景|字体|布局).{0,20}(?:改成|换成|改为)")
_AMBIGUOUS = re.compile(r"^(?:你好|谢谢|好的|嗯|继续|开始吧|就这样|再看看|改一下|优化一下|修一下|帮帮我|怎么办|这个不对|随便|不知道|再说吧|React|Python|代码|需求|登录|数据库)[。！!？? ]*$",re.I)

def route_intent(text: str, context: RoutingContext | None = None, selected_intent: Literal["REQUIREMENT","CODING"] | None = None) -> IntentRoute:
    if not isinstance(text,str) or not text.strip() or len(text)>5000:
        raise ValueError("Input must contain 1-5000 characters")
    context=context or RoutingContext()
    text=text.strip()
    def result(intent,confidence,reason,secondary=None):
        return IntentRoute(primary_intent=intent,confidence=confidence,secondary_intent=secondary,workflow=WORKFLOWS[intent],reason=reason)
    if selected_intent:
        if selected_intent not in {"REQUIREMENT","CODING"}:
            raise ValueError("Invalid explicit workflow choice")
        return result(selected_intent,1.0,"按用户明确选择进入工作流")
    if context.requirement_question_pending and (text in context.answer_options or re.match(r"^(?:问题\s*)?Q?\d+\s*[：:]\s*\S",text,re.I)):
        return result("REQUIREMENT",.96,"回答当前需求澄清问题")
    if _AMBIGUOUS.fullmatch(text):
        return result("UNKNOWN",.25,"尚不能确定是讨论需求还是操作代码")
    coding=bool(_CODING.search(text))
    requirement=bool(_REQUIREMENT.search(text) or _PRODUCT.search(text))
    if _PLAN_ONLY.search(text):
        later=bool(re.search(r"(?:再|然后).{0,8}(?:写代码|实现|编写代码)",text))
        return result("REQUIREMENT",.96,"先明确需求范围", "CODING" if later else None)
    if re.match(r"^(?:我)?(?:想|希望|需要)?(?:做|设计|规划|开发|创建|搭建)(?:一个|一款|一套)",text) and _PRODUCT.search(text):
        return result("REQUIREMENT",.92,"描述想要的产品，产品中的编程能力不是本轮代码操作")
    if coding:
        return result("CODING",.96,"明确请求代码实现、调试或工程操作", "REQUIREMENT" if requirement else None)
    if _REQUIREMENT.search(text):
        return result("REQUIREMENT",.94,"描述或调整产品需求")
    if context.has_workspace and _CHANGE.search(text):
        return result("CODING",.90,"对已有应用提出具体界面或能力修改")
    if requirement:
        return result("REQUIREMENT",.90,"表达产品想法、能力或约束")
    return result("UNKNOWN",.30,"信息不足，需要用户选择工作流")
