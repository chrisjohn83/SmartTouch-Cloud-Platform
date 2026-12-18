import json
from contextlib import closing
from unittest.mock import Mock

import pytest

from app.collection.collectors import github, jira
from app.database.database import connect, initialize_database
from app.database.repository import create_release_window, get_checkpoint
from relnotes.__main__ import main


@pytest.mark.parametrize("has_token", [True, False])
def test_named_release_collects_configured_sources(tmp_path, monkeypatch, capsys, has_token):
    database = tmp_path / "release_notes.db"
    initialize_database(database)
    with closing(connect(database)) as connection:
        create_release_window(
            connection, "1.1", "SmartTouch 1.1",
            "2026-11-12T03:30:00Z", "2026-11-12T04:00:00Z", status="open",
        )

    config = tmp_path / "sources.yaml"
    config.write_text(
        json.dumps({
            "database": {"type": "sqlite"},
            "sources": {
                "github": {"enabled": True},
                "jira": {
                    "enabled": True,
                    "project_keys": ["SMART"],
                    "release_note_field": "customfield_10050",
                },
            },
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("ATLASSIAN_BASE_URL", "https://example.atlassian.net")
    monkeypatch.setenv("ATLASSIAN_EMAIL", "jira-user@example.test")
    monkeypatch.delenv("ATLASSIAN_API_TOKEN", raising=False)
    if has_token:
        monkeypatch.setenv("ATLASSIAN_API_TOKEN", "test-token")

    stamp = "2026-11-12T03:45:00Z"
    monkeypatch.setattr(
        github, "fetch_merged_pull_requests",
        lambda *_: [{"number": 4, "title": "SMART-123", "updated_at": stamp}],
    )
    monkeypatch.setattr(github, "fetch_known_issues", lambda *_: [])
    issue = {
        "id": "10042",
        "key": "SMART-123",
        "fields": {
            "summary": "Device status is delayed",
            "updated": stamp,
            "versions": [{"name": "1.1"}],
            "fixVersions": [{"name": "2.0"}],
        },
    }
    response = Mock()
    response.json.return_value = {"issues": [issue], "isLast": True}
    post = Mock(return_value=response)

    def fake_post(session, url, **kwargs):
        assert session.auth == ("jira-user@example.test", "test-token")
        assert url == "https://example.atlassian.net/rest/api/3/search/jql"
        assert "customfield_10050" in kwargs["json"]["fields"]
        return post()

    monkeypatch.setattr(jira.requests.Session, "post", fake_post)

    exit_code = main([
        "collect", "--release", "1.1", "--database", str(database),
        "--source-config", str(config),
    ])
    result = json.loads(capsys.readouterr().out)

    assert result["status"] == ("completed" if has_token else "partial")
    assert exit_code == (0 if has_token else 1)
    assert result["collected"] == (2 if has_token else 1)
    assert post.call_count == int(has_token)

    with closing(connect(database)) as connection:
        members = connection.execute(
            """
            SELECT source_name, raw_json
            FROM raw_item_snapshots
            JOIN release_items ON release_items.snapshot_id = raw_item_snapshots.id
            ORDER BY source_name
            """
        ).fetchall()
        assert members[0]["source_name"] == "github"
        assert get_checkpoint(connection, "github") is None
        assert get_checkpoint(connection, "jira") is None
        assert len(members) == (2 if has_token else 1)
        if has_token:
            assert members[1]["source_name"] == "jira"
            assert json.loads(members[1]["raw_json"]) == issue
        else:
            assert "ATLASSIAN_API_TOKEN" in result["sources"]["jira"]["error"]
