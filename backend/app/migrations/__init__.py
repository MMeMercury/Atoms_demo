"""Versioned, transactional SQLite migrations for the existing application DB."""
import hashlib
from pathlib import Path
import sqlite3


def migrate(connection):
    connection.execute("SAVEPOINT requirement_migration")
    try:
        connection.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, checksum TEXT NOT NULL, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        for path in sorted(Path(__file__).parent.glob("[0-9]*.sql")):
            sql=path.read_text()
            checksum=hashlib.sha256(sql.encode()).hexdigest()
            old=connection.execute("SELECT checksum FROM schema_migrations WHERE version=?",(path.name,)).fetchone()
            if old:
                if old[0] != checksum:
                    raise ValueError("Applied migration checksum changed: " + path.name)
                continue
            statement=""
            for line in sql.splitlines(keepends=True):
                statement+=line
                if sqlite3.complete_statement(statement):
                    connection.execute(statement)
                    statement=""
            if statement.strip():
                raise ValueError("Incomplete migration SQL")
            connection.execute("INSERT INTO schema_migrations(version,checksum) VALUES (?,?)",(path.name,checksum))
        connection.execute("RELEASE requirement_migration")
    except Exception:
        connection.execute("ROLLBACK TO requirement_migration")
        connection.execute("RELEASE requirement_migration")
        raise
