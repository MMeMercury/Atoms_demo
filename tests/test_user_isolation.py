import unittest
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import database as database_module


class UserIsolationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.test_data_directory = Path(__file__).parent / ".tmp"
        cls.test_data_directory.mkdir(exist_ok=True)
        database_module.DATABASE_PATH = cls.test_data_directory / "isolation.db"
        database_module.initialize_database()
        from backend.app.agents import agentic_generation
        cls.agentic_generation = agentic_generation
        cls.original_generated_root = agentic_generation.GENERATED_ROOT
        agentic_generation.GENERATED_ROOT = cls.test_data_directory / "generated"

        from backend.app.main import app

        cls.client_a = TestClient(app)
        cls.client_b = TestClient(app)
        cls._register(cls.client_a, "alice@example.test", "Alice")
        cls._register(cls.client_b, "bob@example.test", "Bob")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client_a.close()
        cls.client_b.close()
        for suffix in ("", "-wal", "-shm"):
            path = Path(f"{database_module.DATABASE_PATH}{suffix}")
            if path.exists():
                path.unlink()
        shutil.rmtree(cls.test_data_directory / "generated", ignore_errors=True)
        cls.agentic_generation.GENERATED_ROOT = cls.original_generated_root
        cls.test_data_directory.rmdir()

    @staticmethod
    def _register(client: TestClient, email: str, name: str) -> None:
        response = client.post(
            "/api/auth/register",
            json={"email": email, "name": name, "password": "StrongPass123!"},
        )
        if response.status_code != 201:
            raise AssertionError(response.text)

    def test_projects_are_isolated_by_authenticated_user_id(self) -> None:
        created = self.client_a.post(
            "/api/projects",
            json={"title": "Alice only", "prompt": "private", "code": "<p>A</p>"},
        )
        self.assertEqual(created.status_code, 201)
        project_id = created.json()["project"]["id"]

        alice_projects = self.client_a.get("/api/projects")
        bob_projects = self.client_b.get("/api/projects")
        self.assertEqual(len(alice_projects.json()["projects"]), 1)
        self.assertEqual(bob_projects.json()["projects"], [])

        update_attempt = self.client_b.put(
            f"/api/projects/{project_id}",
            json={"title": "Hijacked", "prompt": "private", "code": "<p>B</p>"},
        )
        delete_attempt = self.client_b.delete(f"/api/projects/{project_id}")
        self.assertEqual(update_attempt.status_code, 404)
        self.assertEqual(delete_attempt.status_code, 404)

        remaining = self.client_a.get("/api/projects").json()["projects"]
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["title"], "Alice only")

    def test_generated_dist_preview_is_same_origin_and_user_isolated(self) -> None:
        created = self.client_a.post(
            "/api/projects",
            json={"title": "Generated preview", "prompt": "preview", "code": ""},
        )
        self.assertEqual(created.status_code, 201, created.text)
        project_id = created.json()["project"]["id"]
        user = self.client_a.get("/api/auth/me").json()["user"]
        workspace = self.agentic_generation.build_manager.workspace_for(user["id"], project_id)
        dist = workspace / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text('<div id="root">deployed preview</div><script type="module" src="./assets/app.js"></script>', encoding="utf-8")
        (dist / "assets" / "app.js").write_text("document.body.dataset.ready='true'", encoding="utf-8")

        index = self.client_a.get(f"/generated-preview/{project_id}/")
        asset = self.client_a.get(f"/generated-preview/{project_id}/assets/app.js")
        denied = self.client_b.get(f"/generated-preview/{project_id}/")
        self.assertEqual(index.status_code, 200, index.text)
        self.assertIn("deployed preview", index.text)
        self.assertEqual(asset.status_code, 200, asset.text)
        self.assertIn("dataset.ready", asset.text)
        self.assertEqual(denied.status_code, 404)
        self.assertEqual(self.client_a.delete(f"/api/projects/{project_id}").status_code, 200)
        shutil.rmtree(workspace, ignore_errors=True)

    def test_three_agent_pipeline_generates_runnable_interactive_demo(self) -> None:
        prompt = "创建一个可以添加、完成和删除学习目标的管理应用"
        history = [{"role": "user", "content": prompt}]
        analyzed = self.client_a.post(
            "/api/generation/analyze",
            json={"prompt": prompt, "history": history, "round_number": 1},
        )
        self.assertEqual(analyzed.status_code, 200)
        first_result = analyzed.json()
        analysis = first_result["analysis"]
        self.assertLessEqual(len(first_result["questions"]), 3)
        self.assertGreater(len(first_result["questions"]), 0)
        self.assertFalse(first_result["ready_for_document"])
        self.assertTrue(first_result["state"]["explicit_facts"])
        self.assertTrue(first_result["state"]["candidate_modules"])
        self.assertIn("AI假设", analysis)
        self.assertNotIn("###", analysis)

        answer = "用户是高校学生；需要前端、后端、SQLite 和登录；目标是每周复盘完成率。"
        history.extend([
            {"role": "assistant", "content": analysis},
            {"role": "user", "content": answer},
        ])
        second = self.client_a.post(
            "/api/generation/analyze",
            json={
                "prompt": answer,
                "history": history,
                "previous_state": first_result["state"],
                "round_number": 2,
            },
        )
        self.assertEqual(second.status_code, 200)
        second_result = second.json()
        self.assertLessEqual(len(second_result["questions"]), 3)
        first_questions = {item["question"] for item in first_result["questions"]}
        second_questions = {item["question"] for item in second_result["questions"]}
        self.assertTrue(first_questions.isdisjoint(second_questions))

        documented = self.client_a.post(
            "/api/generation/prd",
            json={
                "prompt": prompt,
                "analysis": second_result["analysis"],
                "requirement_state": second_result["state"],
                "history": history,
                "previous_state": second_result["state"],
                "round_number": 2,
            },
        )
        self.assertEqual(documented.status_code, 200)
        prd = documented.json()["prd"]
        self.assertIn("技术方案", prd)
        self.assertIn("后端：", prd)
        self.assertIn("数据：", prd)
        self.assertIn("异常与边界", prd)
        self.assertIn("Given", prd)
        self.assertIn("When", prd)
        self.assertIn("Then", prd)
        self.assertIn("质量评审", prd)
        self.assertNotIn("**", prd)

        built = self.client_a.post(
            "/api/generation/build", json={"prompt": prompt, "prd": prd}
        )
        self.assertEqual(built.status_code, 200)
        code = built.json()["code"]
        self.assertIn("<!doctype html>", code.lower())
        self.assertIn("<script>", code.lower())
        self.assertIn("addEventListener", code)

        saved = self.client_a.post(
            "/api/projects",
            json={
                "title": "学习目标",
                "prompt": prompt,
                "code": code,
                "analysis": analysis,
                "prd": prd,
                "generation_mode": built.json()["mode"],
                "requirement_history": "[]",
                "requirement_state": "{}",
                "requirement_status": "built",
                "requirement_round": 2,
            },
        )
        self.assertEqual(saved.status_code, 201)
        self.assertEqual(saved.json()["project"]["analysis"], analysis)
        self.assertEqual(saved.json()["project"]["prd"], prd)
        self.assertEqual(saved.json()["project"]["requirement_status"], "built")
        self.assertEqual(saved.json()["project"]["requirement_round"], 2)

    def test_product_discovery_extracts_user_facts_before_technical_design(self) -> None:
        prompt = "给独立咖啡店主使用的新品发布页，包含品牌故事和新品菜单，目标是收集到店预约意向"
        result = self.client_b.post(
            "/api/generation/analyze",
            json={
                "prompt": prompt,
                "history": [{"role": "user", "content": prompt}],
                "round_number": 1,
            },
        )
        self.assertEqual(result.status_code, 200)
        payload = result.json()
        state = payload["state"]
        self.assertIn("target_users：独立咖啡店主", state["explicit_facts"])
        self.assertIn("product_type：新品发布页", state["explicit_facts"])
        self.assertIn("独立咖啡店主", state["target_users"])
        self.assertTrue(any(item["source"] == "用户明确" for item in state["candidate_modules"]))
        question_text = " ".join(item["question"] for item in payload["questions"])
        self.assertNotIn("数据库", question_text)
        self.assertNotIn("后端", question_text)
        self.assertNotIn("认证", question_text)

        documented = self.client_b.post(
            "/api/generation/prd",
            json={
                "prompt": prompt,
                "analysis": payload["analysis"],
                "requirement_state": state,
                "history": [{"role": "user", "content": prompt}],
                "previous_state": state,
                "round_number": 1,
            },
        )
        self.assertEqual(documented.status_code, 200)
        prd = documented.json()["prd"]
        self.assertIn("后端：V0.1 暂不引入", prd)
        self.assertIn("身份与权限：V0.1 不引入登录", prd)
        self.assertIn("V0.1范围", prd)

    def test_global_intent_routes_without_starting_build(self):
        for prompt,intent,workflow in [("设计一个课程管理工具","REQUIREMENT","REQUIREMENT_DISCOVERY"),("修复页面白屏","CODING","CODING_WORKSPACE"),("改一下","UNKNOWN","CLARIFICATION")]:
            response=self.client_a.post("/api/intent/route",json={"prompt":prompt})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json()["primary_intent"],intent)
            self.assertEqual(response.json()["workflow"],workflow)
        chosen=self.client_a.post("/api/intent/route",json={"prompt":"改一下","selected_intent":"CODING"})
        self.assertEqual(chosen.json()["primary_intent"],"CODING")

    def test_global_intent_requires_auth_and_project_ownership(self):
        with TestClient(self.client_a.app) as anonymous:
            self.assertEqual(anonymous.post("/api/intent/route",json={"prompt":"写代码"}).status_code,401)
        created=self.client_a.post("/api/projects",json={"title":"Router test","prompt":"任务工具"})
        self.assertEqual(created.status_code,201)
        project_id=created.json()["project"]["id"]
        self.addCleanup(lambda: self.client_a.delete(f"/api/projects/{project_id}"))
        denied=self.client_b.post("/api/intent/route",json={"prompt":"改一下","project_id":project_id})
        self.assertEqual(denied.status_code,404)
        with database_module.database() as connection:
            connection.execute("UPDATE projects SET build_state='PREVIEW_READY', workspace_path='test-only' WHERE id=?",(project_id,))
        routed=self.client_a.post("/api/intent/route",json={"prompt":"把背景换成蓝色","project_id":project_id})
        self.assertEqual(routed.json()["primary_intent"],"CODING")
        with database_module.database() as connection:
            self.assertEqual(connection.execute("SELECT build_state FROM projects WHERE id=?",(project_id,)).fetchone()[0],"PREVIEW_READY")
        invalid=self.client_a.post("/api/intent/route",json={"prompt":"   "})
        self.assertEqual(invalid.status_code,422)

    def test_fact_parser_is_separate_and_programmatically_validated(self) -> None:
        prompt = "给运营人员使用的活动页，包含活动说明和报名入口"
        extracted = self.client_a.post(
            "/api/generation/extract",
            json={"prompt": prompt, "previous_extraction": {}},
        )
        self.assertEqual(extracted.status_code, 200)
        extraction = extracted.json()["extraction"]
        self.assertTrue(extraction["validation"]["passed"])
        self.assertNotIn("candidate_modules", extraction)
        self.assertNotIn("assumptions", extraction)
        for fact in extraction["validated_facts"]:
            self.assertIn(fact["evidence"], prompt)

        proposed = self.client_a.post(
            "/api/generation/propose",
            json={"extraction": extraction, "previous_state": {}, "round_number": 1},
        )
        self.assertEqual(proposed.status_code, 200)
        self.assertTrue(proposed.json()["state"]["candidate_modules"])

        invalid = dict(extraction)
        invalid["validated_facts"] = [
            {"field": "target_users", "value": "虚构用户", "evidence": "原文中不存在"}
        ]
        rejected = self.client_a.post(
            "/api/generation/propose",
            json={"extraction": invalid, "previous_state": {}, "round_number": 1},
        )
        self.assertEqual(rejected.status_code, 422)

    def test_email_code_login_auto_registers_and_restores_jwt_session(self) -> None:
        email = "otp-user@example.test"
        requested = self.client_b.post("/api/auth/email-code", json={"email": email})
        self.assertEqual(requested.status_code, 200)
        self.assertIn("dev_code", requested.json())

        verified = self.client_b.post(
            "/api/auth/email-code/verify",
            json={"email": email, "code": requested.json()["dev_code"]},
        )
        self.assertEqual(verified.status_code, 200)
        self.assertTrue(verified.json()["is_new_user"])

        restored = self.client_b.get("/api/auth/me")
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(restored.json()["user"]["email"], email)


if __name__ == "__main__":
    unittest.main()
