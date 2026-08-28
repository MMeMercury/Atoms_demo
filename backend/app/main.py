from pathlib import Path

import sqlite3
import hashlib
import hmac
import secrets
import smtplib
import time

from fastapi import Depends, FastAPI, HTTPException, Response, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.app.agents.travel_agent import generate_trip_plan
from backend.app.auth import JWT_SECRET, AuthUser, create_access_token, current_user, hash_password, verify_password
from backend.app.database import database, initialize_database
from backend.app.email_service import send_verification_email, smtp_is_configured


app = FastAPI(
    title="TravelAgent API",
    description="使用 DeepSeek 生成个性化旅行计划。",
    version="0.1.0",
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


class EmailCodeRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)


class EmailCodeVerifyRequest(EmailCodeRequest):
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


def public_user(row: sqlite3.Row) -> dict[str, str | int]:
    return {"id": row["id"], "name": row["name"], "email": row["email"]}


def validate_email(email: str) -> str:
    normalized = email.strip().lower()
    if normalized.count("@") != 1 or "." not in normalized.split("@", 1)[1]:
        raise HTTPException(status_code=422, detail="请输入有效的邮箱地址。")
    return normalized


def set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        "atoms_token", token, max_age=7 * 24 * 60 * 60, httponly=True,
        samesite="strict", secure=False, path="/",
    )


def verification_hash(email: str, code: str) -> str:
    return hmac.new(JWT_SECRET.encode(), f"{email}:{code}".encode(), hashlib.sha256).hexdigest()


@app.post("/api/auth/email-code", tags=["认证"])
def request_email_code(request: EmailCodeRequest) -> dict:
    email = validate_email(request.email)
    now = int(time.time())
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
        connection.execute(
            "INSERT INTO email_verification_codes (email, code_hash, expires_at, created_at) VALUES (?, ?, ?, ?)",
            (email, verification_hash(email, code), now + 600, now),
        )
    try:
        send_verification_email(email, code)
    except (OSError, smtplib.SMTPException) as exc:
        raise HTTPException(status_code=503, detail="验证码邮件暂时无法发送，请稍后重试。") from exc
    result = {"ok": True, "expires_in": 600, "message": "验证码已发送，请检查邮箱。"}
    if not smtp_is_configured():
        result.update({"dev_code": code, "message": "开发模式：验证码已显示在页面中。"})
    return result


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
            "SELECT id, title, prompt, code, created_at, updated_at FROM projects WHERE user_id = ? ORDER BY updated_at DESC",
            (user.id,),
        ).fetchall()
    return {"projects": [dict(row) for row in rows]}


@app.post("/api/projects", status_code=status.HTTP_201_CREATED, tags=["项目"])
def create_project(request: ProjectRequest, user: AuthUser = Depends(current_user)) -> dict:
    with database() as connection:
        cursor = connection.execute(
            "INSERT INTO projects (user_id, title, prompt, code) VALUES (?, ?, ?, ?)",
            (user.id, request.title.strip(), request.prompt, request.code),
        )
        row = connection.execute("SELECT * FROM projects WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return {"project": dict(row)}


@app.put("/api/projects/{project_id}", tags=["项目"])
def update_project(project_id: int, request: ProjectRequest, user: AuthUser = Depends(current_user)) -> dict:
    with database() as connection:
        cursor = connection.execute(
            "UPDATE projects SET title = ?, prompt = ?, code = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND user_id = ?",
            (request.title.strip(), request.prompt, request.code, project_id, user.id),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="项目不存在。")
        row = connection.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    return {"project": dict(row)}


@app.delete("/api/projects/{project_id}", tags=["项目"])
def delete_project(project_id: int, user: AuthUser = Depends(current_user)) -> dict:
    with database() as connection:
        cursor = connection.execute("DELETE FROM projects WHERE id = ? AND user_id = ?", (project_id, user.id))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="项目不存在。")
    return {"ok": True}


@app.get("/health", tags=["系统"])
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/travel/plan", response_model=TripPlanResponse, tags=["旅行规划"])
def create_trip_plan(request: TripPlanRequest) -> TripPlanResponse:
    try:
        return TripPlanResponse(plan=generate_trip_plan(request.query))
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="调用 DeepSeek API 失败，请稍后重试。") from exc
