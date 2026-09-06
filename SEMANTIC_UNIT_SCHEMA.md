# Task 2：Semantic Unit Schema

实现文件：`backend/app/requirements/semantic_unit_schema.py`。

每个单元严格要求七个字段，不允许临时扩展字段：

| 字段 | 语义 |
|---|---|
| type | 原子语义信号类型，与既有 Parser 信号命名对齐；不是 ontology 字段名 |
| source_span | 原文 text、start、end，不能为空；包含否定、范围等必要修饰证据 |
| normalized_value | 单个语义命题，规范化不得引入新语义；条件规则必须保留条件 |
| polarity | POSITIVE / NEGATIVE / UNSPECIFIED |
| priority | P0 / P1 / P2 / P3 / UNSPECIFIED；“必须”不自动等于 P0，“优先做”保留相对描述 |
| scope | V0 / FUTURE / CURRENT / UNSPECIFIED；缺省范围不猜为 V0 |
| explicitness | EXPLICIT / TENTATIVE / INFERRED；试探性表达与 AI 推断均不等于用户确认 |

一个输入通过 SemanticUnitBatch 包含多个单元。独立单元允许共享证据区间，例如“V0可以添加任务和标记完成”拆成两个 FEATURE，各保留完整共享限定证据。否定可与未来和试探性同时出现。

source_span 使用 Python Unicode 码点，零起始、左闭右开；不是 JavaScript UTF-16 下标。独立 SourceSpan 校验长度和区间，Batch 进一步验证原文切片完全一致。

```python
from backend.app.requirements.semantic_unit_schema import SemanticUnitBatch

batch = SemanticUnitBatch.model_validate(payload)
json_schema = SemanticUnitBatch.model_json_schema()
```

Pydantic 负责结构与证据交叉校验；导出的 JSON Schema 表达字段、类型、枚举和必填约束，原文切片匹配仍须运行 Pydantic 校验。结构合法不代表语义理解正确，否定与范围的抽取质量属于后续 Parser 任务。

`tests/semantic_unit_cases.json` 提供 10 条复杂自然语言及人工编写的语义表示，包括多能力、否定、未来、优先级、条件规则、试探性表达、角色、修正、Unicode 及共享证据。这是 Schema 表达能力验收，不是声称 Parser 已自动抽取出这些表示。

本任务新增独立中间层契约，不迁移现有 Parser 或改变 Build/Repair/Preview 的输入，以便下一步按该契约改造抽取器。

验证命令：

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_semantic_unit_schema.py' -v
```
