"""SQLite database setup for Phase 1 collection."""

from __future__ import annotations

import sqlite3
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_DATABASE_PATH = PROJECT_ROOT / "data" / "release_notes.db"

MIGRATIONS_PATH = (
    PROJECT_ROOT
    / "app"
    / "database"
    / "migrations"
)


def connect(database_path: Path = DEFAULT_DATABASE_PATH) -> sqlite3.Connection:
    """Open the database and enable SQLite foreign-key validation."""

    database_path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    return connection


def initialize_database(
    database_path: Path = DEFAULT_DATABASE_PATH,
    migrations_path: Path = MIGRATIONS_PATH,
) -> Path:
    """Apply database migrations in filename order."""

    if not migrations_path.exists():
        raise FileNotFoundError(
            f"Migrations directory not found: {migrations_path}"
        )

    migration_files = sorted(migrations_path.glob("*.sql"))

    if not migration_files:
        raise FileNotFoundError(
            f"No migration files found in: {migrations_path}"
        )

    with connect(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        applied_versions = {
            row["version"]
            for row in connection.execute(
                "SELECT version FROM schema_migrations"
            )
        }

        for migration_file in migration_files:
            version = migration_file.name

            if version in applied_versions:
                continue

            schema = migration_file.read_text(encoding="utf-8")
            connection.executescript(schema)
            connection.execute(
                """
                INSERT INTO schema_migrations (version)
                VALUES (?)
                """,
                (version,),
            )

        connection.commit()

    return database_path



if __name__ == "__main__":
    created_path = initialize_database()
    print(f"Database initialized: {created_path}")
