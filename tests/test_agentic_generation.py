import tempfile
import unittest
import urllib.request
from pathlib import Path

from backend.app.agents.agentic_generation import (
    CodingAgent,
    WorkspaceTools,
    create_implementation_plan,
    generate_build_spec,
    run_build,
    build_manager,
    validate_preview_runtime,
)


def ready_state(name: str, users: list[str], goal: str, capabilities: list[str], flow: list[str]) -> dict:
    return {
        "product_name": name,
        "target_users": users,
        "business_goal": goal,
        "explicit_facts": [f"product_type：{name}"] + [f"explicit_feature：{item}" for item in capabilities],
        "build_readiness": {"ready": True, "nonBlockingMissingFields": ["constraint", "success_metric"]},
        "workflow_state": "REQUIREMENT_READY",
        "assumptions": [],
        "product_brief": {
            "productDefinition": [{"text": f"{name}，面向{'、'.join(users)}。", "source": "User Fact"}],
            "targetUsersAndCoreProblem": [{"text": f"核心价值：{goal}", "source": "AI Normalization"}],
            "coreCapabilities": [{"text": item, "source": "User Fact"} for item in capabilities],
            "coreUserFlow": [{"text": item, "source": "AI Normalization"} for item in flow],
            "nonGoals": [{"text": "不实现生产级后台", "source": "AI Assumption"}],
            "nonBlockingOpenItems": [],
        },
    }


class AgenticGenerationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temp.cleanup()

    def build_workspace(self, folder: str, state: dict) -> tuple[Path, WorkspaceTools, CodingAgent, object, object]:
        workspace = self.root / folder
        spec = generate_build_spec(state)
        plan = create_implementation_plan(spec)
        tools = WorkspaceTools(workspace)
        agent = CodingAgent(tools)
        agent.generate(spec, plan)
        return workspace, tools, agent, spec, plan

    def test_financial_workspace_is_real_react_vite_and_builds(self) -> None:
        state = ready_state(
            "金融信息洞察工具", ["散户"], "降低信息获取和筛选成本",
            ["市场信息筛选", "摘要与白话解读", "市场变化视角"],
            ["输入关键词", "筛选市场信息", "查看摘要", "阅读白话解读", "查看市场视角"],
        )
        workspace, tools, _, spec, plan = self.build_workspace("financial", state)
        self.assertFalse(spec.prototypeConstraints.authentication)
        self.assertFalse(spec.prototypeConstraints.database)
        self.assertTrue(spec.prototypeConstraints.mockDataAllowed)
        self.assertIn("src/App.tsx", tools.list_files())
        self.assertIn("src/generatedConfig.ts", tools.list_files())
        self.assertIn("base: './'", tools.read_file("vite.config.ts"))
        self.assertGreaterEqual(len(plan.files), 9)
        config = tools.read_file("src/generatedConfig.ts")
        for expected in ("市场信息筛选", "摘要与白话解读", "市场变化视角"):
            self.assertIn(expected, config)
        result = run_build(workspace, install=True)
        self.assertTrue(result.success, result.stderr or result.stdout)
        self.assertEqual(result.exitCode, 0)
        self.assertGreater(result.durationMs, 0)
        self.assertTrue((workspace / "dist/index.html").is_file())

    def test_learning_workspace_is_distinct_and_builds(self) -> None:
        state = ready_state(
            "大学生学习任务管理工具", ["大学生"], "完成今天的学习任务",
            ["创建课程任务", "标记完成状态", "查看今天的任务"],
            ["查看今日任务", "创建课程任务", "标记完成", "确认完成状态"],
        )
        workspace, tools, _, _, _ = self.build_workspace("learning", state)
        config = tools.read_file("src/generatedConfig.ts")
        self.assertIn('"mode": "tasks"', config)
        self.assertIn("大学生学习任务管理工具", config)
        self.assertNotIn("市场信息筛选", config)
        result = run_build(workspace, install=True)
        self.assertTrue(result.success, result.stderr or result.stdout)

    def test_repair_loop_uses_error_and_workspace_tools(self) -> None:
        state = ready_state("修复测试工具", ["测试用户"], "验证修复", ["创建记录", "标记完成", "查看结果"], ["创建", "完成", "查看"])
        workspace, tools, agent, spec, plan = self.build_workspace("repair", state)
        installed = run_build(workspace, install=True)
        self.assertTrue(installed.success, installed.stderr or installed.stdout)
        tools.delete_file("src/generatedConfig.ts")
        failed = run_build(workspace, install=False)
        self.assertFalse(failed.success)
        app_before = tools.read_file("src/App.tsx")
        changed = agent.repair(failed.stderr, spec, plan, failed.stdout)
        self.assertIn("src/generatedConfig.ts", changed)
        self.assertEqual(app_before, tools.read_file("src/App.tsx"))
        repaired = run_build(workspace, install=False)
        self.assertTrue(repaired.success, repaired.stderr)
        self.assertTrue(any(item["tool"] == "repair_context" for item in tools.operations))
        self.assertTrue(any(item["tool"] == "edit_file" or item["tool"] == "write_file" for item in tools.operations))

    def test_successful_workspace_starts_real_preview_server(self) -> None:
        state = ready_state("Preview 验收工具", ["验收用户"], "验证真实 Preview", ["创建记录", "查看记录"], ["进入", "创建", "查看"])
        workspace, _, _, _, _ = self.build_workspace("preview-e2e", state)
        built = run_build(workspace, install=True)
        self.assertTrue(built.success, built.stderr or built.stdout)
        project_id = -9101
        try:
            preview = build_manager.start_preview(project_id, workspace)
            self.assertGreater(preview.port, 0)
            with urllib.request.urlopen(preview.url, timeout=5) as response:
                body = response.read().decode("utf-8")
                self.assertEqual(response.status, 200)
                self.assertIn('id="root"', body)
            validation = validate_preview_runtime(preview.url)
            self.assertTrue(validation.success, validation.model_dump_json())
            self.assertTrue(validation.rootMounted)
            self.assertTrue(validation.hasVisibleContent)
            self.assertEqual(validation.runtimeErrors, [])
        finally:
            build_manager.stop_preview(project_id)

    def test_fitness_tracker_builds_and_renders_visible_runtime(self) -> None:
        state = ready_state("训练记录工具", ["健身初学者"], "持续记录本周训练", ["记录今天完成的训练", "记录训练时长", "查看本周训练记录"], ["填写训练", "填写时长", "添加记录", "查看本周记录"])
        workspace, tools, _, _, plan = self.build_workspace("fitness", state)
        self.assertEqual(plan.coreInteractionContract.primaryAction, "添加一条带时长的记录")
        self.assertIn('"mode": "tracker"', tools.read_file("src/generatedConfig.ts"))
        built = run_build(workspace, install=True)
        self.assertTrue(built.success, built.stderr or built.stdout)
        try:
            preview = build_manager.start_preview(-9102, workspace)
            validation = validate_preview_runtime(preview.url)
            self.assertTrue(validation.success, validation.model_dump_json())
        finally:
            build_manager.stop_preview(-9102)

    def test_activity_registration_builds_and_renders_visible_runtime(self) -> None:
        state = ready_state("活动报名管理工具", ["活动参与者"], "完成活动报名并查看结果", ["查看活动", "填写姓名报名", "查看已经报名的活动"], ["查看活动", "填写姓名", "提交报名", "查看已报名活动"])
        workspace, tools, _, _, plan = self.build_workspace("activity", state)
        self.assertEqual(plan.coreInteractionContract.primaryAction, "填写姓名并报名")
        self.assertIn('"mode": "registration"', tools.read_file("src/generatedConfig.ts"))
        built = run_build(workspace, install=True)
        self.assertTrue(built.success, built.stderr or built.stdout)
        try:
            preview = build_manager.start_preview(-9103, workspace)
            validation = validate_preview_runtime(preview.url)
            self.assertTrue(validation.success, validation.model_dump_json())
        finally:
            build_manager.stop_preview(-9103)

    def test_modify_product_edits_only_relevant_files_then_builds(self) -> None:
        state = ready_state("局部修改测试", ["用户"], "验证局部修改", ["查看记录", "筛选记录", "结果反馈"], ["进入", "筛选", "查看"])
        workspace, tools, agent, _, _ = self.build_workspace("modify", state)
        initial = run_build(workspace, install=True)
        self.assertTrue(initial.success, initial.stderr or initial.stdout)
        app_before = tools.read_file("src/App.tsx")
        changed = agent.modify("把导航栏背景改成黑色")
        self.assertIn("src/App.css", changed)
        self.assertNotIn("src/App.tsx", changed)
        self.assertEqual(app_before, tools.read_file("src/App.tsx"))
        self.assertIn("background:#030406", tools.read_file("src/App.css"))
        rebuilt = run_build(workspace, install=False)
        self.assertTrue(rebuilt.success, rebuilt.stderr)

    def test_workspace_rejects_path_escape(self) -> None:
        tools = WorkspaceTools(self.root / "safe")
        with self.assertRaises(ValueError):
            tools.write_file("../../outside.txt", "forbidden")


if __name__ == "__main__":
    unittest.main()
