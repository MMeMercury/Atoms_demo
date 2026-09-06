# Tasks 1–6 实施进度与 Task 6 真实评测报告

工作目录：`/Users/tal/Atoms_demo`。继续使用原 Atoms Demo；未新建独立应用、未提交、未推送、未部署。

## 当前结论

Task 6 的模块实现、真实双模型评测和回归验证已完成；质量验收尚未完成。严格匹配 Precision / Recall / F1 未达到 90%，不能把本轮称为 V0.1 全部达标。

## Tasks 1–5 已有成果与接入状态

| 任务 | 已完成内容 | 当前边界 |
|---|---|---|
| Task 1 | Ontology、原子事实映射、UNMAPPED、用户语言 presenter、26 条回归 | 原有规则回归覆盖率/字段精度 100%，无依据映射 0%；非线上盲测 |
| Task 2 | 旧版 Semantic Unit Pydantic Schema、原文证据与复杂句表达测试 | 保持兼容；Task 6 使用版本 2.0 契约 |
| Task 3 | 七类 Dialogue Act + UNKNOWN、目标定位、分类测试 | 保守规则分类；尚未作为自动 Patch 执行器 |
| Task 4 | 七类核心表、迁移、不可变历史、来源追溯、快照和索引 | 仓储已实现；现有前端仍使用旧 JSON 状态，尚未贯通新历史仓储 |
| Task 5 | REQUIREMENT/CODING/UNKNOWN Router、主次意图、前端分发、120 条回归 | 回归 Macro F1 1.0，双向误路由 0%；不是独立盲测 |

详见 `ONTOLOGY_IMPLEMENTATION.md`、`SEMANTIC_UNIT_SCHEMA.md`、`DIALOGUE_ACT_SCHEMA.md`、`REQUIREMENT_DATABASE.md`、`GLOBAL_INTENT_ROUTER.md`。

## Task 6 开发清单

| 编号 | 实现 | 状态 |
|---|---|---|
| T6.1 | 14 类通用 SemanticUnit、七个必填语义字段、Pydantic/JSON Schema | 完成 |
| T6.2 | 轻量字符标准化、双向原文 offset mapping | 完成 |
| T6.3–4 | LLM Structured Extractor、独立语义拆分提示与行业反例 | 完成；质量未达标 |
| T6.5 | 字面证据定位、重复片段消歧、唯一片段自动纠正模型位置、非字面改写审计 | 完成；真实蕴含率仍待独立复核 |
| T6.6 | 局部否定/数值界限/V0/Future/优先级/试探修正规则 | 完成 |
| T6.7 | 精确重复与保守共享宾语父项删除 | 完成 |
| T6.8 | 200 条跨行业标注数据：274 正例语义、47 禁止补全负例 | 完成；扩展标签尚无独立人工复核 |
| T6.9 | 一对一匹配、分领域指标、缺失/错误样本计分、去重独立评测 | 完成；严格字符串评分不等于蕴含判定 |
| T6.10 | Flash 与 Pro，每版各 200 条真实请求 | 完成，共三轮完整比较 |
| T6.11 | 修复 JSON 输出约束、模型 offset 误拒、默认优先级推断；完整重跑 | 完成三轮迭代 |
| T6.12 | 可选 Verifier、同候选开关消融 | 完成实验；新 API 默认关闭 |

## 关键架构与文件

```text
原文 → Text Processor → LLM Extractor → Evidence Validator
     → Rule Normalizer → Conservative Dedup → Optional Verifier → SemanticUnits
```

- `backend/app/requirements/decomposition/schema.py`：版本 2.0 契约；不改变旧版 Schema/数据库。
- `text_processor.py`、`evidence.py`：保留原文及字符映射；不把标准化字符串伪装成用户原话。
- `prompts.py`、`llm.py`：模型只看到当前原文和字符标准化文本，看不到测试标签或行业分类。
- `rules.py`、`dedup.py`：通用规则，无金融/教育等行业词表；不把范围、角色或否定不同的事实合并。
- `pipeline.py`：无模型、错误输出、证据失效时保留 UNKNOWN；禁止把错误降级标为模型 Schema 成功。
- `backend/app/main.py`：增加认证接口 `POST /api/requirements/decompose`；默认不外发、Verifier 默认关闭。健康检查复用现有 Preview 浏览器检测，修复 macOS Chrome 漏检。
- `scripts/benchmark_semantic_decomposer.py`：真实模型调用、同输入比较、增量结果保存、同候选无 Verifier 回放。
- `scripts/evaluate_semantic_decomposer.py`、`scripts/evaluate_semantic_dedup.py`：独立评分与报告。
- `tests/data/semantic_decomposer_golden.json`、`semantic_dedup_cases.json`、`semantic_models.example.json`：数据及不含密钥的配置模板。
- `tests/test_semantic_decomposer.py`：37 项离线契约、异常路径、指标计算与 API 测试。

Task 6 不直接执行 Ontology Mapping、Dialogue Patch、Requirement State 更新或 Build Readiness。新接口未接入普通前端，因此不会把内部 id、offset、validator 等字段显示给普通用户。现有 Build / Workspace / Repair / Preview 链路保留。

## 真实模型评测

接口：DeepSeek 官方 `https://api.deepseek.com`；模型由官方 `/models` 返回确认。两个模型均 temperature=0、thinking=disabled、并发 4；Prompt `cross-industry-1.2`，Schema `2.0`。非思考参数依据 [DeepSeek 官方文档](https://api-docs.deepseek.com/guides/thinking_mode/)。

数据集始终保持同一 SHA-256：`5d3de75e27e7fd843838dffae1f3be8ef152168eaaa9ad837ba93991e748640c`。未根据模型输出修改标准答案。前十个领域示例来自用户指定样例，其余由开发代理编写、标注，未经过独立人工盲审。

以下是类型 + normalized_value 严格一对一匹配，并要求证据重叠；忽略空白和部分标点。同义改写、粒度差异会失分，因此这些数值不能直接解释为语义蕴含准确率。

| 指标 | DeepSeek V4 Flash | DeepSeek V4 Pro |
|---|---:|---:|
| Precision | 78.99% | 73.85% |
| Recall | 79.56% | 76.28% |
| F1 | 79.27% | 75.04% |
| Evidence Coverage | 100.00% | 100.00% |
| Schema Valid Rate | 100.00% | 100.00% |
| Polarity Accuracy（匹配单元内） | 99.08% | 99.52% |
| Scope Accuracy（匹配单元内） | 99.54% | 100.00% |
| Priority Accuracy（匹配单元内） | 96.79% | 99.04% |
| Explicitness Accuracy（匹配单元内） | 98.17% | 98.56% |
| 行业 Macro F1 | 84.63% | 78.25% |
| 标注禁止功能命中数 | 0 | 0 |

**Unsupported Unit Rate 尚未测定，JSON 中为 null。** 未匹配项包含同义表达、类型错误、漏标粒度以及真实无依据语义，不能统称为幻觉。20 条陷阱中未命中 47 个禁止补全标签，不代表所有输出的幻觉率为 0%。该验收项保持未通过。

| 领域 | Flash P / R / F1 | Pro P / R / F1 |
|---|---|---|
| finance | 80.00% / 80.00% / 80.00% | 73.08% / 76.00% / 74.51% |
| education | 80.77% / 80.77% / 80.77% | 79.17% / 73.08% / 76.00% |
| commerce | 83.33% / 83.33% / 83.33% | 80.00% / 83.33% / 81.63% |
| recruitment | 75.00% / 80.77% / 77.78% | 67.86% / 73.08% / 70.37% |
| saas | 80.77% / 75.00% / 77.78% | 81.48% / 78.57% / 80.00% |
| ai_tools | 86.67% / 86.67% / 86.67% | 60.00% / 60.00% / 60.00% |
| social | 90.00% / 90.00% / 90.00% | 80.00% / 80.00% / 80.00% |
| games | 90.00% / 90.00% / 90.00% | 80.00% / 80.00% / 80.00% |
| medical | 90.00% / 90.00% / 90.00% | 90.00% / 90.00% / 90.00% |
| iot | 90.00% / 90.00% / 90.00% | 90.00% / 90.00% / 90.00% |
| hallucination_trap | 100.00% / 100.00% / 100.00% | 100.00% / 100.00% / 100.00% |
| complex | 63.89% / 65.71% / 64.79% | 60.26% / 67.14% / 63.51% |

## Verifier 消融与默认策略

同一批原始抽取候选分别经开启/关闭 Verifier 的流程处理；关闭版不重新调用模型。关闭时未通过字面支持的改写降为 UNKNOWN，因此召回提升部分来自允许审计后的同义表达，不能全归因于纠错。

| 模型 | Precision 增量 | Recall 损失 |
|---|---:|---:|
| deepseek-v4-flash | 0.36 个百分点 | -4.38 个百分点 |
| deepseek-v4-pro | 0.15 个百分点 | -3.65 个百分点 |

负的 Recall 损失表示召回有所提高。但精度增益不足 0.4 个百分点，且没有独立证据证明幻觉率下降，未满足“明显收益”的完整标准。故认证接口默认 `use_verifier=false`；实验显式开启，两个版本的完整指标均保留。不开启时对无法字面确认的改写采用 UNKNOWN，是当前保守降级限制。

## 测试与启动

- 最终全项目 Python 回归：159 项全部通过（44.75 秒），其中 Task 6 专项 37 项。
- Node presenter 与 intent workflow 回归通过；补丁格式检查通过。
- 去重标注集：23 组，12/12 次删除正确，36 个保留单元零误删；删除精度 100%，误合并率 0%。仅代表这些确定性测试。
- 启动验证：首页、静态资源、OpenAPI、健康检查均为 200；未认证的新接口请求为 401。结果见 `reports/semantic_decomposer/startup.json`。使用临时数据库和存储；测试结束关闭服务。
- 全套回归涵盖已有 Agentic Build、Repair、Preview、用户隔离和需求历史测试。

## 可复现产物

最终：`reports/semantic_decomposer/final/summary.json`、`model_1_metrics.json`、`model_2_metrics.json`、`*_predictions.json`、`*_extraction_candidates.json`、`*_without_verifier_metrics.json`、`source_hashes.json`。前两轮结果保留在同级 `deepseek_v4/` 和 `deepseek_v4_v1_1/`。

```bash
.venv/bin/python -m unittest tests.test_semantic_decomposer -v
.venv/bin/python -m scripts.evaluate_semantic_dedup
.venv/bin/python -m scripts.evaluate_semantic_decomposer --predictions reports/semantic_decomposer/final/model_1_predictions.json --output /tmp/semantic-metrics.json
```

重跑真实模型时在本地环境配置 DEEPSEEK_API_KEY、DEEPSEEK_BASE_URL、SEMANTIC_MODEL_A、SEMANTIC_MODEL_B，再运行 benchmark 脚本并显式添加 `--allow-external-processing`；凭据不放进 manifest 或报告。此轮只临时使用用户授权的密钥，未保存到仓库 .env。

## 未完成的质量事项

1. 同义表达与粒度评分：需要独立复核 accepted_values / expected types，不能为提高分数把任意输出自动加入金标。
2. FEATURE/DATA、PREFERENCE/GOAL、FEATURE/CONSTRAINT 仍存在边界混淆，且有数据单元和角色职责漏拆。
3. 字面证据只能证明引用存在；“完全由原文蕴含”仍需逐单元审查，尤其是错误属性和跨句对象补全。
4. 标注规范有待澄清：用户示例“先把市场分析和建议做出来”为市场建议标 HIGH，但一般规则要求明确优先级词；某些权限句只标 WORKFLOW，另一些同时标 ROLE。当前保留用户金标，不篡改。
5. 主要行业 P/R ≥85%、总体 F1 ≥90%、幻觉率阈值尚未满足或尚无可信统计，因此 Task 6 质量验收未完成。
6. Task 4 仓储和 Task 6 单元到后续 Mapping / Patch / State 的业务贯通仍是后续工作，不能把本轮模块测试通过称为全链路已接通。
