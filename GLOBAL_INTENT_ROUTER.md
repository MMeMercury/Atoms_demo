# Task 5：Global Intent Router

## 完成进度

已在现有 Atoms 项目实现统一路由器，并接入真实用户输入入口：

```text
User Input
  → primary_intent + confidence + optional secondary_intent
  → REQUIREMENT_DISCOVERY / CODING_WORKSPACE / CLARIFICATION
```

## 工作流边界

| Intent | 定义 | Workflow |
|---|---|---|
| REQUIREMENT | 产品想法、目标用户、范围、约束、规则、优先级、需求讨论或澄清回答 | REQUIREMENT_DISCOVERY |
| CODING | 明确的代码实现、修改、调试、测试、代码解释或工程操作 | CODING_WORKSPACE |
| UNKNOWN | 单靠文本与可信上下文不足以确定工作流 | CLARIFICATION |

Router 不等于 Dialogue Act：删除某个需求属于 REQUIREMENT/REMOVE；修改已有应用里的按钮属于 CODING。技术词本身不决定工作流，例如“必须使用 React 作为技术约束”属于需求。

上下文来自当前用户拥有的已保存项目：是否有 PREVIEW_READY 工作区、是否有待回答的需求问题、候选选项。孤立“大学生”是 UNKNOWN；若恰好回答当前需求问题的选项，则为 REQUIREMENT。孤立“继续”不会仅因已有 Workspace 就被强制路由为 Coding。

混合意图保留 secondary_intent，例如“先确认需求范围，再写代码实现”以 REQUIREMENT 为主、CODING 为次。次要意图不会自动启动第二条工作流。

## 实现文件

- `backend/app/agents/global_intent_router.py`：Pydantic Schema、路由定义与保守中文规则基线。
- `backend/app/main.py`：新增认证接口 `POST /api/intent/route`，校验项目归属，并读取可信项目状态。
- `frontend/app.js`：generate 入口先调用 Router；UNKNOWN 显示“梳理需求 / 处理代码”，用户选择后携带 selected_intent；路由请求失败时保留输入，不默认进入任何工作流。
- `tests/global_intent_cases.json`：120 条人工逐条标注案例。
- `tests/test_global_intent_router.py`：指标、混合意图、上下文、模糊输入、Schema 和边界测试。
- `tests/test_user_isolation.py`：认证、跨项目隔离、真实 API 路由和不自动启动构建测试。
- `tests/test_intent_workflow.cjs`：前端三条分支、工作区门槛、明确选择、请求失败与只读 Coding 请求保护。
- `tests/global_intent_results.json`：完整混淆矩阵、逐类指标和逐条结果。

## API

```json
{
  "prompt": "先确认需求范围，再写代码实现",
  "project_id": null,
  "selected_intent": null
}
```

响应：

```json
{
  "primary_intent": "REQUIREMENT",
  "confidence": 0.96,
  "secondary_intent": "CODING",
  "workflow": "REQUIREMENT_DISCOVERY",
  "reason": "先明确需求范围"
}
```

primary_intent 与 workflow 的对应关系由 Pydantic 强制校验。UNKNOWN 置信度不超过 0.5，且不附加猜测的 secondary_intent。confidence 是规则评分，不是经过统计校准的概率；selected_intent 是用户主动选择，不能用它参与分类指标统计。

## 验收结果

人工标注回归集共 120 条：REQUIREMENT 44 条，CODING 44 条，UNKNOWN 32 条。

| 指标 | 结果 |
|---|---:|
| REQUIREMENT F1 | 1.00 |
| CODING F1 | 1.00 |
| UNKNOWN F1 | 1.00 |
| Macro F1 | 1.00 |
| Requirement → Coding | 0/44，0% |
| Coding → Requirement | 0/44，0% |
| 两类互相误路由率 | 0/88，0% |
| 已知类别被弃权为 UNKNOWN | 0 |

每类 F1 = 2TP / (2TP + FP + FN)，Macro F1 对三类等权平均。UNKNOWN 误判计入 FP/FN，不以“保守返回 UNKNOWN”规避指标。Requirement→Coding 分母为全部真实 Requirement，反向同理；双向合并分母为两类样本总数。

测试强制断言 Macro F1 ≥ 0.90，且 Requirement→Coding、Coding→Requirement、合并误路由率均 < 5%。报告保留每条错误与混淆矩阵，便于持续扩充样本后监控。线上真实误路由率仍需人工回标，不能从模型置信度直接推算。

本轮最终验证：Python 完整回归 122 项通过；Node 工作流分发测试与原 presenter 测试通过；JavaScript 语法与 git diff --check 通过。完整回归包含原有 Build、Repair、Preview、历史数据库、Schema 和认证隔离测试。

复现：

```bash
NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1 DEEPSEEK_API_KEY='' RESEARCH_PROVIDER=disabled .venv/bin/python -m unittest discover -s tests -v
node tests/test_intent_workflow.cjs
node tests/test_requirement_presenter.cjs
```

## 执行边界与剩余限制

- 已有 Preview 工作区中的明确局部修改进入现有 modify 链路；没有工作区时提示先完成需求和构建，不跳过 REQUIREMENT_READY 检查。
- Coding 是工作流分类，不代表全部工程能力已实现。代码解释、单独运行测试、部署等输入可以识别，但当前聊天入口尚未接入对应执行器，因此显示说明，不把它们误当成代码修改。
- 本次指标来自明确标注的中文回归集，不是独立盲测，不代表任意表达或线上流量均达到 100%。复杂引用、否定、多阶段计划、隐含指代及英语输入仍需更广评测与后续语义模型支持。
- 未改变 Task 4 新历史仓储的接入状态；此次只接通 Global Intent Router 与现有输入工作流。未推送或部署。
