from pathlib import Path
from typing import Any

import json
import sqlite3
import hashlib
import hmac
import secrets
import smtplib
import shutil
import os
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.app.agents.travel_agent import generate_trip_plan
from backend.app.agents.app_builder import analyze_requirements, build_demo, generate_product_proposal, write_prd
from backend.app.agents.fact_parser import extract_requirement_facts
from backend.app.agents.global_intent_router import route_intent, RoutingContext, IntentRoute
from typing import Literal
from backend.app.agents.agentic_generation import build_manager, _browser_executable
from backend.app.auth import JWT_SECRET, AuthUser, create_access_token, current_user, hash_password, verify_password
from backend.app.database import database, initialize_database
from backend.app.email_service import (
    EmailRecipientRejected,
    EmailTransportError,
    email_is_configured,
    send_verification_email,
)
from backend.app.email_validation import InvalidEmailAddress, normalize_email_address, validate_email_domain
from backend.app.config.settings import (
    APP_ENV,
    DATABASE_PATH,
    EMAIL_VALIDATE_MX,
    EMAIL_WEBHOOK_SECRET,
    GENERATED_ROOT,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        yield
    finally:
        build_manager.shutdown()


app = FastAPI(
    title="TravelAgent API",
    description="使用 DeepSeek 生成个性化旅行计划。",
    version="0.1.0",
    lifespan=lifespan,
)

FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"
app.mount("/assets", StaticFiles(directory=FRONTEND_DIR), name="assets")
initialize_database()


class TripPlanRequest(BaseModel):
    query: str = Field(
        min_length=2,
        examples=["我计划8月份去云南7天，预算5000元，喜欢自然景观，不喜欢赶路。"],
    )


class TripPlanResponse(BaseModel):
    plan: str


class AuthRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=128)
    name: str | None = Field(default=None, min_length=2, max_length=60)


class ProjectRequest(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    prompt: str = Field(default="", max_length=5000)
    code: str = Field(default="", max_length=1_000_000)
    analysis: str = Field(default="", max_length=50_000)
    prd: str = Field(default="", max_length=100_000)
    generation_mode: str = Field(default="local-fallback", max_length=30)
    requirement_history: str = Field(default="[]", max_length=200_000)
    requirement_state: str = Field(default="{}", max_length=100_000)
    requirement_status: str = Field(default="clarifying", max_length=30)
    requirement_round: int = Field(default=0, ge=0, le=100)


class AnalyzeRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=5000)
    history: list[dict[str, str]] = Field(default_factory=list, max_length=100)
    previous_state: dict[str, Any] = Field(default_factory=dict)
    round_number: int = Field(default=1, ge=1, le=100)


class IntentRouteRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=5000, pattern=r"\S")
    project_id: int | None = Field(default=None, ge=1)
    selected_intent: Literal["REQUIREMENT", "CODING"] | None = None


class FactExtractRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=5000)
    previous_extraction: dict[str, Any] = Field(default_factory=dict)


class SemanticDecomposeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=10000, pattern=r"\S")
    use_verifier: bool = False
    allow_external_processing: bool = Field(default=False, description="Explicit consent to send this text to the configured model provider.")


class ProductProposalRequest(BaseModel):
    extraction: dict[str, Any]
    previous_state: dict[str, Any] = Field(default_factory=dict)
    round_number: int = Field(default=1, ge=1, le=100)


class PrdRequest(AnalyzeRequest):
    analysis: str = Field(min_length=10, max_length=50_000)
    requirement_state: dict[str, Any] = Field(default_factory=dict)


class BuildRequest(AnalyzeRequest):
    prd: str = Field(min_length=10, max_length=100_000)


class AgenticBuildRequest(BaseModel):
    project_id: int = Field(ge=1)
    requirement_state: dict[str, Any]


class ModifyProductRequest(BaseModel):
    instruction: str = Field(min_length=2, max_length=2000)


class EmailCodeRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)


class EmailCodeVerifyRequest(EmailCodeRequest):
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class EmailDeliveryEvent(BaseModel):
    delivery_id: str = Field(default="", max_length=128)
    message_id: str = Field(default="", max_length=512)
    status: str = Field(max_length=30)
    reason: str = Field(default="", max_length=1000)
    code: str = Field(default="", max_length=100)


def public_user(row: sqlite3.Row) -> dict[str, str | int]:
    return {"id": row["id"], "name": row["name"], "email": row["email"]}


def validate_email(email: str) -> str:
    try:
        normalized = normalize_email_address(email)
    except InvalidEmailAddress as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return normalized


def set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        "atoms_token", token, max_age=7 * 24 * 60 * 60, httponly=True,
        samesite="strict", secure=APP_ENV == "production", path="/",
    )


def verification_hash(email: str, code: str) -> str:
    return hmac.new(JWT_SECRET.encode(), f"{email}:{code}".encode(), hashlib.sha256).hexdigest()


@app.post("/api/auth/email-code", tags=["认证"])
def request_email_code(request: EmailCodeRequest) -> dict:
    email = validate_email(request.email)
    provider_configured = email_is_configured()
    if APP_ENV == "production" and not provider_configured:
        raise HTTPException(
            status_code=503,
            detail="生产邮件服务尚未完整配置，请联系管理员。",
        )
    if provider_configured and EMAIL_VALIDATE_MX:
        mail_status = validate_email_domain(email)
        if mail_status == "undeliverable":
            raise HTTPException(
                status_code=422,
                detail="该邮箱域名没有可用的邮件服务器，请检查邮箱地址。",
            )
    now = int(time.time())
    delivery_id = secrets.token_urlsafe(24)
    with database() as connection:
        latest = connection.execute(
            "SELECT created_at FROM email_verification_codes WHERE email = ? ORDER BY created_at DESC LIMIT 1",
            (email,),
        ).fetchone()
        if latest and now - latest["created_at"] < 60:
            raise HTTPException(status_code=429, detail="发送过于频繁，请稍后再试。")
        recent_count = connection.execute(
            "SELECT COUNT(1) AS count FROM email_verification_codes WHERE email = ? AND created_at > ?",
            (email, now - 900),
        ).fetchone()["count"]
        if recent_count >= 5:
            raise HTTPException(status_code=429, detail="验证码请求次数过多，请 15 分钟后再试。")
        code = f"{secrets.randbelow(1_000_000):06d}"
        cursor = connection.execute(
            "INSERT INTO email_verification_codes (email, code_hash, expires_at, created_at) VALUES (?, ?, ?, ?)",
            (email, verification_hash(email, code), now + 600, now),
        )
        verification_id = int(cursor.lastrowid)
        connection.execute(
            """
            INSERT INTO email_deliveries
                (id, email, verification_code_id, status, created_at, updated_at)
            VALUES (?, ?, ?, 'submitting', ?, ?)
            """,
            (delivery_id, email, verification_id, now, now),
        )
    try:
        submission = send_verification_email(email, code, delivery_id)
    except (smtplib.SMTPRecipientsRefused, EmailRecipientRejected) as exc:
        failure_code = getattr(exc, "code", "recipient_refused")
        with database() as connection:
            connection.execute(
                "UPDATE email_deliveries SET status = 'rejected', failure_code = ?, failure_reason = ?, updated_at = ? WHERE id = ?",
                (failure_code, "收件服务器拒绝了该邮箱地址。", int(time.time()), delivery_id),
            )
            connection.execute("DELETE FROM email_verification_codes WHERE id = ?", (verification_id,))
        raise HTTPException(
            status_code=422,
            detail="邮件服务器拒绝了该收件地址，请检查邮箱是否正确。",
        ) from exc
    except (OSError, smtplib.SMTPException, EmailTransportError) as exc:
        failure_code = getattr(exc, "code", "email_transport_error")
        with database() as connection:
            connection.execute(
                "UPDATE email_deliveries SET status = 'failed', failure_code = ?, failure_reason = ?, updated_at = ? WHERE id = ?",
                (failure_code, "邮件服务暂时不可用。", int(time.time()), delivery_id),
            )
            connection.execute("DELETE FROM email_verification_codes WHERE id = ?", (verification_id,))
        raise HTTPException(status_code=503, detail="验证码邮件暂时无法发送，请稍后重试。") from exc
    with database() as connection:
        connection.execute(
            "UPDATE email_deliveries SET status = ?, provider_message_id = ?, updated_at = ? WHERE id = ?",
            (submission.status, submission.message_id, int(time.time()), delivery_id),
        )
    result = {
        "ok": True,
        "expires_in": 600,
        "delivery_id": delivery_id,
        "delivery_status": submission.status,
        "message": "验证码邮件已提交发送，请检查收件箱和垃圾邮件。",
    }
    if not provider_configured:
        result.update({"dev_code": code, "message": "开发模式：验证码已显示在页面中。"})
    return result


@app.get("/api/auth/email-code/status/{delivery_id}", tags=["认证"])
def email_delivery_status(delivery_id: str) -> dict:
    with database() as connection:
        delivery = connection.execute(
            "SELECT status, failure_reason, updated_at FROM email_deliveries WHERE id = ?",
            (delivery_id,),
        ).fetchone()
    if not delivery:
        raise HTTPException(status_code=404, detail="未找到该邮件发送记录。")
    messages = {
        "submitting": "验证码邮件正在提交。",
        "accepted": "验证码邮件已提交发送，最终投递状态仍可能稍后变化。",
        "development": "开发模式验证码已生成。",
        "delivered": "验证码邮件已送达。",
        "bounced": "邮件投递失败，该邮箱可能不存在或无法接收邮件。",
        "rejected": "邮件服务器拒绝了该邮箱地址。",
        "failed": "邮件服务暂时不可用，请重新发送。",
    }
    return {
        "status": delivery["status"],
        "message": delivery["failure_reason"] or messages.get(delivery["status"], "邮件状态已更新。"),
        "updated_at": delivery["updated_at"],
    }


@app.post("/api/internal/email-events", include_in_schema=False)
def receive_email_delivery_event(
    event: EmailDeliveryEvent,
    x_atoms_email_webhook_secret: str = Header(default=""),
) -> dict:
    if not EMAIL_WEBHOOK_SECRET:
        raise HTTPException(status_code=404, detail="Not found")
    if not hmac.compare_digest(x_atoms_email_webhook_secret, EMAIL_WEBHOOK_SECRET):
        raise HTTPException(status_code=401, detail="Invalid webhook secret")
    normalized_status = event.status.strip().lower()
    if normalized_status not in {"accepted", "delivered", "bounced", "rejected", "failed"}:
        raise HTTPException(status_code=422, detail="Unsupported delivery status")
    if not event.delivery_id and not event.message_id:
        raise HTTPException(status_code=422, detail="delivery_id or message_id is required")
    now = int(time.time())
    with database() as connection:
        if event.delivery_id:
            delivery = connection.execute(
                "SELECT id, verification_code_id FROM email_deliveries WHERE id = ?",
                (event.delivery_id,),
            ).fetchone()
        else:
            delivery = connection.execute(
                "SELECT id, verification_code_id FROM email_deliveries WHERE provider_message_id = ?",
                (event.message_id,),
            ).fetchone()
        if not delivery:
            raise HTTPException(status_code=404, detail="Delivery not found")
        connection.execute(
            "UPDATE email_deliveries SET status = ?, failure_code = ?, failure_reason = ?, updated_at = ? WHERE id = ?",
            (normalized_status, event.code, event.reason, now, delivery["id"]),
        )
        if normalized_status in {"bounced", "rejected", "failed"} and delivery["verification_code_id"]:
            connection.execute(
                "UPDATE email_verification_codes SET used_at = ? WHERE id = ? AND used_at IS NULL",
                (now, delivery["verification_code_id"]),
            )
    return {"ok": True}


@app.post("/api/internal/email-events/tencent-ses", include_in_schema=False)
def receive_tencent_ses_event(event: dict[str, Any], token: str = Query(default="")) -> dict:
    if not EMAIL_WEBHOOK_SECRET:
        raise HTTPException(status_code=404, detail="Not found")
    if not hmac.compare_digest(token, EMAIL_WEBHOOK_SECRET):
        raise HTTPException(status_code=401, detail="Invalid webhook token")

    event_type = str(event.get("event") or "").strip().lower()
    status_map = {
        "delivered": "delivered",
        "deferred": "accepted",
        "bounce": "bounced",
        "dropped": "rejected",
    }
    normalized_status = status_map.get(event_type)
    if not normalized_status:
        return {"ok": True, "ignored": True}

    custom_delivery_id = ""
    for key, value in event.items():
        if key.lower() == "x-tencentcloudses-cb-deliveryid":
            custom_delivery_id = str(value or "").strip()
            break
    callback_message_id = str(event.get("messageId") or "").strip()
    if not custom_delivery_id and not callback_message_id:
        raise HTTPException(status_code=422, detail="Tencent SES callback has no delivery identifier")

    reason = str(event.get("reason") or "").strip()[:1000]
    if event_type == "deferred" and not reason:
        reason = "收件服务商暂时延迟投递，腾讯云 SES 正在重试。"
    failure_code = ""
    if normalized_status in {"bounced", "rejected"}:
        failure_code = str(event.get("bounceType") or event_type).strip()[:100]
    callback_email = str(event.get("email") or "").strip().lower()
    now = int(time.time())
    with database() as connection:
        if custom_delivery_id:
            delivery = connection.execute(
                "SELECT id, email, verification_code_id FROM email_deliveries WHERE id = ?",
                (custom_delivery_id,),
            ).fetchone()
        else:
            message_candidates = {
                callback_message_id,
                callback_message_id.strip("<>"),
                f"<{callback_message_id.strip('<>')}>",
            }
            placeholders = ",".join("?" for _ in message_candidates)
            delivery = connection.execute(
                f"SELECT id, email, verification_code_id FROM email_deliveries WHERE provider_message_id IN ({placeholders})",
                tuple(message_candidates),
            ).fetchone()
        if not delivery:
            raise HTTPException(status_code=404, detail="Delivery not found")
        if callback_email and callback_email != str(delivery["email"]).lower():
            raise HTTPException(status_code=409, detail="Callback recipient does not match delivery")
        connection.execute(
            "UPDATE email_deliveries SET status = ?, failure_code = ?, failure_reason = ?, updated_at = ? WHERE id = ?",
            (normalized_status, failure_code, reason, now, delivery["id"]),
        )
        if normalized_status in {"bounced", "rejected"} and delivery["verification_code_id"]:
            connection.execute(
                "UPDATE email_verification_codes SET used_at = ? WHERE id = ? AND used_at IS NULL",
                (now, delivery["verification_code_id"]),
            )
    return {"ok": True, "status": normalized_status}


@app.post("/api/auth/email-code/verify", tags=["认证"])
def verify_email_code(request: EmailCodeVerifyRequest, response: Response) -> dict:
    email = validate_email(request.email)
    now = int(time.time())
    with database() as connection:
        verification = connection.execute(
            "SELECT id, code_hash, expires_at, attempts FROM email_verification_codes WHERE email = ? AND used_at IS NULL ORDER BY created_at DESC LIMIT 1",
            (email,),
        ).fetchone()
        if not verification or verification["expires_at"] < now:
            raise HTTPException(status_code=400, detail="验证码不存在或已过期，请重新获取。")
        if verification["attempts"] >= 5:
            raise HTTPException(status_code=429, detail="尝试次数过多，请重新获取验证码。")
        if not hmac.compare_digest(verification["code_hash"], verification_hash(email, request.code)):
            connection.execute(
                "UPDATE email_verification_codes SET attempts = attempts + 1 WHERE id = ?",
                (verification["id"],),
            )
            raise HTTPException(status_code=400, detail="验证码不正确。")
        connection.execute(
            "UPDATE email_verification_codes SET used_at = ? WHERE id = ?", (now, verification["id"])
        )
        user = connection.execute(
            "SELECT id, name, email FROM users WHERE email = ?", (email,)
        ).fetchone()
        is_new_user = user is None
        if is_new_user:
            display_name = email.split("@", 1)[0][:60]
            password_placeholder = hash_password(secrets.token_urlsafe(32))
            cursor = connection.execute(
                "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
                (display_name, email, password_placeholder),
            )
            user = connection.execute(
                "SELECT id, name, email FROM users WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
    set_auth_cookie(response, create_access_token(user["id"], user["email"]))
    return {"user": public_user(user), "is_new_user": is_new_user}


@app.get("/", include_in_schema=False)
def atoms_demo() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")


@app.post("/api/auth/register", status_code=status.HTTP_201_CREATED, tags=["认证"])
def register(request: AuthRequest, response: Response) -> dict:
    email = validate_email(request.email)
    if not request.name:
        raise HTTPException(status_code=422, detail="请输入你的名字。")
    try:
        with database() as connection:
            cursor = connection.execute(
                "INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)",
                (request.name.strip(), email, hash_password(request.password)),
            )
            user_id = cursor.lastrowid
            row = connection.execute("SELECT id, name, email FROM users WHERE id = ?", (user_id,)).fetchone()
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="该邮箱已经注册。") from exc
    set_auth_cookie(response, create_access_token(int(user_id), email))
    return {"user": public_user(row)}


@app.post("/api/auth/login", tags=["认证"])
def login(request: AuthRequest, response: Response) -> dict:
    email = validate_email(request.email)
    with database() as connection:
        row = connection.execute(
            "SELECT id, name, email, password_hash FROM users WHERE email = ?", (email,)
        ).fetchone()
    if not row or not verify_password(request.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="邮箱或密码不正确。")
    set_auth_cookie(response, create_access_token(row["id"], row["email"]))
    return {"user": public_user(row)}


@app.post("/api/auth/logout", tags=["认证"])
def logout() -> JSONResponse:
    response = JSONResponse({"ok": True})
    response.delete_cookie("atoms_token", path="/", httponly=True, samesite="strict")
    return response


@app.get("/api/auth/me", tags=["认证"])
def me(user: AuthUser = Depends(current_user)) -> dict:
    with database() as connection:
        row = connection.execute("SELECT id, name, email FROM users WHERE id = ?", (user.id,)).fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="用户不存在。")
    return {"user": public_user(row)}


@app.get("/api/projects", tags=["项目"])
def list_projects(user: AuthUser = Depends(current_user)) -> dict:
    with database() as connection:
        rows = connection.execute(
            "SELECT id, title, prompt, code, analysis, prd, generation_mode, requirement_history, requirement_state, requirement_status, requirement_round, build_state, preview_url, build_error, created_at, updated_at FROM projects WHERE user_id = ? ORDER BY updated_at DESC",
            (user.id,),
        ).fetchall()
    return {"projects": [dict(row) for row in rows]}


@app.post("/api/projects", status_code=status.HTTP_201_CREATED, tags=["项目"])
def create_project(request: ProjectRequest, user: AuthUser = Depends(current_user)) -> dict:
    with database() as connection:
        cursor = connection.execute(
            "INSERT INTO projects (user_id, title, prompt, code, analysis, prd, generation_mode, requirement_history, requirement_state, requirement_status, requirement_round) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user.id, request.title.strip(), request.prompt, request.code, request.analysis, request.prd, request.generation_mode, request.requirement_history, request.requirement_state, request.requirement_status, request.requirement_round),
        )
        row = connection.execute(
            "SELECT * FROM projects WHERE id = ? AND user_id = ?",
            (cursor.lastrowid, user.id),
        ).fetchone()
    return {"project": dict(row)}


@app.put("/api/projects/{project_id}", tags=["项目"])
def update_project(project_id: int, request: ProjectRequest, user: AuthUser = Depends(current_user)) -> dict:
    with database() as connection:
        cursor = connection.execute(
            "UPDATE projects SET title = ?, prompt = ?, code = ?, analysis = ?, prd = ?, generation_mode = ?, requirement_history = ?, requirement_state = ?, requirement_status = ?, requirement_round = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?",
            (request.title.strip(), request.prompt, request.code, request.analysis, request.prd, request.generation_mode, request.requirement_history, request.requirement_state, request.requirement_status, request.requirement_round, project_id, user.id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="项目不存在。")
        row = connection.execute(
            "SELECT * FROM projects WHERE id = ? AND user_id = ?",
            (project_id, user.id),
        ).fetchone()
    return {"project": dict(row)}


@app.delete("/api/projects/{project_id}", tags=["项目"])
def delete_project(project_id: int, user: AuthUser = Depends(current_user)) -> dict:
    with database() as connection:
        cursor = connection.execute("DELETE FROM projects WHERE id = ? AND user_id = ?", (project_id, user.id))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="项目不存在。")
    return {"ok": True}


@app.post("/api/generation/analyze", tags=["AI 生成"])
def generation_analyze(request: AnalyzeRequest, _: AuthUser = Depends(current_user)) -> dict:
    try:
        result = analyze_requirements(
            request.prompt,
            history=request.history,
            previous_state=request.previous_state,
            round_number=request.round_number,
        )
        state = result.data or {}
        return {
            "analysis": result.content,
            "state": state,
            "questions": state.get("questions", []),
            "readiness_score": state.get("readiness_score", 0),
            "ready_for_document": state.get("ready_for_document", False),
            "build_readiness": state.get("build_readiness", {}),
            "workflow_state": state.get("workflow_state", "EVALUATE_READINESS"),
            "mode": result.mode,
        }
    except Exception as exc:
        raise HTTPException(status_code=502, detail="需求分析 Agent 调用失败，请检查模型配置。") from exc


@app.post("/api/intent/route", response_model=IntentRoute, tags=["AI 生成"])
def global_intent_route(request: IntentRouteRequest, user: AuthUser = Depends(current_user)) -> IntentRoute:
    context = RoutingContext()
    if request.project_id is not None:
        row = owned_project(request.project_id, user)
        try:
            state = json.loads(row["requirement_state"] or "{}")
        except (ValueError, TypeError):
            state = {}
        if not isinstance(state, dict):
            state = {}
        raw_questions = state.get("questions")
        questions = [q for q in raw_questions if isinstance(q, dict)] if isinstance(raw_questions, list) else []
        context = RoutingContext(
            has_workspace=row["build_state"] == "PREVIEW_READY" and bool(row["workspace_path"]),
            requirement_question_pending=row["requirement_status"] == "clarifying" and bool(questions),
            answer_options=[option for q in questions for option in (q.get("options") if isinstance(q.get("options"), list) else []) if isinstance(option, str)],
        )
    return route_intent(request.prompt, context, request.selected_intent)


@app.post("/api/generation/extract", tags=["AI 生成"])
def generation_extract(request: FactExtractRequest, _: AuthUser = Depends(current_user)) -> dict:
    try:
        result = extract_requirement_facts(request.prompt, request.previous_extraction)
        return {
            "extraction": result.extraction,
            "validation": result.extraction.get("validation", {}),
            "mode": result.mode,
        }
    except Exception as exc:
        raise HTTPException(status_code=502, detail="事实提取器调用失败，请稍后重试。") from exc


@app.post("/api/requirements/decompose", tags=["AI 生成"])
def semantic_decompose(request: SemanticDecomposeRequest, _: AuthUser = Depends(current_user)) -> dict:
    from backend.app.requirements.decomposition.pipeline import decompose
    from backend.app.requirements.decomposition.llm import LLMExtractor
    from backend.app.config import settings
    extractor = None
    if request.allow_external_processing and settings.DEEPSEEK_API_KEY:
        extractor = LLMExtractor(settings.DEEPSEEK_MODEL, settings.DEEPSEEK_API_KEY, settings.DEEPSEEK_BASE_URL)
    return decompose(request.text, extractor, request.use_verifier).model_dump()


@app.post("/api/generation/propose", tags=["AI 生成"])
def generation_propose(request: ProductProposalRequest, _: AuthUser = Depends(current_user)) -> dict:
    try:
        result = generate_product_proposal(
            request.extraction,
            previous_state=request.previous_state,
            round_number=request.round_number,
        )
        state = result.data or {}
        return {
            "analysis": result.content,
            "state": state,
            "questions": state.get("questions", []),
            "readiness_score": state.get("readiness_score", 0),
            "ready_for_document": state.get("ready_for_document", False),
            "build_readiness": state.get("build_readiness", {}),
            "workflow_state": state.get("workflow_state", "EVALUATE_READINESS"),
            "mode": result.mode,
        }
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="产品方案生成器调用失败，请稍后重试。") from exc


@app.post("/api/generation/prd", tags=["AI 生成"])
def generation_prd(request: PrdRequest, _: AuthUser = Depends(current_user)) -> dict:
    try:
        result = write_prd(
            request.prompt,
            request.analysis,
            requirement_state=request.requirement_state,
            history=request.history,
        )
        return {"prd": result.content, "mode": result.mode}
    except Exception as exc:
        raise HTTPException(status_code=502, detail="PRD Agent 调用失败，请稍后重试。") from exc


@app.post("/api/generation/build", tags=["AI 生成"])
def generation_build(request: BuildRequest, _: AuthUser = Depends(current_user)) -> dict:
    try:
        result = build_demo(request.prompt, request.prd)
        return {"code": result.content, "mode": result.mode}
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Builder Agent 调用失败，请稍后重试。") from exc


def owned_project(project_id: int, user: AuthUser) -> sqlite3.Row:
    with database() as connection:
        row = connection.execute("SELECT * FROM projects WHERE id = ? AND user_id = ?", (project_id, user.id)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="项目不存在。")
    return row


def build_payload(row: sqlite3.Row) -> dict[str, Any]:
    def parsed(name: str, fallback: Any) -> Any:
        try:
            return json.loads(row[name] or "")
        except (json.JSONDecodeError, TypeError):
            return fallback
    return {
        "projectId": row["id"],
        "state": row["build_state"],
        "buildSpec": parsed("build_spec", {}),
        "implementationPlan": parsed("implementation_plan", {}),
        "workspacePath": row["workspace_path"],
        "previewUrl": row["preview_url"],
        "error": row["build_error"],
        "events": parsed("build_events", []),
    }


@app.post("/api/agentic-builds", status_code=status.HTTP_202_ACCEPTED, tags=["Agentic Build"])
def start_agentic_build(request: AgenticBuildRequest, user: AuthUser = Depends(current_user)) -> dict:
    row = owned_project(request.project_id, user)
    readiness = request.requirement_state.get("build_readiness") or {}
    if not readiness.get("ready") or request.requirement_state.get("workflow_state") != "REQUIREMENT_READY":
        raise HTTPException(status_code=409, detail="项目尚未达到 REQUIREMENT_READY。")
    if row["build_state"] in {"BUILD_SPEC_GENERATING", "PLANNING", "GENERATING", "BUILDING", "REPAIRING", "PREVIEW_STARTING", "MODIFYING"}:
        raise HTTPException(status_code=409, detail="项目已有构建任务正在运行。")
    with database() as connection:
        connection.execute("UPDATE projects SET build_state = 'REQUIREMENT_READY', build_events = '[]', build_error = '', requirement_status = 'building' WHERE id = ? AND user_id = ?", (request.project_id, user.id))
    build_manager.start(user.id, request.project_id, request.requirement_state)
    return {"projectId": request.project_id, "state": "BUILD_SPEC_GENERATING"}


@app.get("/api/agentic-builds/{project_id}", tags=["Agentic Build"])
def get_agentic_build(project_id: int, user: AuthUser = Depends(current_user)) -> dict:
    row = owned_project(project_id, user)
    if row["build_state"] == "PREVIEW_READY":
        dist = build_manager.workspace_for(user.id, project_id) / "dist"
        public_url = f"/generated-preview/{project_id}/"
        if dist.is_dir() and row["preview_url"] != public_url:
            with database() as connection:
                connection.execute("UPDATE projects SET preview_url = ? WHERE id = ? AND user_id = ?", (public_url, project_id, user.id))
            row = owned_project(project_id, user)
    return build_payload(row)


def generated_dist(project_id: int, user: AuthUser) -> Path:
    owned_project(project_id, user)
    dist = (build_manager.workspace_for(user.id, project_id) / "dist").resolve()
    if not dist.is_dir() or not (dist / "index.html").is_file():
        raise HTTPException(status_code=404, detail="生成应用尚未构建。")
    return dist


@app.get("/generated-preview/{project_id}/", include_in_schema=False)
def generated_preview_index(project_id: int, user: AuthUser = Depends(current_user)) -> Response:
    index = generated_dist(project_id, user) / "index.html"
    html = index.read_text(encoding="utf-8").replace('src="/assets/', 'src="./assets/').replace('href="/assets/', 'href="./assets/')
    return Response(content=html, media_type="text/html", headers={"Cache-Control": "no-store"})


@app.get("/generated-preview/{project_id}/{asset_path:path}", include_in_schema=False)
def generated_preview_asset(project_id: int, asset_path: str, user: AuthUser = Depends(current_user)) -> FileResponse:
    dist = generated_dist(project_id, user)
    relative = asset_path.replace("\\", "/").lstrip("/")
    target = (dist / relative).resolve()
    if dist not in target.parents or not target.is_file():
        raise HTTPException(status_code=404, detail="Preview 文件不存在。")
    return FileResponse(target, headers={"Cache-Control": "no-cache"})


@app.get("/api/agentic-builds/{project_id}/files", tags=["Agentic Build"])
def list_workspace_files(project_id: int, user: AuthUser = Depends(current_user)) -> dict:
    row = owned_project(project_id, user)
    workspace = Path(row["workspace_path"] or build_manager.workspace_for(user.id, project_id)).resolve()
    expected = build_manager.workspace_for(user.id, project_id).resolve()
    if workspace != expected or not workspace.is_dir():
        return {"files": []}
    files = sorted(str(path.relative_to(workspace)).replace("\\", "/") for path in workspace.rglob("*") if path.is_file() and "node_modules" not in path.parts and "dist" not in path.parts)
    return {"files": files}


@app.get("/api/agentic-builds/{project_id}/file", tags=["Agentic Build"])
def read_workspace_file(project_id: int, path: str = Query(min_length=1, max_length=500), user: AuthUser = Depends(current_user)) -> dict:
    owned_project(project_id, user)
    workspace = build_manager.workspace_for(user.id, project_id).resolve()
    target = (workspace / path.replace("\\", "/").lstrip("/")).resolve()
    if workspace not in target.parents or not target.is_file() or "node_modules" in target.parts or "dist" in target.parts:
        raise HTTPException(status_code=404, detail="文件不存在。")
    return {"path": str(target.relative_to(workspace)).replace("\\", "/"), "content": target.read_text(encoding="utf-8")}


@app.post("/api/agentic-builds/{project_id}/modify", status_code=status.HTTP_202_ACCEPTED, tags=["Agentic Build"])
def modify_generated_product(project_id: int, request: ModifyProductRequest, user: AuthUser = Depends(current_user)) -> dict:
    row = owned_project(project_id, user)
    if row["build_state"] != "PREVIEW_READY":
        raise HTTPException(status_code=409, detail="只有 PREVIEW_READY 项目可以进行局部修改。")
    build_manager.modify(user.id, project_id, request.instruction.strip())
    return {"projectId": project_id, "state": "MODIFYING", "intent": "MODIFY_PRODUCT"}


@app.get("/health", tags=["系统"])
@app.get("/api/health", tags=["System"])
def health_check() -> dict[str, Any]:
    checks: dict[str, Any] = {}
    try:
        with database() as connection:
            connection.execute("SELECT 1").fetchone()
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"error: {exc}"
    checks["node"] = "ok" if (shutil.which("npm") or shutil.which("npm.cmd")) else "missing"
    checks["browser"] = "ok" if _browser_executable() else "missing"
    try:
        GENERATED_ROOT.mkdir(parents=True, exist_ok=True)
        checks["generatedStorage"] = "ok" if os.access(GENERATED_ROOT, os.W_OK) else "read-only"
    except Exception as exc:
        checks["generatedStorage"] = f"error: {exc}"
    if not all(value == "ok" for value in checks.values()):
        raise HTTPException(status_code=503, detail={"status": "degraded", "checks": checks})
    return {"status": "ok", "environment": APP_ENV, "checks": checks, "databasePath": str(DATABASE_PATH), "generatedRoot": str(GENERATED_ROOT)}


@app.post("/travel/plan", response_model=TripPlanResponse, tags=["旅行规划"])
def create_trip_plan(request: TripPlanRequest) -> TripPlanResponse:
    try:
        return TripPlanResponse(plan=generate_trip_plan(request.query))
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="调用 DeepSeek API 失败，请稍后重试。") from exc
