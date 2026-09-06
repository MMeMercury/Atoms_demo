"""Initialize legacy tables and apply versioned migrations.

python -m backend.app.migrations --database /path/to/atoms.db
Without --database, the application's configured DATABASE_PATH is used.
"""
import argparse
from pathlib import Path
from backend.app import database as database_module


def main():
    parser=argparse.ArgumentParser(description="Initialize Atoms database and apply migrations")
    parser.add_argument("--database",type=Path)
    args=parser.parse_args()
    if args.database:
        database_module.DATABASE_PATH=args.database.expanduser().resolve()
    database_module.initialize_database()
    with database_module.database() as connection:
        versions=[row[0] for row in connection.execute("SELECT version FROM schema_migrations ORDER BY version")]
    print("Applied migrations: " + ", ".join(versions))


if __name__=="__main__":
    main()
