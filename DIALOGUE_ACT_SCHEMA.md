# Task 3：Dialogue Act

`backend/app/requirements/dialogue_act_schema.py` 定义 Pydantic 契约、动作说明与每类至少三个可执行测试例；`dialogue_act_classifier.py` 提供保守中文规则分类器。两者作为独立中间层，不直接变更现有 Requirement State 或 Build 链路。

## 动作边界

| 动作 | 含义 | 示例 |
|---|---|---|
| ADD | 新增需求 | 新增导出功能；增加邮件提醒；支持上传文件 |
| MODIFY | 替换旧需求内容，保留目标与新值 | 把目标用户从教师改为学生；将响应时间改成1秒；把列表替换为看板 |
| REMOVE | 删除需求或撤销已采纳需求 | 删除登录需求；移除分享功能；取消短信提醒 |
| CONFIRM | 接受已有需求或候选方案 | 确认导出功能；同意这个方案；就按这个方案做 |
| REJECT | 否决候选建议或方案 | 拒绝自动交易方案；不同意这个建议；不接受付费登录 |
| PRIORITIZE | 调整优先级或实现次序 | 搜索优先级设为P0；优先实现导出功能；把登录优先级降到P2 |
| DEFER | 保留需求，延后到 Future | 登录以后再做；把推荐功能延后到下一版；暂缓社交功能 |
| UNKNOWN | 无法可靠识别或尚属试探 | 再看看吧；这个不太对；要不改一下？ |

## 使用

```python
from backend.app.requirements.dialogue_act_classifier import classify_dialogue_acts
from backend.app.requirements.dialogue_act_schema import RequirementTarget

result = classify_dialogue_acts(
    "新增搜索功能，并删除登录",
    [RequirementTarget(id="login", text="登录", status="CONFIRMED")],
)
# ADD, REMOVE；删除动作定位到 login。
```

每个动作包括 act、source_span、target_text、target_id、replacement、priority、scope、confidence、needs_resolution。source_span 复用 Task 2 类型，使用 Unicode 码点的左闭右开偏移，并由 Batch 验证与原文切片一致。

“不要登录”在目标已确认时为 REMOVE，目标为候选时为 REJECT；无上下文时识别为 REJECT 且标记 needs_resolution，不假定系统中已存在该需求。“删除这个功能”可以识别 REMOVE，但指代未解析时不填 target_id。目标名存在重复时也不猜测。

DEFER 强制 scope=FUTURE。MODIFY 必须提供 replacement。“优先做”可以识别为 PRIORITIZE，但 priority 仍为 UNSPECIFIED，不凭措辞推测 P0。UNKNOWN 保持低置信度，明确问句也保守处理。confidence 是规则分类信号，不是经统计校准的概率。

## 验收与指标

`tests/dialogue_act_cases.json` 包含 40 条人工标注样本：七种动作各至少四条，另有模糊表达、多动作句与上下文区分样本。定义中的每类三个例句也逐条执行测试。

准确率采用严格的整句动作序列匹配：一句话中的动作类型、数量和顺序必须全部与标注一致才算正确，UNKNOWN 纳入分母。不是只要命中某一个动作就计为正确。

执行：

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_dialogue_act.py' -v
```

逐条结果保存在 `tests/dialogue_act_results.json`。本轮结果为 40/40，Act Classification Accuracy = 100%；15 项测试通过。

## 限制

这是围绕明确中文表达的规则基线及人工标注回归测试，不是独立盲测或线上模型准确率。复杂省略、跨句修饰、引用内容、隐含修改意图仍需要后续上下文解析与更广测试集。该分类器未接入需求状态执行器；未来执行 REMOVE/MODIFY 等动作前必须检查目标解析与会话状态，不能仅凭高分类置信度执行。

Schema 可使用 DialogueActBatch.model_json_schema() 导出；原文一致性和跨字段约束仍由 Pydantic 校验器执行。
