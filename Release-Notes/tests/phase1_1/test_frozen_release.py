"""Verify snapshot isolation across named release collections."""

from contextlib import closing

import pytest

from app.collection.collectors import github
from app.collection.service import run_github_collection
from app.database.database import connect, initialize_database
from app.database.repository import (
    create_release_window,
    get_release_window,
    set_release_status,
)


def test_later_collection_preserves_frozen_release_snapshot(monkeypatch, tmp_path):
    database_path = tmp_path / "release_notes.db"
    initialize_database(database_path)
    arguments = {
        "configuration": {"sources": {"github": {"enabled": True}}},
        "database_path": database_path,
    }
    with closing(connect(database_path)) as connection:
        for version in ("2026.11", "2026.12"):
            create_release_window(
                connection,
                release_version=version,
                name=f"Release {version}",
                window_start="2026-11-10T00:00:00+00:00",
                window_end="2026-11-12T00:00:00+00:00",
                status="open",
            )

    issue = {
        "number": 71,
        "title": "Original known issue",
        "updated_at": "2026-11-10T01:00:00Z",
    }
    monkeypatch.setattr(github, "fetch_merged_pull_requests", lambda *_: [])
    monkeypatch.setattr(github, "fetch_known_issues", lambda *_: [issue.copy()])
    first = run_github_collection(**arguments, release_version="2026.11")

    with closing(connect(database_path)) as connection:
        set_release_status(connection, "2026.11", "frozen")

    issue.update(title="Revised known issue", updated_at="2026-11-11T01:00:00Z")
    later = run_github_collection(**arguments, release_version="2026.12")
    assert later["updated"] == 1

    with pytest.raises(ValueError, match="Release membership is locked: 2026.11"):
        run_github_collection(**arguments, release_version="2026.11")

    with closing(connect(database_path)) as connection:
        frozen = get_release_window(connection, "2026.11")
        assert frozen["status"] == "frozen"
        assert frozen["run_count"] == frozen["item_count"] == 1

        membership = connection.execute(
            """
            SELECT release.release_version, snapshot.source_id, snapshot.title,
                   snapshot.collection_run_id
            FROM release_items AS item
            JOIN release_windows AS release ON release.id = item.release_id
            JOIN raw_item_snapshots AS snapshot ON snapshot.id = item.snapshot_id
            ORDER BY release.release_version
            """
        ).fetchall()
        current_title = connection.execute(
            "SELECT title FROM raw_items WHERE source_name = ? AND source_id = ?",
            ("github", "issue:71"),
        ).fetchone()["title"]

    assert current_title == "Revised known issue"
    assert [tuple(row) for row in membership] == [
        ("2026.11", "issue:71", "Original known issue", first["run_id"]),
        ("2026.12", "issue:71", "Revised known issue", later["run_id"]),
    ]
