"""Tests for release-window database storage."""

from app.database.database import connect, initialize_database


def test_release_window_tables_are_created(tmp_path):
    database_path = tmp_path / "release_notes.db"

    initialize_database(database_path)

    with connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT name
            FROM sqlite_master
            WHERE type = 'table'
            """
        ).fetchall()

    table_names = {row["name"] for row in rows}

    assert {
        "release_windows",
        "collection_run_context",
        "source_collection_runs",
        "raw_item_snapshots",
        "release_items",
    }.issubset(table_names)
