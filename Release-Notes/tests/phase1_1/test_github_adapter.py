from datetime import datetime

import pytest

from app.collection.collectors import github
from app.collection.collectors.base import CollectedRecord
from app.collection.service import run_collection, run_github_collection
from app.collection.windows import CollectionWindow
from app.database.database import connect, initialize_database
from app.database.repository import create_release_window, get_checkpoint


def test_github_adapter_filters_and_normalizes_records(monkeypatch):
    since = datetime.fromisoformat("2026-11-20T10:00:00+00:00")
    until = datetime.fromisoformat("2026-11-20T11:00:00+00:00")

    at_start = {
        "number": 52,
        "title": "Merged pull request",
        "updated_at": "2026-11-20T10:00:00Z",
    }
    before_start = {
        **at_start,
        "number": 51,
        "updated_at": "2026-11-20T09:59:59Z",
    }
    at_end = {
        **at_start,
        "number": 53,
        "updated_at": "2026-11-20T11:00:00Z",
    }
    known_issue = {
        "number": 61,
        "title": "Known issue",
        "updated_at": "2026-11-20T10:30:00Z",
    }

    def fetch_pull_requests(config, fetch_since):
        assert github.parse_timestamp(fetch_since) < since
        return [at_end, at_start, before_start]

    monkeypatch.setattr(github, "fetch_merged_pull_requests", fetch_pull_requests)
    monkeypatch.setattr(github, "fetch_known_issues", lambda *_: [known_issue])

    records = list(github.GitHubCollector({}).collect(since=since, until=until))

    assert [record.source_id for record in records] == ["pull-request:52", "issue:61"]
    assert [record.item_type for record in records] == ["pull_request", "known_issue"]
    assert records[0].changed_at == since
    assert records[0].raw_payload == at_start
    assert records[1].raw_payload == known_issue
def test_default_collection_uses_github_adapter(monkeypatch, tmp_path):
    database_path = tmp_path / "release_notes.db"
    until = datetime.fromisoformat("2026-11-20T11:00:00+00:00")
    before_end = {
        "number": 61,
        "title": "Known issue inside the window",
        "updated_at": "2026-11-20T10:59:59Z",
    }
    at_end = {
        **before_end,
        "number": 62,
        "updated_at": "2026-11-20T11:00:00Z",
    }

    monkeypatch.setattr(github, "fetch_merged_pull_requests", lambda *_: [])
    monkeypatch.setattr(github, "fetch_known_issues", lambda *_: [before_end, at_end])

    result = run_github_collection(
        configuration={"sources": {"github": {"enabled": True}}},
        database_path=database_path,
        collection_until=until,
    )

    assert result["collected"] == 1
    assert result["new"] == 1

    with connect(database_path) as connection:
        rows = connection.execute(
            "SELECT source_name, source_id, item_type FROM raw_items"
        ).fetchall()
        checkpoint = get_checkpoint(connection, "github")

    assert [tuple(row) for row in rows] == [("github", "issue:61", "known_issue")]
    assert checkpoint is not None
    assert checkpoint["last_successful_sync"] == until.isoformat()


@pytest.mark.parametrize("has_checkpoint", [True, False])
def test_fixed_window_leaves_checkpoint_untouched(
    monkeypatch, tmp_path, has_checkpoint
):
    database_path = tmp_path / "release_notes.db"
    config = {"sources": {"github": {"enabled": True}}}
    since = datetime.fromisoformat("2026-11-10T00:00:00+00:00")
    until = datetime.fromisoformat("2026-11-11T00:00:00+00:00")
    later = datetime.fromisoformat("2026-11-20T00:00:00+00:00")

    monkeypatch.setattr(github, "fetch_merged_pull_requests", lambda *_: [])
    monkeypatch.setattr(github, "fetch_known_issues", lambda *_: [])

    before = None
    if has_checkpoint:
        run_github_collection(
            configuration=config,
            database_path=database_path,
            collection_until=later,
        )
        with connect(database_path) as connection:
            before = get_checkpoint(connection, "github")

        assert before is not None
        assert before["last_successful_sync"] == later.isoformat()

    at_start = {
        "number": 71,
        "title": "Historical known issue",
        "updated_at": since.isoformat(),
    }
    at_end = {**at_start, "number": 72, "updated_at": until.isoformat()}
    monkeypatch.setattr(github, "fetch_known_issues", lambda *_: [at_start, at_end])

    result = run_github_collection(
        configuration=config,
        database_path=database_path,
        fixed_window=CollectionWindow(since=since, until=until),
    )

    assert result["since"] == since.isoformat()
    assert result["until"] == until.isoformat()
    assert result["collected"] == 1

    saved_at = before["last_successful_sync"] if before is not None else None

    with connect(database_path) as connection:
        source_run = connection.execute(
            """
            SELECT status, effective_from, effective_until,
                   previous_checkpoint, resulting_checkpoint, collected_count
            FROM source_collection_runs
            WHERE collection_run_id = ? AND source_name = ?
            """,
            (result["run_id"], "github"),
        ).fetchone()

    assert source_run is not None
    assert source_run["status"] == "completed"
    assert source_run["effective_from"] == since.isoformat()
    assert source_run["effective_until"] == until.isoformat()
    assert source_run["previous_checkpoint"] == saved_at
    assert source_run["resulting_checkpoint"] == saved_at
    assert source_run["collected_count"] == 1



    with connect(database_path) as connection:
        rows = connection.execute("SELECT source_id FROM raw_items").fetchall()
        assert [row["source_id"] for row in rows] == ["issue:71"]
        assert get_checkpoint(connection, "github") == before

    context = connection.execute(
            """
            SELECT mode, requested_from, requested_until, advances_checkpoint
            FROM collection_run_context
            WHERE collection_run_id = ?
            """,
            (result["run_id"],),
    ).fetchone()

    assert context is not None
    assert context["mode"] == "fixed-window"
    assert context["requested_from"] == since.isoformat()
    assert context["requested_until"] == until.isoformat()
    assert context["advances_checkpoint"] == 0


def test_named_release_links_an_existing_snapshot(monkeypatch, tmp_path):
    database_path = tmp_path / "release_notes.db"
    initialize_database(database_path)
    since = datetime.fromisoformat("2026-11-10T00:00:00+00:00")
    until = datetime.fromisoformat("2026-11-11T00:00:00+00:00")
    issue = {"number": 71, "title": "Known issue", "updated_at": since.isoformat()}

    monkeypatch.setattr(github, "fetch_merged_pull_requests", lambda *_: [])
    monkeypatch.setattr(github, "fetch_known_issues", lambda *_: [issue])
    arguments = {
        "configuration": {"sources": {"github": {"enabled": True}}},
        "database_path": database_path,
    }

    with connect(database_path) as connection:
        release_id = create_release_window(
            connection,
            "1.2.3",
            "November release",
            since.isoformat(),
            until.isoformat(),
            status="open",
        )

    first_run = run_github_collection(
        **arguments, fixed_window=CollectionWindow(since=since, until=until)
    )
    named_run = run_github_collection(**arguments, release_version="1.2.3")
    run_github_collection(**arguments, release_version="1.2.3")

    assert named_run["unchanged"] == 1

    with connect(database_path) as connection:
        context = connection.execute(
            """
            SELECT release_id, requested_from, requested_until
            FROM collection_run_context WHERE collection_run_id = ?
            """,
            (named_run["run_id"],),
        ).fetchone()
        members = connection.execute(
            """
            SELECT release_items.release_id, raw_item_snapshots.source_id,
                   raw_item_snapshots.collection_run_id
            FROM release_items
            JOIN raw_item_snapshots ON raw_item_snapshots.id = release_items.snapshot_id
            """
        ).fetchall()
        assert get_checkpoint(connection, "github") is None

    assert tuple(context) == (release_id, since.isoformat(), until.isoformat())
    assert [tuple(row) for row in members] == [
        (release_id, "issue:71", first_run["run_id"]),
    ]


def test_multi_source_run_keeps_success_when_another_source_fails(tmp_path):
    database_path = tmp_path / "release_notes.db"
    until = datetime.fromisoformat("2026-11-11T00:00:00+00:00")

    class FakeCollector:
        def __init__(self, *, fail=False):
            self.fail = fail

        def collect(self, *, since, until):
            yield CollectedRecord("1", "change", "Valid record", since, {"id": 1})
            if self.fail:
                yield CollectedRecord(
                    "2", "change", "Invalid payload", since, {"value": object()}
                )

    result = run_collection(
        {"first": FakeCollector(), "second": FakeCollector(fail=True)},
        configuration={
            "sources": {"first": {"enabled": True}, "second": {"enabled": True}}
        },
        database_path=database_path,
        collection_until=until,
    )

    assert result["status"] == "partial"
    assert result["collected"] == 1

    with connect(database_path) as connection:
        run = connection.execute(
            "SELECT status FROM collection_runs WHERE id = ?", (result["run_id"],)
        ).fetchone()
        source_runs = connection.execute(
            """
            SELECT source_name, status FROM source_collection_runs
            WHERE collection_run_id = ? ORDER BY source_name
            """,
            (result["run_id"],),
        ).fetchall()
        snapshots = connection.execute(
            "SELECT source_name FROM raw_item_snapshots"
        ).fetchall()
        assert run["status"] == "partial"
        assert [tuple(row) for row in source_runs] == [
            ("first", "completed"),
            ("second", "failed"),
        ]
        assert [row["source_name"] for row in snapshots] == ["first"]
        assert get_checkpoint(connection, "first")["last_successful_sync"] == (
            until.isoformat()
        )
        assert get_checkpoint(connection, "second") is None
