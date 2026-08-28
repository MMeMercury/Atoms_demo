from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from backend.app.config.settings import (
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MODEL,
    require_deepseek_api_key,
)


SYSTEM_PROMPT = """你是一名专业旅行规划师。请根据用户需求生成清晰、可执行的中文旅行方案。
方案应包含：
1. 按天安排的行程
2. 景点与体验推荐
3. 城际及当地交通建议
4. 住宿区域建议
5. 分项预算估算与总预算
6. 必要的季节、安全和预约提醒

尊重用户的预算、节奏与偏好；信息不足时明确说明合理假设。"""


def _create_llm() -> ChatOpenAI:
    return ChatOpenAI(
        model=DEEPSEEK_MODEL,
        api_key=require_deepseek_api_key(),
        base_url=DEEPSEEK_BASE_URL,
        temperature=0.7,
    )


def generate_trip_plan(user_input: str) -> str:
    response = _create_llm().invoke(
        [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=user_input),
        ]
    )
    return str(response.content)

