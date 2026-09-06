# Task 4：需求历史数据库

## 任务进度

Task 4 的表结构、可执行迁移、仓储接口与测试已完成，继续使用现有 SQLite，无需新增 SQLAlchemy 依赖。既有 projects、用户、认证、代码与构建数据保留。

此前任务：Task 1 Ontology 已实现并接入解析和展示；Task 2 Semantic Unit 契约已完成；Task 3 Dialogue Act 契约及规则分类器已完成。本轮建立这些契约的持久化基础。

## 表结构

| 表 | 用途与关键关系 |
|---|---|
| projects（复用） | 项目与 user_id 归属，原有 JSON 状态字段保留兼容 |
| conversations | 项目下的对话容器，允许同一项目多个对话 |
| utterances | 一轮原始文本、dialogue_acts、请求幂等键及内容摘要 |
| semantic_units | 逐个保存 Task 2 七字段完整 JSON，关联 utterance_id 与序号 |
| requirement_mappings | 单元到 ontology 字段的映射、规范化值、置信度、ontology 版本；允许 UNMAPPED |
| requirement_facts | 不可变需求版本，通过 mapping_id 及 utterance_id 追溯；supersedes_id 指向旧版本 |
| requirement_patches | 本轮动作、before_fact_id、after_fact_id、轮内顺序 |
| requirement_snapshots | 项目 revision 对应的完整状态 JSON，绑定产生它的 utterance_id |
| schema_migrations | 已应用迁移、SHA-256 校验和、时间 |

事实 → Mapping → Semantic Unit → Utterance → Conversation → Project 可完整追溯。Patch 的 after_fact_id 必须来自相同 utterance/project；版本前驱必须属于同一项目。复合外键阻止跨项目、跨轮错误关联。

历史表使用 UPDATE/DELETE 触发器禁止直接覆盖和删除。修改需求追加新事实与 Patch，旧事实原样保留；supersedes_id 唯一，避免同一旧版本出现两个后继。REMOVE 追加 REMOVED 墓碑版本；DEFER 追加 scope=FUTURE 的 ACTIVE 版本。

## 当前状态与快照

current_requirement_facts 视图只返回未被替代、disposition=ACTIVE、explicitness=EXPLICIT 的事实。负向约束仍可能是有效需求，不能仅凭 polarity=NEGATIVE 删除它。FUTURE 需求仍有效，V0 构建时须按 scope 过滤。

试探性与 AI 推断可以保存在版本记录中，但不进入当前已确认视图。快照同时保存 facts（有效需求）、heads（含试探、推断、移除和拒绝的末端版本）及未映射/低置信度 Mapping。旧快照永不重写。

索引包括项目有效状态/范围、事实 utterance、Mapping 单元、对话轮次、Patch 项目及轮次；唯一索引同时保障 revision、请求幂等和前驱唯一性。

## 仓储接口

```python
from backend.app.database import database
from backend.app.requirements.history_store import HistoryStore

with database() as connection:
    store = HistoryStore(connection, user_id=authenticated_user_id)
    conversation_id = store.create_conversation(project_id)
    snapshot = store.save_turn(
        project_id, conversation_id,
        request_key="client-generated-request-id",
        expected_revision=0,
        semantic_batch=semantic_unit_batch,
        mappings=mapping_inputs,
        patches=patch_inputs,
        dialogue_batch=dialogue_act_batch,
    )
```

semantic_batch 接受 Task 2 Pydantic 对象或字典，dialogue_batch 可选并接受 Task 3 对象或字典。MappingInput 包括 unit_index、field_key、normalized_value、confidence；PatchInput 包括 act、mapping_index、before_fact_id。

每个语义单元必须至少有一个 Mapping，无法分类时显式写 UNMAPPED。未映射、低置信度结果不得创建有效事实。修改类 Patch 必须指向已有且未被替代的事实；试探/推断不能执行修改、删除、确认等状态动作。映射与修订的语义正确性仍由上游负责，仓储不从原文猜测目标。

保存整轮时使用 SAVEPOINT：任何映射/补丁失败会回滚本轮已写入的原文、单元、事实和快照。expected_revision 拒绝陈旧写入，唯一 revision 和 SQLite 写锁阻止版本分叉；发生锁冲突时调用方应重读后重试。相同 request_key 与内容重试返回同一快照；不同内容复用键被拒绝。每个接口验证项目所有者。

## 查询示例

```python
store.current(project_id)                       # 当前有效需求
store.superseded(project_id)                    # 已替代版本及后继
store.changes(project_id, utterance_id)          # 指定轮次的补丁
store.trace(project_id, fact_id)                # 原始输入及完整来源
store.snapshot(project_id)                     # 最新快照
store.snapshot(project_id, revision=1)          # 某一历史版本
```

SQL 调试示例（服务请求必须先验证所有权）：

```sql
SELECT * FROM current_requirement_facts WHERE project_id = ?;
SELECT * FROM superseded_requirement_facts WHERE project_id = ?;
SELECT * FROM requirement_patches
 WHERE project_id = ? AND utterance_id = ? ORDER BY ordinal;
SELECT * FROM requirement_snapshots
 WHERE project_id = ? ORDER BY revision DESC LIMIT 1;
```

## Migration 初始化

应用 initialize_database() 会在既有初始化结束后自动执行版本化迁移。亦可显式执行：

```bash
.venv/bin/python -m backend.app.migrations --database /path/to/atoms.db
```

省略 --database 使用应用配置路径。空数据库会先建立用户/项目等基础表，再运行迁移；旧库保留已有项目与 JSON 状态。已执行迁移的校验和必须保持一致，后续变更应新增 SQL 文件。迁移失败整体回滚，重复运行不会重复建表。

本轮已在临时数据库实际执行 CLI 两次验证幂等。测试中亦使用含既有项目与 requirement_state 的数据库验证升级保留原数据。未手动迁移用户的实际业务数据。

## 修改文件

- backend/app/migrations/001_requirement_history.sql：表、外键、索引、视图、不可变触发器。
- backend/app/migrations/__init__.py：事务化版本迁移和校验和保护。
- backend/app/migrations/__main__.py：初始化命令。
- backend/app/database.py：应用初始化接入迁移。
- backend/app/requirements/history_store.py：整轮保存和历史查询。
- tests/test_requirement_history.py：19 项数据库验收测试。

## 测试

数据库专项覆盖：完整追溯、追加修改、删除墓碑、Future 延后、试探确认、UNMAPPED、部分写入失败回滚、重复请求、陈旧版本、旧前驱拒绝、直接 SQL 不可变保护、项目所有权、跨项目外键、迁移重复运行、旧库升级、索引与外键检查、迁移校验和漂移及迁移失败回滚。

完整项目回归命令：

```bash
NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1 DEEPSEEK_API_KEY='' RESEARCH_PROVIDER=disabled .venv/bin/python -m unittest discover -s tests -v
node tests/test_requirement_presenter.cjs
```

最终结果：Python 完整回归 109 项全部通过（其中数据库专项 19 项）；Node presenter 测试通过；迁移 CLI 连续两次初始化通过；git diff --check 通过。Build / Repair / Preview 与认证隔离等现有回归均包含在完整测试内。

## 接入边界与后续工作

- 本轮完成存储层，不将旧版 Parser 输出自动伪装成 Semantic Unit，也未把现有 /extract、/propose 前端流程切换到 HistoryStore；它们暂时继续使用原有 JSON 状态保存。接下来需将 Task 2/3 与 Mapping/Patch 执行器接入该仓储。
- 旧 JSON 项目历史不会自动回填：缺失原始证据时不能编造 utterance_id 或 source_span。后续回填需显式迁移策略。
- 保存历史后的项目硬删除会因外键和不可变保护受限；对外接入前应设计项目归档或授权清理流程，现有删除接口尚未适配这类项目。
- 仓储验证结构和来源关系，不证明规范化值的语义蕴含；Patch 调用方应提供完整的新版本内容。特别是 DEFER、PRIORITIZE 时应保持不相关属性不变，自动补丁归约器属于后续任务。
- UNMAPPED 在快照中保留历史候选，目前没有“解决该未知项”的独立关闭关系。
