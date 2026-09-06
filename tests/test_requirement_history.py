import json
import sqlite3
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from backend.app.migrations import migrate
from backend.app.requirements.history_store import HistoryStore
from backend.app.database import initialize_database, database


class RequirementHistoryTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.db.row_factory=sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("CREATE TABLE projects(id INTEGER PRIMARY KEY,user_id INTEGER NOT NULL,title TEXT); INSERT INTO projects VALUES (1,10,'Original'),(2,20,'Other');")
        migrate(self.db)
        self.store=HistoryStore(self.db,10)
        self.conversation=self.store.create_conversation(1)

    def tearDown(self):
        self.db.close()

    def turn(self,key="one",revision=0,act="ADD",before=None,text="支持添加任务",value="添加任务",scope="V0",explicitness="EXPLICIT",field="explicit_feature",patches=True):
        unit=dict(type="FEATURE",source_span=dict(text=text,start=0,end=len(text)),normalized_value=value,polarity="POSITIVE",priority="UNSPECIFIED",scope=scope,explicitness=explicitness)
        return self.store.save_turn(1,self.conversation,key,revision,dict(source_text=text,units=[unit]),[dict(unit_index=0,field_key=field,normalized_value=value,confidence=.95)], [dict(act=act,mapping_index=0,before_fact_id=before)] if patches else [])

    def fact_id(self):
        return self.store.current(1)[0]["id"]

    def test_complete_trace(self):
        snapshot=self.turn()
        fact=self.store.current(1)[0]
        trace=self.store.trace(1,fact["id"])
        self.assertEqual(trace["source_text"],"支持添加任务")
        self.assertEqual(trace["utterance_id"],snapshot["utterance_id"])
        self.assertEqual(json.loads(trace["unit_json"])["normalized_value"],"添加任务")
        changes=self.store.changes(1,snapshot["utterance_id"])
        self.assertEqual(changes[0]["after_fact_id"],fact["id"])
        self.assertEqual(json.loads(snapshot["state_json"])["facts"][0]["id"],fact["id"])

    def test_modify_append_only_history(self):
        first=self.turn();old=self.fact_id()
        self.turn("two",1,"MODIFY",old,"把添加任务改为创建课程任务","创建课程任务")
        self.assertEqual(self.store.current(1)[0]["normalized_value"],"创建课程任务")
        self.assertEqual(self.store.superseded(1)[0]["id"],old)
        self.assertEqual(self.store.snapshot(1,1),first)
        self.assertEqual(self.store.trace(1,old)["source_text"],"支持添加任务")

    def test_remove_is_tombstone(self):
        self.turn();old=self.fact_id()
        second=self.turn("two",1,"REMOVE",old,"删除添加任务需求")
        self.assertEqual(self.store.current(1),[])
        self.assertEqual(self.store.superseded(1)[0]["id"],old)
        self.assertEqual(json.loads(second["state_json"])["heads"][0]["disposition"],"REMOVED")

    def test_defer_retains_future(self):
        self.turn();old=self.fact_id()
        self.turn("two",1,"DEFER",old,"添加任务以后再做",scope="FUTURE")
        self.assertEqual(self.store.current(1)[0]["scope"],"FUTURE")
        self.assertEqual(len(self.store.superseded(1)),1)

    def test_tentative_is_not_current_until_confirmed(self):
        first=self.turn(explicitness="TENTATIVE")
        self.assertEqual(self.store.current(1),[])
        old=json.loads(first["state_json"])["heads"][0]["id"]
        self.turn("two",1,"CONFIRM",old,"确认添加任务")
        self.assertEqual(len(self.store.current(1)),1)

    def test_unmapped_retained_without_state_fact(self):
        snapshot=self.turn(text="像那种感觉",value="像那种感觉",field="UNMAPPED",patches=False)
        self.assertEqual(self.store.current(1),[])
        self.assertEqual(len(json.loads(snapshot["state_json"])["unmapped"]),1)

    def test_invalid_patch_rolls_back_entire_turn(self):
        with self.assertRaises(ValueError):
            self.turn(act="MODIFY",before="missing")
        for table in ["utterances","semantic_units","requirement_mappings","requirement_facts","requirement_patches","requirement_snapshots"]:
            self.assertEqual(self.db.execute("SELECT count(*) FROM "+table).fetchone()[0],0)

    def test_retry_idempotence_and_content_conflict(self):
        first=self.turn()
        self.assertEqual(self.turn(),first)
        with self.assertRaises(ValueError):
            self.turn(value="other")
        self.assertEqual(self.db.execute("SELECT count(*) FROM utterances").fetchone()[0],1)

    def test_stale_revision_rejected(self):
        self.turn()
        with self.assertRaises(ValueError):
            self.turn("two",0)

    def test_superseded_target_cannot_be_modified_twice(self):
        self.turn();old=self.fact_id()
        self.turn("two",1,"MODIFY",old)
        with self.assertRaises(ValueError):
            self.turn("three",2,"MODIFY",old)

    def test_direct_sql_cannot_overwrite_or_delete_history(self):
        self.turn()
        for table in ["utterances","semantic_units","requirement_mappings","requirement_facts","requirement_patches","requirement_snapshots"]:
            for sql in ["UPDATE "+table+" SET id=id", "DELETE FROM "+table]:
                with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                    self.db.execute(sql)

    def test_owner_isolation(self):
        self.turn()
        other=HistoryStore(self.db,20)
        for call in [lambda:other.current(1),lambda:other.snapshot(1),lambda:other.superseded(1),lambda:other.changes(1,"x"),lambda:other.trace(1,"x"),lambda:other.create_conversation(1)]:
            with self.assertRaises(PermissionError): call()

    def test_foreign_conversation_rejected(self):
        other=HistoryStore(self.db,20)
        self.conversation=other.create_conversation(2)
        with self.assertRaises(sqlite3.IntegrityError): self.turn()
        self.assertEqual(self.db.execute("SELECT count(*) FROM utterances").fetchone()[0],0)

    def test_migration_repeatable_and_indexed(self):
        migrate(self.db)
        self.assertEqual(self.db.execute("SELECT count(*) FROM schema_migrations").fetchone()[0],1)
        indexes={row["name"] for row in self.db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        self.assertTrue({"idx_facts_project","idx_facts_utterance","idx_patches_project_turn","idx_mappings_unit"}<=indexes)
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_initialize_existing_application_database(self):
        with tempfile.TemporaryDirectory() as folder, patch("backend.app.database.DATABASE_PATH",Path(folder)/"test.db"):
            initialize_database()
            with database() as connection:
                connection.execute("INSERT INTO users(id,name,email,password_hash) VALUES (1,'Test','test@example.test','unused')")
                connection.execute("INSERT INTO projects(id,user_id,title,requirement_state) VALUES (1,1,'Existing','{\"old\":true}')")
            initialize_database()
            with database() as connection:
                self.assertEqual(connection.execute("SELECT requirement_state FROM projects WHERE id=1").fetchone()[0],'{"old":true}')
                self.assertEqual(connection.execute("SELECT count(*) FROM schema_migrations").fetchone()[0],1)

    def test_foreign_fact_cannot_be_superseded(self):
        self.turn();old=self.fact_id()
        other=HistoryStore(self.db,20)
        convo=other.create_conversation(2)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO requirement_facts(id,project_id,utterance_id,mapping_id,supersedes_id,disposition,scope,explicitness,priority,polarity) SELECT 'bad',2,utterance_id,mapping_id,?,'ACTIVE','V0','EXPLICIT','P0','POSITIVE' FROM requirement_facts WHERE id=?",(old,old))

    def test_partial_patch_failure_rolls_back_facts(self):
        text="添加任务"
        unit=dict(type="FEATURE",source_span=dict(text=text,start=0,end=len(text)),normalized_value=text,polarity="POSITIVE",priority="P0",scope="V0",explicitness="EXPLICIT")
        with self.assertRaises(ValueError):
            self.store.save_turn(1,self.conversation,"duplicate",0,dict(source_text=text,units=[unit]),[dict(unit_index=0,field_key="explicit_feature",normalized_value=text,confidence=.95)],[dict(act="ADD",mapping_index=0),dict(act="ADD",mapping_index=0)])
        self.assertEqual(self.db.execute("SELECT count(*) FROM requirement_facts").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM utterances").fetchone()[0],0)

    def test_migration_checksum_drift_rejected(self):
        self.db.execute("UPDATE schema_migrations SET checksum='changed'")
        with self.assertRaises(ValueError):
            migrate(self.db)

    def test_failed_migration_is_atomic(self):
        connection=sqlite3.connect(":memory:")
        try:
            with tempfile.TemporaryDirectory() as folder:
                sql=Path(folder)/"999_bad.sql"
                sql.write_text("CREATE TABLE partial(id INTEGER);\nINVALID SQL;\n")
                with patch("backend.app.migrations.Path.glob",return_value=[sql]), self.assertRaises(sqlite3.OperationalError):
                    migrate(connection)
                self.assertIsNone(connection.execute("SELECT name FROM sqlite_master WHERE name='partial'").fetchone())
                self.assertIsNone(connection.execute("SELECT name FROM sqlite_master WHERE name='schema_migrations'").fetchone())
        finally:
            connection.close()
