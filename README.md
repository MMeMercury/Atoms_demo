# Atoms Demo v1.0

Atoms Demo 是一个以“先把需求说清楚，再把产品真正做出来”为核心的 AI 应用生成平台。它不是把一句话直接套进 CRUD 模板，而是先进行事实抽取与多轮需求收敛，待用户确认产品方案后，再生成可编译、可运行、可继续修改的 React 应用。

当前版本已经完成从注册登录、需求澄清、方案确认、真实代码生成、自动构建与修复，到在线 Preview 和历史项目持久化的端到端闭环。

- 当前版本：`v1.0.0`
- 在线实例：[https://43.132.193.36](https://43.132.193.36)
- 技术栈：FastAPI、SQLite、JWT、React、TypeScript、Vite、DeepSeek / OpenAI-compatible API、Docker
- 生产部署：腾讯云 Ubuntu + Docker + Caddy + HTTPS

## 1. 项目解决什么问题

传统的 AI Coding 流程通常直接从一句模糊描述开始写代码，容易出现三类问题：

1. AI 没有正确理解用户已经明确表达的事实；
2. 产品范围尚未确定，就提前套用登录、数据库、CRUD 等通用模块；
3. 生成了“看起来像代码”的文本，却没有真正安装依赖、编译和运行验证。

Atoms Demo 将流程拆成相互隔离、可验证的阶段：

```text
用户原始需求
    ↓
Requirement Signal Extraction：先识别用户表达的语义类型
    ↓
Atomic Semantic Claims：拆成独立、可验证且保留 evidence 的 Claims
    ↓
Ontology Mapping：映射 confirmedFacts，无法映射的信息进入 unmappedFacts
    ↓
Research Resolver：外部产品引用必须至少命中一个官方来源
    ↓ 程序化 Schema / Evidence 校验
Product Proposal：提出候选产品方案与关键分歧
    ↓ 最多 3 个高影响问题/轮，多轮收敛
用户确认产品方案
    ↓
Build Spec → Implementation Plan → Coding Agent
    ↓
真实 npm install / npm run build
    ↓ 失败时读取错误并自动修复，最多 3 轮
浏览器运行时验证
    ↓
同源、鉴权、按用户隔离的 Preview
```

最重要的设计原则是：事实抽取器不生成产品模块、不设计页面、不推导技术方案；产品方案生成器也不能绕过用户确认直接进入代码阶段。

## 2. 核心实现思路

### 2.1 Meaning-first 需求理解

Requirement Understanding 不再从固定字段开始，而是依次执行：

1. 识别 PRODUCT_IDEA、USER_PROBLEM、USER_GROUP、GOAL、FEATURE、WORKFLOW、BUSINESS_RULE、CONSTRAINT、REFERENCE_PRODUCT、PREFERENCE、CORRECTION、REJECTION、EXAMPLE、UNKNOWN 等信号；
2. 在分类前形成独立、可验证且不增加业务含义的 Atomic Semantic Claims；
3. 再将 Claims 映射到当前 ontology；
4. PREFERENCE、EXAMPLE、REFERENCE_PRODUCT 或 UNKNOWN 等不适合当前 schema 的信息进入 `unmapped_facts`，不会被丢弃或强塞进错误字段；
5. explicit / normalized_explicit 进入 confirmedFacts，inferred 只进入 candidateAssumptions；
6. 工作流同时保留 lightweight relations，支持角色、事件、条件和动作关系。

每条 Claim 和事实保留原文证据、字符位置、状态和置信度。Validator 检查 evidence、复合语义拆分、推断越权、信息保留和语义空结果。模型返回无效 JSON 时提供本地 meaning-first 解析回退。

外部产品引用由独立 Research Resolver 处理。可选接入 Tavily、Serper 或旧 Bing 兼容端点；只有确定性官方域名检查至少找到一个官方来源，引用才标记为 `verified_official`。搜索失败、未配置 Key 或只有百科/评论站结果时，系统继续询问用户，而不是让模型猜测。微软已停止旧 Bing Web Search API，因此新部署建议优先 Tavily 或 Serper。

### 2.2 多轮需求收敛，而不是无限追问

产品方案阶段基于已经通过校验的事实工作，并明确区分：

- 用户事实：用户已经明确确认；
- AI 归一化：只改变表述，不增加含义；
- AI 建议：帮助用户快速选择的候选方案；
- 待确认：会实质影响产品范围、业务规则、交互或验收的分歧。

每轮只询问最多 3 个影响最大的关键问题。系统是否可以进入构建阶段，不以“所有字段都填满”为标准，而以阻塞性决策是否解决、信息是否足以形成可验证的 V0.1 为标准。非阻塞缺失项会被记录，但不会导致流程无限追问。

### 2.3 Human-in-the-loop 构建门禁

需求分析完成后，系统先向用户展示产品目标、目标用户、核心场景、功能范围、关键规则和待确认项。只有用户明确确认，后端的 Build Readiness 校验通过后，才能生成 Build Spec 和代码。

这让用户可以在成本最低的阶段修正方向，也使每次构建都有明确的需求来源。

### 2.4 真实 Agentic App Generation

Coding Agent 不再只返回单文件 HTML，而是创建独立的 React + TypeScript + Vite 多文件 Workspace，并执行真实工程流程：

1. 根据已确认方案生成结构化 Build Spec；
2. 生成页面、功能、交互契约和文件级实施计划；
3. 通过受约束的 Workspace 文件工具写入工程文件；
4. 执行 `npm install` 和 `npm run build`；
5. 若构建失败，读取 stdout、stderr 和相关文件，执行针对性修复；
6. 启动 Vite Preview，并用 Chrome/Edge/Chromium 检查页面挂载、可见内容和运行时错误；
7. 运行时失败时再次修复，成功后才将项目标记为 `preview_ready`。

用户后续修改会尽量只更新相关文件，再重新构建与验证，而不是无条件覆盖整个项目。

### 2.5 用户隔离与持久化

- 邮箱验证码支持自动注册与登录；
- 密码采用安全哈希存储，不保存明文；
- JWT 通过 HttpOnly Cookie 保存，生产环境启用 `Secure` 与严格 SameSite 策略；
- SQLite 持久化用户、项目、会话、需求状态和构建状态；
- 所有项目查询与修改均按 `user_id` 隔离；
- 生成的 Workspace 与 Preview 同样校验项目所有权；
- 生产数据统一挂载到 `/var/data`，容器重启后仍保留。

### 2.6 邮箱投递状态与退信处理

验证码发送不再把服务商接受误写成“邮件已经送达”。系统会先执行严格的邮箱格式校验，并在生产邮件模式下检查收件域是否发布 MX 记录。没有邮件服务器的域名会在发送前被拒绝；服务商当场拒绝收件人时，页面显示明确提示，并立即使本次验证码失效，不会占用重试限额。

生产推荐使用腾讯云 SES SendEmail API。验证码通过审核后的触发类模板发送，API 请求携带唯一 RFC Message-ID 和 `X-Tencentcloudses-Cb-DeliveryId`。每次发送都会写入 `email_deliveries`，状态区分 `submitting`、`accepted`、`delivered`、`bounced`、`rejected` 和 `failed`。前端查询投递状态；腾讯云回调的 `delivered`、`deferred`、`bounce` 和 `dropped` 事件会更新状态，硬退信或丢弃会立即使验证码失效。

MX 只能证明域名能够接收邮件，不能证明某个具体邮箱账号存在。兼容 SMTP 模式只表示邮件已被提交；腾讯云 SES 模式则通过 Delivery/Bounce Webhook 获得最终状态。回调 URL 使用随机 Token，回调中的 delivery ID 和收件地址还必须与数据库记录一致，重复事件可以幂等处理。

## 3. 当前完成度

| 能力 | 状态 | v1.0 说明 |
|---|---|---|
| 邮箱验证码注册/登录 | 已完成 | 未注册邮箱验证成功后自动创建账号 |
| JWT 会话恢复 | 已完成 | HttpOnly Cookie，生产环境安全属性 |
| SQLite 持久化 | 已完成 | 用户、项目、需求与构建记录持久保存 |
| 多用户数据隔离 | 已完成 | API、历史会话、Workspace、Preview 按 `user_id` 校验 |
| 历史聊天与新建对话 | 已完成 | 项目/会话可创建、读取、继续与删除 |
| Requirement Understanding | 已完成 | Signals、Atomic Claims、Ontology Mapping、unmappedFacts、relations |
| Research Resolver | 已完成 | Tavily / Serper / Bing 适配；至少一个官方来源才核验通过 |
| Parser 程序校验 | 已完成 | Evidence、拆分、推断分流、信息保留和语义空结果校验 |
| 多轮需求澄清 | 已完成 | 每轮最多 3 个高影响问题，具备明确停止条件 |
| Product Proposal / Brief | 已完成 | 事实、AI 建议、假设和待确认项分层展示 |
| 用户确认后构建 | 已完成 | 未通过 Build Readiness 时拒绝进入代码阶段 |
| 多文件 React 应用生成 | 已完成 | React + TypeScript + Vite 独立 Workspace |
| 自动构建与修复 | 已完成 | 真实构建，编译/运行时错误最多自动修复 3 轮 |
| 可运行 Preview | 已完成 | 同源鉴权 Preview，浏览器运行时校验 |
| Code / Preview 切换 | 已完成 | 可查看文件、编辑代码并刷新预览 |
| 自然语言局部修改 | 已完成 | 尽量修改相关文件并重新构建 |
| Docker 生产部署 | 已完成 | 腾讯云实例已运行，数据目录持久挂载 |
| 团队协作、版本分支与回滚 | 未实现 | 列入后续扩展 |
| 强隔离代码沙箱与弹性 Worker | 部分完成 | 现有路径与所有权保护可用，仍需容器级隔离与队列 |
| 一键发布生成应用 | 未实现 | 当前为平台内 Preview，不是独立生产发布 |

## 4. AI Coding 工具使用说明

### 4.1 面向产品使用者

1. 打开平台，输入邮箱并获取验证码；验证码验证成功后，未注册用户会自动注册并登录。
2. 新建一个项目，用自然语言描述想解决的问题。优先说明用户、场景、当前问题和目标，不必先设计页面。
3. 查看 Fact Parser 提取出的“用户事实”和解析轨迹，发现误解时直接在对话中纠正。
4. 回答系统每轮提出的 1～3 个关键问题，也可以直接修改 AI 给出的候选产品方案。
5. 查看收敛后的 Product Proposal，确认产品目标、范围、业务规则和验收方向。
6. 点击确认并开始构建。页面会持续展示规划、写文件、安装依赖、构建、修复和运行时检查的真实状态。
7. 构建成功后在 Preview 中操作应用，在 Code 中查看或编辑文件；保存后重新构建即可刷新 Preview。
8. 需要调整时可输入自然语言修改要求，系统会对相关文件执行局部修改和再次验证。

示例 Prompt：

> 我想做一个面向自由职业者的报价管理工具。用户可以建立客户和项目，根据工时与费率生成报价单，并查看待确认、已接受和已拒绝的报价。第一版只服务个人用户，不需要团队协作。

### 4.2 面向开发者的 AI Coding 协作建议

继续使用 AI Coding 工具维护本项目时，建议把任务写成可验证的闭环，而不是只要求“生成某个页面”：

- 明确变更属于 Fact Parser、需求收敛、生成器、运行时还是 UI；
- 明确禁止破坏的边界，例如事实抽取器不得同时生成产品方案；
- 为语义行为提供代表性输入与期望输出；
- 要求 AI 修改实现、Schema、Validator、Downstream 和测试，而不只修改 Prompt；
- 对生成能力要求实际执行构建和浏览器运行时验证；
- 先检查 Git diff 与测试结果，再提交代码；
- 密钥、SMTP 授权码、JWT Secret 和生产 `.env` 永远不进入 Git。

## 5. 本地运行

### 5.1 环境要求

- Python 3.11+
- Node.js 20+ 与 npm
- Chrome、Edge 或 Chromium（用于 Preview 运行时验证）
- 可选：Docker Desktop / Docker Engine

### 5.2 安装与启动

```powershell
cd E:\秋招\atoms\Atoms_demo
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

浏览器访问 [http://127.0.0.1:8000](http://127.0.0.1:8000)。前后端由同一 FastAPI 服务提供，不需要单独启动前端开发服务器。

### 5.3 关键环境变量

```ini
APP_ENV=development
DATA_ROOT=./data
DATABASE_PATH=./data/atoms.db
GENERATED_ROOT=./generated

JWT_SECRET=请替换为随机长密钥
JWT_TTL_SECONDS=604800

DEEPSEEK_API_KEY=你的真实密钥
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-v4-flash

# 可选：外部产品引用核验。auto 会优先 Tavily，其次 Serper，最后兼容旧 Bing。
# 没有配置搜索 Key 时，引用会保持“待确认”，系统不会猜测。
RESEARCH_PROVIDER=auto
RESEARCH_TIMEOUT_SECONDS=8
TAVILY_API_KEY=
SERPER_API_KEY=
BING_SEARCH_API_KEY=
BING_SEARCH_ENDPOINT=https://api.bing.microsoft.com/v7.0/search

EMAIL_PROVIDER=tencent_ses
TENCENTCLOUD_SECRET_ID=腾讯云CAM子用户SecretId
TENCENTCLOUD_SECRET_KEY=腾讯云CAM子用户SecretKey
TENCENT_SES_REGION=ap-guangzhou
TENCENT_SES_FROM=Atoms <noreply@mail.你的已验证域名>
TENCENT_SES_TEMPLATE_ID=审核通过的验证码模板ID
TENCENT_SES_REPLY_TO=
EMAIL_VALIDATE_MX=true
EMAIL_WEBHOOK_SECRET=替换为随机长密钥
```

腾讯云 SES 必须先验证发信域名、创建发信地址并审核验证码模板。网站仍可继续使用公网 IP，发信域名仅用于邮件身份。腾讯云控制台中的回调地址配置为：

```text
https://43.132.193.36/api/internal/email-events/tencent-ses?token=与EMAIL_WEBHOOK_SECRET相同的URL编码值
```

模板至少提供 `{{code}}` 和 `{{expires_minutes}}` 两个变量。建议给 API 密钥使用只允许 SES 发信的 CAM 子用户，不要使用主账号密钥。开发环境未完整配置 SES 时会保留页面显示验证码的本地回退；生产环境不得依赖该回退。需要暂时保留 QQ 邮箱时可将 `EMAIL_PROVIDER=smtp` 并继续使用原 SMTP 变量，但此模式不能把异步退信实时返回页面。

### 5.4 Docker 启动

```bash
docker build -t atoms-demo:1.0 .
docker run -d --name atoms-demo \
  --env-file .env.production \
  -p 10000:10000 \
  -v /opt/atoms-data:/var/data \
  atoms-demo:1.0
```

生产部署、腾讯云更新、HTTPS、备份和回滚步骤见 [DEPLOYMENT.md](./DEPLOYMENT.md)。

## 6. 测试

```powershell
cd E:\秋招\atoms\Atoms_demo
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

测试覆盖重点包括：

- Fact Parser 的原子事实拆分、原文证据、修正识别和 Validator；
- 需求停止条件、阻塞问题与 Product Brief 结构；
- 邮箱验证码自动注册、JWT 恢复和用户数据隔离；
- 多 Agent 需求到构建流程；
- 多种非同质化需求的真实 React/Vite 构建；
- 编译错误与运行时错误修复；
- Workspace 路径越界防护、局部修改和同源 Preview。

## 7. 创新点

1. **解析与方案生成职责隔离**：Fact Parser 只忠实抽取原文，Product Proposal 才负责提出候选模块，避免同一次模型调用一边解释事实、一边擅自设计产品。
2. **可追溯的原子事实**：事实包含 evidence、字符边界、状态与置信度，需求结论可以回到用户原话，而不是只能相信模型摘要。
3. **基于决策影响的收敛机制**：不追求通用 Schema 的机械完整率，只追问会改变范围、规则、交互或验收的阻塞问题。
4. **AI 建议与用户事实分层**：允许 AI 积极提出 V0.1 候选方案，同时清楚标记来源，兼顾创造力与可信度。
5. **构建前的人类确认门禁**：需求未确认时不生成代码，把返工控制在成本更低的产品决策阶段。
6. **从“代码文本”升级为“可执行证据”**：真实安装、编译、启动并用浏览器验证；构建日志和运行时错误成为 Repair Agent 的输入。
7. **同源、鉴权的生成应用 Preview**：Preview 不绕过平台权限，项目、文件和运行实例均与用户身份绑定。
8. **需求到修改的连续上下文**：历史事实、方案、Build Spec、文件与构建状态持续保存，后续修改可以基于已有工程局部演进。

## 8. 如果继续投入，下一步如何扩展

### P0：生产稳定性与安全

- 将生成代码放入独立、短生命周期的容器或 microVM，限制 CPU、内存、网络、进程和文件系统权限；
- 使用任务队列和独立 Build Worker，支持并发、重试、超时、取消与横向扩容；
- 将 SQLite 升级为 PostgreSQL，将生成物迁移到对象存储；
- 增加 SMTP 发送频控、验证码风控、审计日志、密钥管理和依赖安全扫描；
- 建立数据库、生成 Workspace 和环境配置的自动备份与恢复演练。

### P1：生成质量与可控性

- 建立需求理解、方案质量、首轮构建成功率和修改成功率的评测集；
- 引入需求—功能—文件—测试的双向追踪，展示每段代码对应的产品决策；
- 增加 Git 式版本快照、可视化 Diff、一键回滚和分支方案对比；
- 让 Agent 自动生成单元测试、端到端测试、无障碍检查和性能预算；
- 支持更多应用模板，但模板只作为实现加速器，不反向污染需求理解。

### P2：完整产品化

- 支持团队空间、角色权限、评论、审批和多人协作；
- 为每个生成应用提供独立域名、环境变量、数据库迁移与一键发布；
- 增加流式 Agent 事件、成本/Token 可观测性、质量看板和失败诊断；
- 支持外部数据库、支付、文件存储、企业 SSO 和第三方 API Connector；
- 根据项目复杂度动态选择模型、Agent 数量与构建策略，控制质量、延迟和成本。

## 9. 已知限制

- 当前 SQLite 适合单机 v1.0，多个应用实例共享写入时应迁移到 PostgreSQL；
- 生成代码目前与主服务处于同一宿主机资源边界，尚未达到不可信代码的强沙箱标准；
- 首次生成需要下载 npm 依赖，速度受服务器网络和缓存影响；
- Preview 是平台内验证环境，尚未提供生成应用的一键独立生产发布；
- 本地规则回退用于保证 Demo 可用，复杂产品需求仍建议配置真实大模型 API；
- 直接使用公网 IP 的 HTTPS 证书周期较短，必须确保 Caddy 自动续期正常；正式长期运营更建议绑定域名。

## 10. 安全说明

不要提交以下内容：

- `.env`、`.env.production`；
- DeepSeek 或其他模型 API Key；
- JWT Secret；
- SMTP 授权码；
- SQLite 数据库文件；
- 用户生成的 Workspace 与构建产物。

仓库中的 `.env.example` 只应包含变量名和安全占位符。

## 11. 项目结构

```text
Atoms_demo/
├─ backend/app/
│  ├─ agents/              # Fact Parser、需求收敛、Brief、Coding Agent
│  ├─ main.py              # API、鉴权、项目、构建与 Preview 路由
│  ├─ database.py          # SQLite 初始化与持久化
│  └─ email_service.py     # 邮箱验证码发送
├─ frontend/               # Atoms 工作台界面
├─ tests/                  # 需求语义、鉴权、构建、修复与 Preview 测试
├─ Dockerfile
├─ render.yaml             # 可选 Render Blueprint
├─ DEPLOYMENT.md
└─ README.md
```

## 12. License

当前仓库尚未声明开源许可证。在添加明确的 LICENSE 文件前，默认保留全部权利。
