# Atoms Demo v1.0

> 一个可本地运行的 AI App Builder Demo：用自然语言描述需求，观察 Agent 的规划与生成过程，并立即预览、编辑和运行生成的 Web 应用。

Atoms Demo 复现了现代 AI coding / app builder 产品的核心体验。它不是静态设计稿：输入、生成流程、代码编辑、响应式预览、重新生成与本地持久化等主要交互均可实际使用。

## v1.0 概览

- **自然语言生成**：输入应用需求，或直接选择内置示例 Prompt。
- **Agent 工作流**：动态展示需求分析、视觉系统构建和应用代码生成步骤。
- **可运行代码**：生成完整的单文件 HTML，包含 CSS 与 JavaScript。
- **实时应用预览**：生成结果在隔离的 `iframe` 中运行，不影响工作台本身。
- **Code / Preview 切换**：查看和编辑生成的完整源码，一键应用到预览。
- **多设备预览**：快速切换桌面、平板与手机宽度。
- **再次生成**：基于最近一次需求重新执行生成流程。
- **本地持久化**：自动保存最近的 Prompt 和代码，刷新页面后仍可继续编辑。
- **项目工作区体验**：包含最近项目、使用量、分享、部署提示和新建应用入口。
- **响应式界面**：工作台在桌面和较窄屏幕上均可使用。
- **账户与持久化**：邮箱验证码统一登录/注册；新邮箱验证后自动注册，JWT 会话及 SQLite 项目存储均在服务端完成。

## 快速开始

### 环境要求

- Python 3.10 或更高版本
- Windows PowerShell、macOS Terminal 或常见 Linux Shell

### 1. 创建虚拟环境

Windows PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

macOS / Linux：

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 2. 安装依赖

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 3. 启动应用

在项目根目录运行：

```bash
python -m uvicorn backend.app.main:app --reload
```

打开以下地址：

- Atoms 工作台：<http://127.0.0.1:8000>
- API 文档：<http://127.0.0.1:8000/docs>
- 健康检查：<http://127.0.0.1:8000/health>

Atoms Demo 的前端生成体验不需要 AI API Key，注册本地账户后即可使用。

## 使用指南

### 从 Prompt 生成应用

1. 在左侧选择一个最近项目，或点击“新建应用”。
2. 在对话框中描述想创建的应用，也可以点击示例 Prompt。
3. 按 `Enter` 发送；使用 `Shift + Enter` 换行。
4. Agent 会展示三个生成步骤，完成后在右侧自动渲染应用。

可以尝试：

```text
设计一个 SaaS 数据分析仪表盘，包含收入、用户趋势和转化漏斗
```

```text
创建一个极简风格的任务管理看板，包含待办、进行中、已完成三列
```

```text
制作一个精品咖啡品牌落地页，包含产品、故事和订阅区域
```

### 编辑生成的应用

1. 点击右侧顶部的 **Code**。
2. 直接修改 HTML、CSS 或 JavaScript。
3. 点击“应用并刷新预览”。
4. 工作台会自动切回 **Preview** 并运行最新代码。

### 调整预览

- 使用工具栏上的设备按钮切换桌面、平板和手机宽度。
- 点击刷新按钮重新加载当前代码。
- 点击外部打开按钮，在独立窗口运行生成结果。
- 点击底部“重新生成”，再次执行最近的 Prompt。

## 内置生成类型

v1.0 使用本地规则驱动生成器，不依赖远程大模型。生成器会识别需求中的关键词，并构建对应的完整应用：

| 类型 | 典型关键词 | 生成内容 |
| --- | --- | --- |
| 数据仪表盘 | 数据、SaaS、分析、收入 | 指标卡片、收入图表、动态记录 |
| 任务看板 | 任务、看板、Todo | 待办、进行中、已完成三列视图 |
| 品牌落地页 | 品牌、咖啡、落地页 | 品牌导航、Hero、文案与 CTA |
| 旅行落地页 | 旅行、目的地 | 目的地主题视觉、探索入口与精选内容 |

没有匹配到特定关键词时，默认生成数据仪表盘。

## 技术架构

```text
浏览器
├── Atoms 工作台
│   ├── 项目与模板区
│   ├── Agent 对话与生成状态
│   ├── 本地规则生成器
│   ├── 源码编辑器
│   └── iframe 隔离预览
│
└── FastAPI 服务
    ├── GET  /              工作台页面
    ├── GET  /assets/*      前端静态资源
    ├── GET  /health        服务状态
    └── POST /travel/plan   兼容的旅行规划 API
```

前端采用原生 HTML、CSS 和 JavaScript，无 Node.js 构建步骤。FastAPI 同时提供静态页面和原有 API 服务。

## 项目结构

```text
atoms-demo/
├── frontend/
│   ├── index.html                # 工作台页面结构
│   ├── styles.css                # 产品界面与响应式样式
│   └── app.js                    # Agent 流程、生成器、编辑与预览逻辑
├── backend/
│   └── app/
│       ├── agents/
│       │   └── travel_agent.py   # 兼容的旅行规划 Agent
│       ├── config/
│       │   └── settings.py       # DeepSeek 配置
│       └── main.py               # FastAPI 入口与静态资源托管
├── .env.example
├── requirements.txt
└── README.md
```

## 数据与安全

- 邮箱验证码使用安全随机数生成，仅保存带服务端密钥的摘要，10 分钟过期且一次性使用。
- 同一邮箱 60 秒内只能发送一次，15 分钟最多请求 5 次；单个验证码最多尝试 5 次。
- JWT 存放在 `HttpOnly`、`SameSite=Strict` Cookie 中，页面脚本无法读取令牌。
- 用户、生成代码和 Prompt 持久保存在本地 SQLite 数据库中，并按用户隔离。

### 配置验证码邮件

在 `.env` 中填写 `SMTP_HOST`、`SMTP_PORT`、`SMTP_USERNAME`、`SMTP_PASSWORD`、`SMTP_FROM` 和 `SMTP_USE_SSL`。未配置 SMTP 时自动使用本地开发模式，验证码会显示在登录卡片中；配置后验证码只发送到用户邮箱。
- 生成结果运行在带有 sandbox 限制的 `iframe` 中。
- Demo 不包含用户账户、云端数据库或正式部署流程。
- 不要在生成的 HTML 中写入密码、API Key 或其他敏感信息。

## 可选：TravelAgent API

仓库保留了原有旅行规划接口。只有使用该接口时才需要 DeepSeek API Key；Atoms 工作台本身不需要。

复制环境变量示例：

```powershell
Copy-Item .env.example .env
```

在 `.env` 中设置：

```dotenv
DEEPSEEK_API_KEY=your_deepseek_api_key_here
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-v4-flash
```

请求示例：

```bash
curl -X POST http://127.0.0.1:8000/travel/plan \
  -H "Content-Type: application/json" \
  -d '{"query":"我计划 8 月去云南 7 天，预算 5000 元，喜欢自然景观。"}'
```

## v1.0 范围与限制

当前版本专注于完整、可演示的本地产品流程：

- “AI 生成”由浏览器中的规则和模板实现，并非调用通用代码大模型。
- 项目数据保存在运行服务的 SQLite 数据库中；当前版本未提供多设备公网同步。
- 分享和部署按钮用于展示产品交互，不会执行真实云端发布。
- 编辑器提供完整源码编辑能力，但暂不包含语法高亮、文件树和版本历史。
- 预览适用于纯前端 HTML/CSS/JavaScript，不包含多文件打包或第三方依赖安装。

## 后续方向

- 接入真实大模型，实现开放式应用生成与连续对话修改
- 支持多文件项目、文件树和语法高亮
- 增加生成流式输出、差异对比和版本回滚
- 支持项目持久化、导入导出和 ZIP 下载
- 接入真实部署平台，生成可公开访问的应用链接
- 为生成代码增加更严格的安全策略和错误诊断

## 版本

**Atoms Demo v1.0.0** — 首个可运行版本，完成从自然语言需求到生成、编辑和预览应用的核心闭环。
