import json
import os
import re
import base64
import hashlib
import secrets
import shutil
import socket
import struct
import subprocess
import threading
import time
import tempfile
import urllib.request
import urllib.parse
from html.parser import HTMLParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.database import database
from backend.app.config.settings import GENERATED_ROOT


ProjectBuildState = Literal[
    "DISCOVERY", "REQUIREMENT_READY", "BUILD_SPEC_GENERATING", "PLANNING",
    "GENERATING", "BUILDING", "REPAIRING", "PREVIEW_STARTING",
    "PREVIEW_READY", "MODIFYING", "FAILED",
]
MAX_REPAIR_ATTEMPTS = 3


class BuildProject(BaseModel):
    name: str
    type: Literal["web_app"] = "web_app"
    description: str = Field(min_length=1)


class BuildPage(BaseModel):
    id: str
    name: str
    purpose: str


class BuildFeature(BaseModel):
    id: str
    name: str
    description: str
    priority: Literal["P0", "P1"]


class PrototypeConstraints(BaseModel):
    authentication: bool = False
    database: bool = False
    externalApi: bool = False
    mockDataAllowed: bool = True


class BuildSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: BuildProject
    targetUsers: list[str]
    goals: list[str]
    coreWorkflow: list[str] = Field(min_length=1)
    pages: list[BuildPage]
    features: list[BuildFeature] = Field(min_length=1)
    nonGoals: list[str]
    assumptions: list[str]
    prototypeConstraints: PrototypeConstraints


class PlanItem(BaseModel):
    name: str
    responsibility: str


class PlanFile(BaseModel):
    path: str
    purpose: str


class CoreInteractionContract(BaseModel):
    initialVisibleState: str = Field(min_length=1)
    primaryAction: str = Field(min_length=1)
    expectedStateChange: str = Field(min_length=1)


class ImplementationPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    appSummary: str
    pages: list[PlanItem]
    components: list[PlanItem]
    states: list[PlanItem]
    mockData: list[PlanItem]
    files: list[PlanFile]
    buildSteps: list[str]
    coreInteractionContract: CoreInteractionContract = Field(default_factory=lambda: CoreInteractionContract(initialVisibleState="显示核心工作区", primaryAction="执行核心操作", expectedStateChange="页面立即显示操作结果"))


class BuildResult(BaseModel):
    success: bool
    exitCode: int
    stdout: str
    stderr: str
    durationMs: int


class PreviewInstance(BaseModel):
    projectId: int
    port: int
    url: str
    processId: int | None = None


class PreviewValidationResult(BaseModel):
    success: bool
    httpStatus: int | None = None
    rootMounted: bool = False
    hasVisibleContent: bool = False
    visibleTextLength: int = 0
    runtimeErrors: list[str] = Field(default_factory=list)
    reason: str | None = None


class _RootInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.in_root = False
        self.depth = 0
        self.root_found = False
        self.child_elements = 0
        self.text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = dict(attrs)
        if attrs_dict.get("id") == "root":
            self.in_root = True
            self.root_found = True
            self.depth = 1
        elif self.in_root:
            self.depth += 1
            if tag not in {"script", "style"}:
                self.child_elements += 1

    def handle_endtag(self, tag: str) -> None:
        if self.in_root:
            self.depth -= 1
            if self.depth <= 0:
                self.in_root = False

    def handle_data(self, data: str) -> None:
        if self.in_root and data.strip():
            self.text.append(data.strip())


def _browser_executable() -> str | None:
    candidates = [
        shutil.which("chrome"), shutil.which("msedge"), shutil.which("chromium"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome",
    ]
    return next((str(path) for path in candidates if path and Path(path).is_file()), None)


class _CdpSocket:
    def __init__(self, websocket_url: str):
        parsed = urllib.parse.urlparse(websocket_url)
        self.socket = socket.create_connection((parsed.hostname or "127.0.0.1", parsed.port or 80), timeout=5)
        key = base64.b64encode(secrets.token_bytes(16)).decode()
        request = f"GET {parsed.path} HTTP/1.1\r\nHost: {parsed.netloc}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        self.socket.sendall(request.encode())
        response = self.socket.recv(4096)
        if b" 101 " not in response:
            raise RuntimeError("Chrome DevTools WebSocket handshake failed")

    def send(self, value: dict[str, Any]) -> None:
        payload = json.dumps(value).encode()
        mask = secrets.token_bytes(4)
        length = len(payload)
        header = bytearray([0x81])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126); header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127); header.extend(struct.pack("!Q", length))
        header.extend(mask)
        header.extend(bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload)))
        self.socket.sendall(header)

    def receive(self, timeout: float = 1.0) -> dict[str, Any] | None:
        self.socket.settimeout(timeout)
        try:
            first = self.socket.recv(2)
            if len(first) < 2:
                return None
            opcode, length = first[0] & 0x0F, first[1] & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._exact(8))[0]
            payload = self._exact(length)
            if opcode == 8:
                return None
            return json.loads(payload.decode("utf-8", errors="replace"))
        except socket.timeout:
            return None

    def _exact(self, length: int) -> bytes:
        chunks = bytearray()
        while len(chunks) < length:
            chunk = self.socket.recv(length - len(chunks))
            if not chunk:
                raise RuntimeError("Chrome DevTools socket closed")
            chunks.extend(chunk)
        return bytes(chunks)

    def close(self) -> None:
        self.socket.close()


def validate_preview_runtime(url: str) -> PreviewValidationResult:
    try:
        with urllib.request.urlopen(url, timeout=8) as response:
            status = response.status
    except Exception as exc:
        return PreviewValidationResult(success=False, reason=f"PREVIEW_SERVER_ERROR: {exc}")
    browser = _browser_executable()
    if not browser:
        return PreviewValidationResult(success=False, httpStatus=status, reason="RUNTIME_VALIDATOR_ERROR: 未找到 Chrome/Edge")
    debug_port = _free_port(9300, 9399)
    runtime_errors: list[str] = []
    GENERATED_ROOT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".runtime-", dir=GENERATED_ROOT) as profile:
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        chrome = subprocess.Popen([browser, "--headless=new", "--no-sandbox", "--do-not-de-elevate", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--remote-allow-origins=*", "--remote-debugging-address=127.0.0.1", f"--remote-debugging-port={debug_port}", f"--user-data-dir={profile}", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", creationflags=flags)
        cdp: _CdpSocket | None = None
        try:
            version: dict[str, Any] | None = None
            for _ in range(40):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json/version", timeout=1) as response:
                        version = json.loads(response.read())
                    break
                except Exception:
                    time.sleep(0.15)
            if not version:
                details = ""
                if chrome.poll() is not None and chrome.stderr:
                    details = chrome.stderr.read()[-1200:]
                return PreviewValidationResult(success=False, httpStatus=status, reason=f"RUNTIME_VALIDATOR_ERROR: Chrome DevTools unavailable exit={chrome.poll()} {details}")
            request = urllib.request.Request(f"http://127.0.0.1:{debug_port}/json/new?{urllib.parse.quote(url, safe=':/')}", method="PUT")
            with urllib.request.urlopen(request, timeout=3) as response:
                target = json.loads(response.read())
            cdp = _CdpSocket(target["webSocketDebuggerUrl"])
            cdp.send({"id": 1, "method": "Runtime.enable"}); cdp.send({"id": 2, "method": "Page.enable"})
            expression = """(()=>{const r=document.getElementById('root');const s=r?getComputedStyle(r):null;const t=(r?.innerText||'').trim();return {rootMounted:!!r&&r.children.length>0,visibleTextLength:t.length,hasVisibleContent:t.length>=8&&s?.display!=='none'&&s?.visibility!=='hidden'}})()"""
            deadline = time.monotonic() + 12
            evaluation: dict[str, Any] = {}
            command_id = 10
            while time.monotonic() < deadline:
                cdp.send({"id": command_id, "method": "Runtime.evaluate", "params": {"expression": expression, "returnByValue": True}})
                wait_until = time.monotonic() + 1
                while time.monotonic() < wait_until:
                    message = cdp.receive(0.25)
                    if not message:
                        continue
                    if message.get("method") == "Runtime.exceptionThrown":
                        detail = message.get("params", {}).get("exceptionDetails", {})
                        runtime_errors.append(str(detail.get("text") or detail.get("exception", {}).get("description") or "Runtime exception"))
                    if message.get("method") == "Runtime.consoleAPICalled" and message.get("params", {}).get("type") == "error":
                        runtime_errors.append("console.error: " + " ".join(str(arg.get("value") or arg.get("description") or "") for arg in message["params"].get("args", [])))
                    if message.get("id") == command_id:
                        evaluation = message.get("result", {}).get("result", {}).get("value", {}) or {}
                        break
                if evaluation.get("rootMounted") and evaluation.get("hasVisibleContent"):
                    break
                command_id += 1; time.sleep(0.2)
            root_mounted = bool(evaluation.get("rootMounted"))
            has_visible = bool(evaluation.get("hasVisibleContent"))
            visible_length = int(evaluation.get("visibleTextLength") or 0)
            success = status == 200 and root_mounted and has_visible and not runtime_errors
            reason = None if success else ("RUNTIME_ERROR" if runtime_errors else "BLANK_PREVIEW")
            return PreviewValidationResult(success=success, httpStatus=status, rootMounted=root_mounted, hasVisibleContent=has_visible, visibleTextLength=visible_length, runtimeErrors=runtime_errors[:10], reason=reason)
        except Exception as exc:
            return PreviewValidationResult(success=False, httpStatus=status, runtimeErrors=runtime_errors[:10], reason=f"RUNTIME_VALIDATOR_ERROR: {exc}")
        finally:
            if cdp:
                cdp.close()
            _terminate_process_tree(chrome)
            if chrome.stderr:
                chrome.stderr.close()


def _items(brief: dict[str, Any], key: str) -> list[str]:
    return [str(item.get("text")) for item in brief.get(key) or [] if isinstance(item, dict) and item.get("text")]


def generate_build_spec(requirement_state: dict[str, Any]) -> BuildSpec:
    readiness = requirement_state.get("build_readiness") or {}
    if not readiness.get("ready"):
        raise ValueError("需求尚未通过 Build Readiness Gate")
    brief = requirement_state.get("product_brief") or {}
    name = str(requirement_state.get("product_name") or "Atoms Generated App")
    definitions = _items(brief, "productDefinition")
    users = [str(x) for x in requirement_state.get("target_users") or []]
    goals = []
    goal = str(requirement_state.get("business_goal") or "")
    if goal not in {"", "待确认", "尚未由用户明确表达"}:
        goals.append(goal)
    goals.extend(x.replace("核心价值：", "") for x in _items(brief, "targetUsersAndCoreProblem") if x.startswith("核心价值："))
    goals = list(dict.fromkeys(goals)) or ["完成 Prototype 的核心用户任务"]
    workflow = _items(brief, "coreUserFlow") or ["进入应用", "完成核心操作", "查看结果"]
    capabilities = _items(brief, "coreCapabilities")
    features = [
        BuildFeature(
            id=f"feature_{index:03d}", name=value,
            description=f"在 Prototype 中实现“{value}”并提供可见交互反馈。",
            priority="P0" if index <= 3 else "P1",
        )
        for index, value in enumerate(capabilities[:6], 1)
    ]
    if not features:
        features.append(BuildFeature(id="feature_001", name="核心任务", description="完成一次核心交互闭环。", priority="P0"))
    explicit_text = " ".join(str(x) for x in requirement_state.get("explicit_facts") or [])
    confirmed = (requirement_state.get("fact_extraction") or {}).get("validated_facts")
    if confirmed is not None:
        explicit_text = " ".join(str(x.get("value") or "") for x in confirmed
            if x.get("status") in {"explicit", "normalized_explicit"} and x.get("field") != "out_of_scope"
            and not re.search(r"不需要|不要|无需|不做|不包含|禁止", str(x.get("value") or "")))
    constraints = PrototypeConstraints(
        authentication=bool(re.search(r"登录|认证|账号", explicit_text)),
        database=bool(re.search(r"数据库|SQLite|持久化", explicit_text, re.IGNORECASE)),
        externalApi=bool(re.search(r"真实\s*API|外部接口|实时数据", explicit_text, re.IGNORECASE)),
        mockDataAllowed=not bool(re.search(r"必须使用真实数据|禁止.*mock", explicit_text, re.IGNORECASE)),
    )
    assumptions = [str(x) for x in requirement_state.get("assumptions") or []]
    defaults = ["使用 React + TypeScript + Vite", "Prototype 使用本地状态", "允许使用与场景一致的 Mock Data"]
    for default in defaults:
        if default not in assumptions:
            assumptions.append(default)
    return BuildSpec(
        project=BuildProject(name=name, description=definitions[0] if definitions else f"{name} 的可交互 V0.1 Prototype"),
        targetUsers=users,
        goals=goals,
        coreWorkflow=workflow,
        pages=[BuildPage(id="home", name="核心工作区", purpose="承载唯一的核心用户闭环")],
        features=features,
        nonGoals=_items(brief, "nonGoals")[:5],
        assumptions=assumptions,
        prototypeConstraints=constraints,
    )


def create_implementation_plan(spec: BuildSpec) -> ImplementationPlan:
    mode = _interaction_mode(spec)
    contracts = {
        "tasks": CoreInteractionContract(initialVisibleState="显示任务输入区和今日任务列表", primaryAction="添加一条任务", expectedStateChange="新任务立即出现并可标记完成"),
        "tracker": CoreInteractionContract(initialVisibleState="显示记录表单和历史记录", primaryAction="添加一条带时长的记录", expectedStateChange="新记录立即出现在本周记录中"),
        "registration": CoreInteractionContract(initialVisibleState="显示可报名条目和报名表单", primaryAction="填写姓名并报名", expectedStateChange="报名条目立即出现在已报名列表中"),
        "explore": CoreInteractionContract(initialVisibleState="显示关键词输入和信息结果", primaryAction="输入关键词筛选", expectedStateChange="结果列表随关键词变化并可打开详情"),
        "workspace": CoreInteractionContract(initialVisibleState="显示核心能力和可操作结果", primaryAction="筛选并打开一个结果", expectedStateChange="显示对应详情与反馈"),
    }
    feature_components = [
        PlanItem(name=f"Feature{index}Panel", responsibility=f"实现 {feature.name} 的交互与反馈")
        for index, feature in enumerate(spec.features, 1)
    ]
    return ImplementationPlan(
        appSummary=f"使用 React、TypeScript 和 Vite 实现 {spec.project.name} 的单页交互原型。",
        pages=[PlanItem(name=page.name, responsibility=page.purpose) for page in spec.pages],
        components=[
            PlanItem(name="AppHeader", responsibility="展示产品身份和 Prototype 状态"),
            PlanItem(name="WorkflowPanel", responsibility="呈现并驱动核心流程"),
            PlanItem(name="ResultWorkspace", responsibility="展示筛选、任务或操作结果"),
        ] + feature_components[:3],
        states=[
            PlanItem(name="query", responsibility="保存用户输入或筛选条件"),
            PlanItem(name="items", responsibility="保存可交互的 Prototype 数据"),
            PlanItem(name="selectedItem", responsibility="保存当前查看的结果"),
        ],
        mockData=[PlanItem(name="initialItems", responsibility="提供与 BuildSpec 能力对应的演示数据")],
        files=[
            PlanFile(path="package.json", purpose="定义 React/Vite 工程和真实 build 命令"),
            PlanFile(path="index.html", purpose="Vite HTML 入口"),
            PlanFile(path="tsconfig.json", purpose="TypeScript 配置"),
            PlanFile(path="vite.config.ts", purpose="Vite 构建配置"),
            PlanFile(path="src/main.tsx", purpose="React 挂载入口"),
            PlanFile(path="src/vite-env.d.ts", purpose="Vite 与 CSS 模块类型声明"),
            PlanFile(path="src/base.css", purpose="固定 Runtime reset 与可见性基础样式"),
            PlanFile(path="src/App.tsx", purpose="核心交互工作区"),
            PlanFile(path="src/App.css", purpose="生成应用视觉与响应式样式"),
            PlanFile(path="src/generatedConfig.ts", purpose="BuildSpec 驱动的产品配置和 Mock Data"),
        ],
        buildSteps=["创建独立 Workspace", "通过文件工具写入工程文件", "npm install", "npm run build", "启动 Vite Preview"],
        coreInteractionContract=contracts[mode],
    )


class WorkspaceTools:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.operations: list[dict[str, str]] = []

    def _safe(self, relative: str) -> Path:
        normalized = relative.replace("\\", "/").lstrip("/")
        path = (self.root / normalized).resolve()
        if path != self.root and self.root not in path.parents:
            raise ValueError("Workspace 路径越界")
        return path

    def list_files(self) -> list[str]:
        return sorted(str(path.relative_to(self.root)).replace("\\", "/") for path in self.root.rglob("*") if path.is_file() and "node_modules" not in path.parts and "dist" not in path.parts)

    def read_file(self, path: str) -> str:
        target = self._safe(path)
        self.operations.append({"tool": "read_file", "path": path})
        return target.read_text(encoding="utf-8")

    def write_file(self, path: str, content: str) -> None:
        target = self._safe(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
        self.operations.append({"tool": "write_file", "path": path})

    def edit_file(self, path: str, old: str, new: str) -> None:
        content = self.read_file(path)
        if old not in content:
            raise ValueError(f"edit_file 未找到目标文本：{path}")
        self.write_file(path, content.replace(old, new, 1))
        self.operations.append({"tool": "edit_file", "path": path})

    def create_directory(self, path: str) -> None:
        self._safe(path).mkdir(parents=True, exist_ok=True)
        self.operations.append({"tool": "create_directory", "path": path})

    def delete_file(self, path: str) -> None:
        target = self._safe(path)
        if target.is_file():
            target.unlink()
        self.operations.append({"tool": "delete_file", "path": path})


def _json_for_ts(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2)


def _interaction_mode(spec: BuildSpec) -> str:
    text = " ".join(feature.name for feature in spec.features)
    if re.search(r"报名|填写姓名|已报名", text):
        return "registration"
    if re.search(r"训练|时长|本周.*记录|记录今天", text):
        return "tracker"
    if re.search(r"创建|任务|作业|完成|待办", text):
        return "tasks"
    if re.search(r"筛选|搜索|摘要|解读|信息|市场|建议", text):
        return "explore"
    return "workspace"


class CodingAgent:
    def __init__(self, tools: WorkspaceTools):
        self.tools = tools

    def generate(self, spec: BuildSpec, plan: ImplementationPlan) -> None:
        mode = _interaction_mode(spec)
        hue = sum(ord(char) for char in spec.project.name) % 280 + 20
        features = [feature.model_dump() for feature in spec.features]
        workflow = spec.coreWorkflow
        mock_items = [
            {
                "id": index,
                "title": feature.name,
                "summary": feature.description,
                "detail": f"围绕“{feature.name}”生成的场景化 Mock 内容，可通过交互查看和更新。",
                "done": index % 3 == 0,
                "tag": feature.priority,
            }
            for index, feature in enumerate(spec.features, 1)
        ]
        package = {
            "name": re.sub(r"[^a-z0-9-]+", "-", spec.project.name.lower()).strip("-") or "atoms-generated-app",
            "private": True,
            "version": "0.1.0",
            "type": "module",
            "scripts": {"dev": "vite", "build": "tsc && vite build", "preview": "vite preview"},
            "dependencies": {"@vitejs/plugin-react": "latest", "vite": "latest", "typescript": "latest", "react": "latest", "react-dom": "latest", "@types/react": "latest", "@types/react-dom": "latest"},
            "devDependencies": {},
        }
        config = {
            "productName": spec.project.name,
            "description": spec.project.description,
            "targetUsers": spec.targetUsers,
            "goals": spec.goals,
            "workflow": workflow,
            "features": features,
            "items": mock_items,
            "mode": mode,
            "accentHue": hue,
            "modificationNotes": [],
        }
        files = {
            "package.json": json.dumps(package, ensure_ascii=False, indent=2),
            "index.html": '<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"/><meta name="viewport" content="width=device-width,initial-scale=1.0"/><title>Atoms Generated App</title></head><body><div id="root"></div><script type="module" src="/src/main.tsx"></script></body></html>',
            "tsconfig.json": json.dumps({"compilerOptions": {"target": "ES2020", "useDefineForClassFields": True, "lib": ["ES2020", "DOM", "DOM.Iterable"], "allowJs": False, "skipLibCheck": True, "esModuleInterop": True, "allowSyntheticDefaultImports": True, "strict": True, "forceConsistentCasingInFileNames": True, "module": "ESNext", "moduleResolution": "Bundler", "resolveJsonModule": True, "isolatedModules": True, "noEmit": True, "jsx": "react-jsx"}, "include": ["src"], "references": []}, indent=2),
            "vite.config.ts": "import { defineConfig } from 'vite'\nimport react from '@vitejs/plugin-react'\nexport default defineConfig({ base: './', plugins: [react()] })\n",
            "src/main.tsx": "import React from 'react'\nimport ReactDOM from 'react-dom/client'\nimport App from './App'\nimport './base.css'\nimport './App.css'\nconst root=document.getElementById('root')\nif(!root) throw new Error('Runtime scaffold: #root not found')\nReactDOM.createRoot(root).render(<React.StrictMode><App /></React.StrictMode>)\n",
            "src/vite-env.d.ts": "/// <reference types=\"vite/client\" />\n",
            "src/base.css": ":root{font-family:Inter,system-ui,sans-serif;color-scheme:dark}*{box-sizing:border-box}html,body,#root{margin:0;min-width:320px;min-height:100%}body{min-height:100vh}button,input{font:inherit}\n",
            "src/generatedConfig.ts": "export const generatedConfig = " + _json_for_ts(config) + " as const\n",
            "src/App.tsx": self._app_tsx(),
            "src/App.css": self._app_css(hue),
        }
        self.tools.create_directory("src")
        for planned in plan.files:
            if planned.path in files:
                self.tools.write_file(planned.path, files[planned.path])

    def _app_tsx(self) -> str:
        return r'''import { FormEvent, useMemo, useState } from 'react'
import { generatedConfig as config } from './generatedConfig'

type Item = { id:number; title:string; summary:string; detail:string; done:boolean; tag:string }
export default function App(){
  const mode:string=config.mode
  const [items,setItems]=useState<Item[]>(()=>config.items.map(item=>({...item})))
  const [query,setQuery]=useState('')
  const [secondaryInput,setSecondaryInput]=useState('')
  const [selected,setSelected]=useState<Item|null>(null)
  const [todayOnly,setTodayOnly]=useState(false)
  const visible=useMemo(()=>items.filter((item,index)=>{
    const matches=(item.title+' '+item.summary).toLowerCase().includes(query.toLowerCase())
    return matches&&(!todayOnly||index<3)
  }),[items,query,todayOnly])
  function submit(event:FormEvent){event.preventDefault();const value=query.trim();if(!value)return
    if(mode==='tasks'){setItems(current=>[{id:Date.now(),title:value,summary:'刚刚创建的任务',detail:'通过 Prototype 本地状态创建。',done:false,tag:'P0'},...current]);setQuery('')}
    if(mode==='tracker'){setItems(current=>[{id:Date.now(),title:value,summary:`本次记录时长：${secondaryInput||'30'} 分钟`,detail:'已加入本周记录，可继续添加新的记录。',done:true,tag:'TODAY'},...current]);setQuery('');setSecondaryInput('')}
    if(mode==='registration'){setItems(current=>current.map((item,index)=>index===0?{...item,summary:`${value} 已报名 · ${item.summary}`,done:true}:item));setQuery('')}
  }
  function toggle(id:number){setItems(current=>current.map(item=>item.id===id?{...item,done:!item.done}:item))}
  return <main className="app-shell">
    <header><div><span className="brand-dot">A</span><strong>{config.productName}</strong></div><span className="prototype">Interactive V0.1</span></header>
    <section className="hero"><div><p className="eyebrow">FOR {config.targetUsers.join(' · ')||'EARLY USERS'}</p><h1>{config.productName}</h1><p>{config.description}</p></div><div className="goal"><small>核心目标</small><strong>{config.goals[0]}</strong></div></section>
    <section className="workflow">{config.workflow.map((step,index)=><div key={step}><b>{index+1}</b><span>{step}</span></div>)}</section>
    <section className="workspace">
      <aside><h2>{mode==='tasks'?'创建与筛选任务':mode==='tracker'?'记录今日训练':mode==='registration'?'填写报名信息':'信息筛选'}</h2><form onSubmit={submit}><label>{mode==='registration'?'报名姓名':mode==='tracker'?'训练项目':mode==='tasks'?'任务名称':'关键词'}<input value={query} onChange={e=>setQuery(e.target.value)} placeholder={mode==='registration'?'输入姓名':mode==='tracker'?'例如：跑步':mode==='tasks'?'输入新任务后回车':'输入关键词筛选结果'}/></label>{mode==='tracker'&&<label>训练时长（分钟）<input value={secondaryInput} onChange={e=>setSecondaryInput(e.target.value)} inputMode="numeric" placeholder="30"/></label>}{['tasks','tracker','registration'].includes(mode)&&<button className="primary">{mode==='tasks'?'创建任务':mode==='tracker'?'添加训练记录':'报名第一个活动'}</button>}</form><button className={'filter '+(todayOnly?'active':'')} onClick={()=>setTodayOnly(v=>!v)}>{mode==='registration'?'只看已报名':mode==='tracker'?'本周记录':'今天需要处理'}</button><h3>V0.1 能力</h3>{config.features.map(feature=><div className="feature" key={feature.id}><span>{feature.priority}</span>{feature.name}</div>)}</aside>
      <section className="results"><div className="result-head"><div><small>RESULTS</small><h2>{visible.length} 条可交互结果</h2></div><button onClick={()=>setQuery('')}>清除筛选</button></div><div className="cards">{visible.map(item=><article className={item.done?'done':''} key={item.id} onClick={()=>setSelected(item)}><div><span className="tag">{item.tag}</span>{mode==='tasks'&&<button onClick={e=>{e.stopPropagation();toggle(item.id)}}>{item.done?'已完成':'标记完成'}</button>}</div><h3>{item.title}</h3><p>{item.summary}</p><small>点击查看详情 →</small></article>)}</div>{!visible.length&&<div className="empty">没有匹配结果，请调整关键词。</div>}</section>
    </section>
    {selected&&<div className="modal" onClick={()=>setSelected(null)}><article onClick={e=>e.stopPropagation()}><button className="close" onClick={()=>setSelected(null)}>×</button><span className="tag">{selected.tag}</span><h2>{selected.title}</h2><p>{selected.summary}</p><div className="plain"><strong>白话解读 / 结果说明</strong><p>{selected.detail}</p></div><div className="perspective"><strong>下一步视角</strong><p>结合当前筛选条件和核心目标，建议先验证这一结果是否帮助用户完成主任务。</p></div></article></div>}
  </main>
}'''

    def _app_css(self, hue: int) -> str:
        return f''':root{{--accent:hsl({hue} 72% 55%);font-family:Inter,system-ui,sans-serif;color:#e8ebf2;background:#090b10}}*{{box-sizing:border-box}}body{{margin:0;background:radial-gradient(circle at 70% -10%,hsl({hue} 60% 18%),transparent 38%),#090b10}}button,input{{font:inherit}}button{{cursor:pointer}}.app-shell{{min-height:100vh;padding:0 5% 50px}}header{{height:68px;display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid #ffffff14}}header>div{{display:flex;align-items:center;gap:10px}}.brand-dot{{display:grid;width:30px;height:30px;place-items:center;border-radius:9px;background:var(--accent);font-weight:800}}.prototype,.tag{{padding:5px 9px;border:1px solid #ffffff18;border-radius:15px;color:#aeb5c3;font-size:11px}}.hero{{display:grid;grid-template-columns:1fr 300px;gap:30px;align-items:end;padding:55px 0 32px}}.eyebrow,.result-head small{{color:var(--accent);font-size:11px;letter-spacing:.15em}}h1{{max-width:750px;margin:8px 0;font-size:clamp(38px,6vw,72px);line-height:1;letter-spacing:-.055em}}.hero p{{max-width:700px;color:#9299a8;line-height:1.7}}.goal{{padding:18px;border:1px solid #ffffff18;border-radius:14px;background:#ffffff08}}.goal small,.goal strong{{display:block}}.goal small{{color:#858c99;margin-bottom:8px}}.workflow{{display:flex;gap:6px;overflow:auto;padding-bottom:22px}}.workflow div{{display:flex;align-items:center;gap:8px;min-width:150px;padding:10px;border:1px solid #ffffff12;border-radius:10px;background:#11141b;color:#aeb5c2;font-size:12px}}.workflow b{{display:grid;width:21px;height:21px;place-items:center;border-radius:6px;background:#ffffff10;color:var(--accent)}}.workspace{{display:grid;grid-template-columns:290px 1fr;gap:14px}}aside,.results{{border:1px solid #ffffff13;border-radius:16px;background:#0f1218}}aside{{padding:18px}}h2{{margin:0 0 16px}}label{{display:grid;gap:7px;color:#8f96a3;font-size:12px}}input{{width:100%;border:1px solid #ffffff1c;border-radius:9px;background:#090b10;color:white;padding:11px}}.primary,.filter{{width:100%;margin-top:8px;border:0;border-radius:9px;padding:10px}}.primary{{background:var(--accent);color:white;font-weight:700}}.filter{{background:#1a1e27;color:#a9b0bd}}.filter.active{{outline:1px solid var(--accent);color:white}}aside h3{{margin-top:24px;color:#7d8491;font-size:11px;text-transform:uppercase}}.feature{{display:flex;gap:8px;padding:9px 0;border-bottom:1px solid #ffffff0d;color:#bbc1cc;font-size:12px}}.feature span{{color:var(--accent)}}.results{{padding:18px}}.result-head{{display:flex;align-items:center;justify-content:space-between}}.result-head h2{{margin:4px 0}}.result-head button,.cards article button{{border:1px solid #ffffff16;background:#181c24;color:#aab1bd;border-radius:8px;padding:7px 9px}}.cards{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:15px}}.cards article{{padding:16px;border:1px solid #ffffff13;border-radius:12px;background:#151820;transition:.18s}}.cards article:hover{{border-color:var(--accent);transform:translateY(-2px)}}.cards article>div{{display:flex;justify-content:space-between}}.cards h3{{margin:14px 0 7px}}.cards p{{color:#8e96a5;font-size:13px;line-height:1.55}}.cards small{{color:var(--accent)}}.cards article.done{{opacity:.56}}.empty{{padding:60px;text-align:center;color:#747b88}}.modal{{position:fixed;inset:0;display:grid;place-items:center;padding:20px;background:#000a;backdrop-filter:blur(8px)}}.modal>article{{position:relative;width:min(620px,100%);padding:28px;border:1px solid #ffffff20;border-radius:18px;background:#121620;box-shadow:0 30px 80px #0008}}.close{{position:absolute;right:15px;top:15px;border:0;background:transparent;color:#aeb5c0;font-size:24px}}.modal>article>p{{color:#9ca4b2;line-height:1.7}}.plain,.perspective{{margin-top:12px;padding:14px;border-radius:11px;background:#ffffff08}}.plain p,.perspective p{{margin:6px 0 0;color:#9da5b3;line-height:1.6}}@media(max-width:800px){{.hero,.workspace{{grid-template-columns:1fr}}.goal{{display:none}}.cards{{grid-template-columns:1fr}}}}'''

    def modify(self, instruction: str) -> list[str]:
        changed: list[str] = []
        if re.search(r"导航栏|顶部|header", instruction, re.IGNORECASE) and re.search(r"黑|深色|dark", instruction, re.IGNORECASE):
            self.tools.edit_file("src/App.css", "header{height:68px", "header{background:#030406;margin:0 -5.5%;padding:0 5.5%;height:68px")
            changed.append("src/App.css")
        config_text = self.tools.read_file("src/generatedConfig.ts")
        match = re.search(r"export const generatedConfig = (.*) as const\s*$", config_text, re.S)
        if match:
            config = json.loads(match.group(1))
            if re.search(r"删除|移除", instruction):
                terms = [word for word in re.findall(r"[\u4e00-\u9fffA-Za-z0-9]+", instruction) if len(word) >= 2 and word not in {"删除", "移除", "模块", "功能"}]
                config["features"] = [feature for feature in config.get("features", []) if not any(term in feature.get("name", "") for term in terms)]
            elif re.search(r"增加|添加|新增", instruction):
                label = re.sub(r"^(请|帮我)?(?:在首页)?(?:增加|添加|新增)(一个)?", "", instruction).strip(" 。") or "新增能力"
                config.setdefault("features", []).append({"id": f"feature_{int(time.time())}", "name": label, "description": f"根据用户修改加入：{label}", "priority": "P1"})
                config.setdefault("items", []).append({"id": int(time.time()), "title": label, "summary": "根据自然语言修改新增的交互内容", "detail": instruction, "done": False, "tag": "P1"})
            config.setdefault("modificationNotes", []).append(instruction)
            self.tools.write_file("src/generatedConfig.ts", "export const generatedConfig = " + _json_for_ts(config) + " as const\n")
            changed.append("src/generatedConfig.ts")
        return list(dict.fromkeys(changed))

    def repair(self, stderr: str, spec: BuildSpec, plan: ImplementationPlan, stdout: str = "") -> list[str]:
        # Diagnose from real compiler output and edit only implicated files.
        context = (stdout[-1500:] + "\n" + stderr[-3000:]).strip()
        self.tools.operations.append({"tool": "repair_context", "path": context[-4000:]})
        self.tools.operations.append({"tool": "list_files", "path": ",".join(self.tools.list_files())})
        changed: list[str] = []
        if "generatedConfig" in stderr or not (self.tools.root / "src/generatedConfig.ts").exists():
            mode = _interaction_mode(spec)
            config = {
                "productName": spec.project.name,
                "description": spec.project.description,
                "targetUsers": spec.targetUsers,
                "goals": spec.goals,
                "workflow": spec.coreWorkflow,
                "features": [feature.model_dump() for feature in spec.features],
                "items": [{"id": index, "title": feature.name, "summary": feature.description, "detail": f"围绕“{feature.name}”生成的场景化 Mock 内容，可通过交互查看和更新。", "done": index % 3 == 0, "tag": feature.priority} for index, feature in enumerate(spec.features, 1)],
                "mode": mode,
                "accentHue": sum(ord(char) for char in spec.project.name) % 280 + 20,
                "modificationNotes": [],
            }
            self.tools.write_file("src/generatedConfig.ts", "export const generatedConfig = " + _json_for_ts(config) + " as const\n")
            changed.append("src/generatedConfig.ts")
        return changed

    def repair_runtime(self, validation: PreviewValidationResult) -> list[str]:
        self.tools.operations.append({"tool": "runtime_repair_context", "path": validation.model_dump_json()})
        app = self.tools.read_file("src/App.tsx")
        changed: list[str] = []
        if "config.goals[0]" in app:
            self.tools.edit_file("src/App.tsx", "config.goals[0]", "config.goals[0] || '完成核心用户任务'")
            changed.append("src/App.tsx")
        return changed


def run_build(workspace: Path, install: bool = True) -> BuildResult:
    started = time.monotonic()
    def result(success: bool, code: int, stdout: str, stderr: str) -> BuildResult:
        return BuildResult(success=success, exitCode=code, stdout=stdout[-12000:], stderr=stderr[-12000:], durationMs=round((time.monotonic() - started) * 1000))
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not npm:
        return result(False, 127, "", "未找到 npm")
    outputs: list[str] = []
    try:
        if install:
            installed = subprocess.run([npm, "install", "--no-audit", "--no-fund"], cwd=workspace, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
            outputs.append(installed.stdout)
            if installed.returncode != 0:
                return result(False, installed.returncode, "\n".join(outputs), installed.stderr)
        built = subprocess.run([npm, "run", "build"], cwd=workspace, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        outputs.append(built.stdout)
        return result(built.returncode == 0, built.returncode, "\n".join(outputs), built.stderr)
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout if isinstance(exc.stdout, str) else ""
        stderr = exc.stderr if isinstance(exc.stderr, str) else ""
        return result(False, 124, "\n".join(outputs + [stdout]), stderr + "\n构建命令执行超时")


def _free_port(start: int = 9100, end: int = 9199) -> int:
    for port in range(start, end + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise RuntimeError("没有可用 Preview 端口")


def _terminate_process_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, timeout=10)
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
        return
    process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()


class AgenticBuildManager:
    def __init__(self):
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="atoms-build")
        self.preview_processes: dict[int, subprocess.Popen] = {}
        self.lock = threading.RLock()

    def workspace_for(self, user_id: int, project_id: int) -> Path:
        return GENERATED_ROOT / f"user-{user_id}" / f"project-{project_id}"

    def _event(self, project_id: int, state: ProjectBuildState, message: str, **extra: Any) -> None:
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        with database() as connection:
            row = connection.execute("SELECT build_events FROM projects WHERE id = ?", (project_id,)).fetchone()
            events = json.loads(row["build_events"] or "[]") if row else []
            events.append({"state": state, "message": message, "at": now, **extra})
            connection.execute("UPDATE projects SET build_state = ?, build_events = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (state, json.dumps(events[-80:], ensure_ascii=False), project_id))

    def start(self, user_id: int, project_id: int, requirement_state: dict[str, Any]) -> None:
        self._event(project_id, "BUILD_SPEC_GENERATING", "正在把已确认需求转换为 BuildSpec")
        self.executor.submit(self._build_job, user_id, project_id, requirement_state)

    def _build_job(self, user_id: int, project_id: int, requirement_state: dict[str, Any]) -> None:
        workspace = self.workspace_for(user_id, project_id)
        try:
            spec = generate_build_spec(requirement_state)
            with database() as connection:
                connection.execute("UPDATE projects SET build_spec = ?, workspace_path = ? WHERE id = ? AND user_id = ?", (spec.model_dump_json(), str(workspace), project_id, user_id))
            self._event(project_id, "PLANNING", "Planner Agent 正在生成文件级实施计划")
            plan = create_implementation_plan(spec)
            with database() as connection:
                connection.execute("UPDATE projects SET implementation_plan = ? WHERE id = ? AND user_id = ?", (plan.model_dump_json(), project_id, user_id))
            self._event(project_id, "GENERATING", "Coding Agent 正在通过文件工具写入 Workspace")
            tools = WorkspaceTools(workspace)
            CodingAgent(tools).generate(spec, plan)
            self._event(project_id, "BUILDING", "正在真实执行 npm install 与 npm run build", files=tools.list_files())
            result = run_build(workspace, install=True)
            attempts = 0
            while not result.success and attempts < MAX_REPAIR_ATTEMPTS:
                attempts += 1
                self._event(project_id, "REPAIRING", f"Build 失败，执行第 {attempts} 次自动修复", stderr=result.stderr[-2000:], stdout=result.stdout[-2000:], durationMs=result.durationMs)
                CodingAgent(tools).repair(result.stderr, spec, plan, result.stdout)
                self._event(project_id, "BUILDING", f"修复后第 {attempts} 次重新构建")
                result = run_build(workspace, install=False)
            if not result.success:
                with database() as connection:
                    connection.execute("UPDATE projects SET build_error = ? WHERE id = ?", ((result.stderr or result.stdout)[-12000:], project_id))
                self._event(project_id, "FAILED", "Automatic repair failed after 3 attempts", exitCode=result.exitCode, durationMs=result.durationMs)
                return
            self._event(project_id, "PREVIEW_STARTING", "Build 成功，正在启动真实 Vite Preview", stdout=result.stdout[-2000:], exitCode=result.exitCode, durationMs=result.durationMs)
            preview = self.start_preview(project_id, workspace)
            validation = validate_preview_runtime(preview.url)
            runtime_attempts = 0
            while not validation.success and runtime_attempts < MAX_REPAIR_ATTEMPTS:
                runtime_attempts += 1
                self._event(project_id, "REPAIRING", f"Runtime validation 失败，执行第 {runtime_attempts} 次自动修复", validation=validation.model_dump())
                changed = CodingAgent(tools).repair_runtime(validation)
                self.stop_preview(project_id)
                if not changed:
                    break
                result = run_build(workspace, install=False)
                if not result.success:
                    CodingAgent(tools).repair(result.stderr, spec, plan, result.stdout)
                    result = run_build(workspace, install=False)
                if not result.success:
                    break
                preview = self.start_preview(project_id, workspace)
                validation = validate_preview_runtime(preview.url)
            if not validation.success:
                self.stop_preview(project_id)
                with database() as connection:
                    connection.execute("UPDATE projects SET build_error = ? WHERE id = ?", (validation.model_dump_json(), project_id))
                self._event(project_id, "FAILED", "Generated Application Blank Preview", validation=validation.model_dump())
                return
            self.stop_preview(project_id)
            public_preview_url = f"/generated-preview/{project_id}/"
            with database() as connection:
                connection.execute("UPDATE projects SET preview_url = ?, build_error = '', requirement_status = 'preview_ready' WHERE id = ?", (public_preview_url, project_id))
            self._event(project_id, "PREVIEW_READY", "Generated Application 已通过 Browser Runtime Validation", previewUrl=public_preview_url, validation=validation.model_dump())
        except Exception as exc:
            with database() as connection:
                connection.execute("UPDATE projects SET build_error = ? WHERE id = ?", (str(exc), project_id))
            self._event(project_id, "FAILED", f"Agentic Build 失败：{exc}")

    def start_preview(self, project_id: int, workspace: Path) -> PreviewInstance:
        with self.lock:
            previous = self.preview_processes.pop(project_id, None)
            if previous:
                _terminate_process_tree(previous)
            port = _free_port()
            npm = shutil.which("npm") or shutil.which("npm.cmd")
            if not npm:
                raise RuntimeError("未找到 npm，无法启动 Preview")
            flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
            process = subprocess.Popen([npm, "run", "preview", "--", "--host", "127.0.0.1", "--port", str(port)], cwd=workspace, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
            self.preview_processes[project_id] = process
            url = f"http://127.0.0.1:{port}"
            for _ in range(40):
                if process.poll() is not None:
                    raise RuntimeError("Vite Preview 启动失败")
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                    if sock.connect_ex(("127.0.0.1", port)) == 0:
                        return PreviewInstance(projectId=project_id, port=port, url=url, processId=process.pid)
                time.sleep(0.15)
            raise RuntimeError("Vite Preview 启动超时")

    def stop_preview(self, project_id: int) -> None:
        with self.lock:
            process = self.preview_processes.pop(project_id, None)
            if process:
                _terminate_process_tree(process)

    def shutdown(self) -> None:
        for project_id in list(self.preview_processes):
            self.stop_preview(project_id)
        self.executor.shutdown(wait=False, cancel_futures=True)

    def modify(self, user_id: int, project_id: int, instruction: str) -> None:
        self._event(project_id, "MODIFYING", f"Modification Planner：{instruction}")
        self.executor.submit(self._modify_job, user_id, project_id, instruction)

    def _modify_job(self, user_id: int, project_id: int, instruction: str) -> None:
        workspace = self.workspace_for(user_id, project_id)
        try:
            with database() as connection:
                row = connection.execute("SELECT build_spec, implementation_plan FROM projects WHERE id = ? AND user_id = ?", (project_id, user_id)).fetchone()
            if not row or not row["build_spec"]:
                raise ValueError("项目尚未生成 Workspace")
            spec = BuildSpec.model_validate_json(row["build_spec"])
            plan = ImplementationPlan.model_validate_json(row["implementation_plan"])
            tools = WorkspaceTools(workspace)
            changed = CodingAgent(tools).modify(instruction)
            self._event(project_id, "BUILDING", "局部修改完成，正在重新执行 npm run build", files=changed)
            result = run_build(workspace, install=False)
            attempts = 0
            while not result.success and attempts < MAX_REPAIR_ATTEMPTS:
                attempts += 1
                self._event(project_id, "REPAIRING", f"修改后 Build 失败，第 {attempts} 次修复", stderr=result.stderr[-2000:], stdout=result.stdout[-2000:], durationMs=result.durationMs)
                CodingAgent(tools).repair(result.stderr, spec, plan, result.stdout)
                result = run_build(workspace, install=False)
            if not result.success:
                raise RuntimeError(result.stderr[-4000:])
            self._event(project_id, "PREVIEW_STARTING", "修改已通过真实 Build，正在刷新 Preview")
            preview = self.start_preview(project_id, workspace)
            validation = validate_preview_runtime(preview.url)
            if not validation.success:
                changed.extend(CodingAgent(tools).repair_runtime(validation))
                self.stop_preview(project_id)
                if changed:
                    result = run_build(workspace, install=False)
                    if result.success:
                        preview = self.start_preview(project_id, workspace)
                        validation = validate_preview_runtime(preview.url)
            if not validation.success:
                self.stop_preview(project_id)
                raise RuntimeError(validation.model_dump_json())
            self.stop_preview(project_id)
            public_preview_url = f"/generated-preview/{project_id}/"
            with database() as connection:
                connection.execute("UPDATE projects SET preview_url = ?, build_error = '' WHERE id = ?", (public_preview_url, project_id))
            self._event(project_id, "PREVIEW_READY", "局部修改已应用并通过 Runtime Validation", previewUrl=public_preview_url, files=changed, validation=validation.model_dump())
        except Exception as exc:
            with database() as connection:
                connection.execute("UPDATE projects SET build_error = ? WHERE id = ?", (str(exc), project_id))
            self._event(project_id, "FAILED", f"修改失败：{exc}")


build_manager = AgenticBuildManager()
