"""Tests for release-window repository operations."""

import sqlite3

import pytest

from app.database.database import connect, initialize_database
from app.database.repository import (
    create_release_window,
    get_release_window,
    list_release_windows,
    set_release_status,
)

def test_cannot_add_item_to_frozen_release(tmp_path):
    database_path = tmp_path / "release_notes.db"
    initialize_database(database_path)

    with connect(database_path) as connection:
        release_id = create_release_window(
            connection,
            release_version="2026.11",
            name="November 2026 Release",
            window_start="2026-11-01T00:00:00+00:00",
            window_end="2026-11-20T18:00:00+00:00",
        )
        set_release_status(connection, "2026.11", "open")

        # Seed a valid snapshot so the insert can reach the freeze guard.
        now = "2026-11-20T18:00:00+00:00"
        connection.execute(
            "INSERT INTO sources (name, created_at, updated_at) VALUES (?, ?, ?)",
            ("test-source", now, now),
        )
        run = connection.execute(
            "INSERT INTO collection_runs (started_at, status) VALUES (?, ?)",
            (now, "completed"),
        )
        snapshot = connection.execute(
            """
            INSERT INTO raw_item_snapshots (
                source_name, source_id, item_type, title, raw_json,
                content_hash, first_seen_at, collection_run_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("test-source", "1", "issue", "Example", "{}", "test-hash", now, run.lastrowid),
        )

        membership = connection.execute(
            """
            INSERT INTO release_items (release_id, snapshot_id, included_at)
            VALUES (?, ?, ?)
            """,
            (release_id, snapshot.lastrowid, now),
        )
        membership_id = membership.lastrowid

        set_release_status(connection, "2026.11", "frozen")

        with pytest.raises(sqlite3.IntegrityError, match="Release membership is locked"):
            connection.execute(
                """
                INSERT INTO release_items (release_id, snapshot_id, included_at)
                VALUES (?, ?, ?)
                """,
                (release_id, snapshot.lastrowid, now),
            )

        with pytest.raises(sqlite3.IntegrityError, match="Release membership is locked"):
            connection.execute(
                "UPDATE release_items SET review_status = ? WHERE id = ?",
                ("approved", membership_id),
            )

        with pytest.raises(sqlite3.IntegrityError, match="Release membership is locked"):
            connection.execute(
                "DELETE FROM release_items WHERE id = ?",
                (membership_id,),
            )

        with pytest.raises(sqlite3.IntegrityError, match="Snapshot is immutable"):
            connection.execute(
                "UPDATE raw_item_snapshots SET title = ? WHERE id = ?",
                ("Changed title", snapshot.lastrowid),
            )


def test_frozen_release_cannot_be_reopened(tmp_path):
    database_path = tmp_path / "release_notes.db"
    initialize_database(database_path)

    with connect(database_path) as connection:
        create_release_window(
            connection,
            release_version="2026.11",
            name="November 2026 Release",
            window_start="2026-11-01T00:00:00+00:00",
            window_end="2026-11-20T18:00:00+00:00",
        )

        set_release_status(
            connection,
            release_version="2026.11",
            status="open",
        )

        set_release_status(
            connection,
            release_version="2026.11",
            status="frozen",
        )

        frozen_release = get_release_window(
            connection,
            release_version="2026.11",
        )

        with pytest.raises(
            ValueError,
            match="Cannot transition",
        ):
            set_release_status(
                connection,
                release_version="2026.11",
                status="open",
            )

    assert frozen_release is not None
    assert frozen_release["status"] == "frozen"
    assert frozen_release["frozen_at"] is not None

def test_create_get_and_list_release_windows(tmp_path):
    database_path = tmp_path / "release_notes.db"
    initialize_database(database_path)

    with connect(database_path) as connection:
        release_id = create_release_window(
            connection,
            release_version="2026.11",
            name="November 2026 Release",
            window_start="2026-11-01T00:00:00+00:00",
            window_end="2026-11-20T18:00:00+00:00",
        )

        release = get_release_window(
            connection,
            release_version="2026.11",
        )

        releases = list_release_windows(connection)


    assert release_id > 0
    assert release is not None
    assert release["release_version"] == "2026.11"
    assert release["name"] == "November 2026 Release"
    assert release["status"] == "draft"

    assert len(releases) == 1
    assert releases[0]["release_version"] == "2026.11"
