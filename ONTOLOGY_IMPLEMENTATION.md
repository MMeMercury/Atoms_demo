# Requirement Ontology 增量实现报告

仓库：MMeMercury/Atoms_demo；基线：30cf7ed。已执行 git pull --ff-only，远程代码已是最新。所有实现均在原仓库内，未创建独立项目，未推送或部署。

## 架构与修改文件

- `backend/app/requirements/requirement_ontology.json`：14 个核心字段与 UNMAPPED 兜底字段，覆盖 USER、GOAL、FUNCTION、CONSTRAINT、RULE、PRIORITY、SCOPE。每个字段均提供类型、多值设置、说明及两个正反例。
- `backend/app/requirements/ontology.py`、`__init__.py`：统一加载字段、信号映射、中文标签及 0.8 映射阈值；Parser Schema 和 prompt 复用此定义。
- `backend/app/agents/requirement_understanding.py`：先提取原子语义，再映射；新增角色、优先级、范围、顺序流程和使用场景信号。保留未覆盖的独立子句。修复角色被当成功能、退款规则出现“需需要”、无 Excel 上下文却推断自动汇总的问题。
- `backend/app/agents/fact_parser.py`：保留低置信度与未知信号为 UNMAPPED；分离 user_facts、normalized_facts、candidate_assumptions；校验提交的事实与原子语义映射一致；不以关键词期待覆盖模型明确的不确定判断。
- `backend/app/requirements/state.py`、`backend/app/agents/app_builder.py`：多轮合并保留字段、来源文本、证据位置、未知信息与独立假设；重新计算未提供字段。对明确修正移除匹配的旧事实。
- `backend/app/agents/build_readiness.py`：从已校验事实恢复目标用户、问题、目标和已确认列表，避免 Proposal 模型改写事实。继续沿用最小充分清晰度判断与现有确认流程，不要求填满 ontology。
- `backend/app/agents/product_brief.py`：明确业务流程、排除范围优先于默认 AI 假设；未提供字段使用中文标签；仅接受事实来源状态。
- `frontend/app.js`：增加 requirementViewModel、标签和文本 presenter；普通需求卡片只显示用户语言、来源标签、待确认信息及 AI 假设，不展示事实 ID、原始字段、置信度、校验版本、内部轨迹。兼容结构化列表，保持 HTML 转义。
- `backend/app/agents/agentic_generation.py`：否定需求不再因关键词触发登录/数据库；补齐 macOS Chrome 路径。其余 Workspace、生成、构建、修复和 Preview 主流程保持原结构。
- `tests/test_requirement_understanding.py`：明确否定能力由 constraint 迁移为 out_of_scope 的验收边界。
- `tests/requirement_ontology_cases.json`、`test_requirement_ontology.py`、`requirement_ontology_results.json`：26 条人工标注案例及逐项结果，另测不确定映射、多轮来源、假设隔离和否定需求构建。
- `tests/test_requirement_presenter.cjs`：用户可见内容及内部字段隐藏、HTML 转义验证。

## 回归指标

26 条案例，27 条应映射事实；全部匹配。

| 指标 | 结果 | 口径 |
|---|---:|---|
| Mapping coverage | 100% | 正确字段和值的匹配数 / 标注的可映射事实数（27/27） |
| Field mapping precision | 100% | 正确字段和值的匹配数 / 实际映射事实数（27/27） |
| Unsupported inference rate | 0% | 实际映射中无标注语义支持的值 / 实际映射事实数（0/27） |

UNMAPPED 不计入可映射分母，但单独要求与标注完全一致。字段错误计入精度错误；值超出标注支持集合计入不支持推断。使用固定人工标注值进行严格比较，不是以 Parser 自报置信度作为正确率。

## 运行验证

Python 完整测试：65 项通过，含金融/学习真实构建、训练记录/活动报名浏览器渲染、真实 Preview、故障 Repair、局部修改、API 用户隔离及需求收敛测试。另有 Node presenter 测试通过、JavaScript 语法与 git diff --check 通过。

测试命令：

```bash
NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1 DEEPSEEK_API_KEY='' RESEARCH_PROVIDER=disabled .venv/bin/python -m unittest discover -s tests -v
node tests/test_requirement_presenter.cjs
node --check frontend/app.js
```

本地启动验证：使用临时 DATA_ROOT 与 GENERATED_ROOT 在 127.0.0.1:8017 启动 uvicorn；浏览器正常显示 Atoms 主页面和邮箱登录层。未发送验证码或使用真实用户数据。

初次全量测试中 Preview 的 HTTP 502 来自本地回环请求经过环境代理；验证命令设置 NO_PROXY 后通过。macOS 浏览器路径缺失已补齐。

## 尚存限制

- 指标衡量本地确定性解析及固定标注集；没有真实模型 API 调用，不能据此宣称任意自然语言或线上 LLM 达到相同准确率。
- 无证据、显式推断、部分新增技术含义会被隔离或拒绝，但 normalized_explicit 的全部语义蕴含无法仅靠确定性规则证明；还需要更广的独立盲测与真实模型评测。
- 本地未知保留按子句和证据区间处理；一个已部分覆盖的长子句内部仍可能遗漏细粒度语义。
- 多轮修正采用同字段、原值精确匹配；复杂撤销、跨字段矛盾及排除范围与既有能力冲突仍需独立状态冲突策略。
- 优先级和纳入范围现已被抽取、保留和展示；现有 BuildSpec 的功能优先级默认策略尚未完全改为逐条消费 priority。此轮没有重构 Coding Agent。
- 前端标签是显式 presenter 映射，新增 ontology 字段时应同步标签；未知字段安全显示“待确认信息”。
