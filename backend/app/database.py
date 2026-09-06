import sqlite3
from contextlib import contextmanager
from typing import Iterator

from backend.app.config.settings import DATABASE_PATH


@contextmanager
def database() -> Iterator[sqlite3.Connection]:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> None:
    with database() as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                prompt TEXT NOT NULL DEFAULT '',
                code TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users(email)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_projects_user_updated ON projects(user_id, updated_at DESC)"
        )
        project_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(projects)").fetchall()
        }
        if "analysis" not in project_columns:
            connection.execute("ALTER TABLE projects ADD COLUMN analysis TEXT NOT NULL DEFAULT ''")
        if "prd" not in project_columns:
            connection.execute("ALTER TABLE projects ADD COLUMN prd TEXT NOT NULL DEFAULT ''")
        if "generation_mode" not in project_columns:
            connection.execute(
                "ALTER TABLE projects ADD COLUMN generation_mode TEXT NOT NULL DEFAULT 'local-fallback'"
            )
        if "requirement_history" not in project_columns:
            connection.execute(
                "ALTER TABLE projects ADD COLUMN requirement_history TEXT NOT NULL DEFAULT '[]'"
            )
        if "requirement_state" not in project_columns:
            connection.execute(
                "ALTER TABLE projects ADD COLUMN requirement_state TEXT NOT NULL DEFAULT '{}'"
            )
        if "requirement_status" not in project_columns:
            connection.execute(
                "ALTER TABLE projects ADD COLUMN requirement_status TEXT NOT NULL DEFAULT 'clarifying'"
            )
        if "requirement_round" not in project_columns:
            connection.execute(
                "ALTER TABLE projects ADD COLUMN requirement_round INTEGER NOT NULL DEFAULT 0"
            )
        agentic_columns = {
            "build_state": "TEXT NOT NULL DEFAULT 'DISCOVERY'",
            "build_spec": "TEXT NOT NULL DEFAULT '{}'",
            "implementation_plan": "TEXT NOT NULL DEFAULT '{}'",
            "workspace_path": "TEXT NOT NULL DEFAULT ''",
            "preview_url": "TEXT NOT NULL DEFAULT ''",
            "build_error": "TEXT NOT NULL DEFAULT ''",
            "build_events": "TEXT NOT NULL DEFAULT '[]'",
        }
        for column, definition in agentic_columns.items():
            if column not in project_columns:
                connection.execute(f"ALTER TABLE projects ADD COLUMN {column} {definition}")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS email_verification_codes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL COLLATE NOCASE,
                code_hash TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                created_at INTEGER NOT NULL,
                used_at INTEGER
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_verification_email_created ON email_verification_codes(email, created_at DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS email_deliveries (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL COLLATE NOCASE,
                verification_code_id INTEGER,
                provider_message_id TEXT,
                status TEXT NOT NULL,
                failure_code TEXT NOT NULL DEFAULT '',
                failure_reason TEXT NOT NULL DEFAULT '',
                created_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL,
                FOREIGN KEY (verification_code_id)
                    REFERENCES email_verification_codes(id) ON DELETE SET NULL
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_email_deliveries_message ON email_deliveries(provider_message_id)"
        )
        from backend.app.migrations import migrate
        migrate(connection)
        connection.execute("PRAGMA optimize")
