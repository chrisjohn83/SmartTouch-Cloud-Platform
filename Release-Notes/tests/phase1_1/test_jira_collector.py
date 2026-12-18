from datetime import datetime, timezone
from unittest.mock import Mock

from app.collection.collectors.jira import JiraCollector, parse_jira_issue


def test_jira_issue_preserves_affected_and_fix_versions():
    issue = {
        "id": "10042",
        "key": "SMART-123",
        "fields": {
            "summary": "Device status is delayed",
            "updated": "2026-11-12T09:00:00.000+0530",
            "status": {"name": "Done"},
            "versions": [{"name": "1.1"}],
            "fixVersions": [{"name": "2.0"}],
        },
    }

    record = parse_jira_issue(issue, base_url="https://jira.example/")

    assert record.source_id == "10042"
    assert record.source_url == "https://jira.example/browse/SMART-123"
    assert record.changed_at == datetime(2026, 11, 12, 3, 30, tzinfo=timezone.utc)
    assert record.raw_payload == issue


def test_jira_collector_filters_window_across_pages():
    since = datetime.fromisoformat("2026-11-12T03:30:00+00:00")
    until = datetime.fromisoformat("2026-11-12T04:00:00+00:00")

    def issue(number, updated):
        return {
            "id": str(number),
            "key": f"SMART-{number}",
            "fields": {"summary": f"Issue {number}", "updated": updated},
        }

    first_page = Mock()
    first_page.json.return_value = {
        "issues": [
            issue(1, "2026-11-12T03:29:59.999Z"),
            issue(2, "2026-11-12T09:00:00.000+0530"),
        ],
        "isLast": False,
        "nextPageToken": "page-2",
    }
    last_page = Mock()
    last_page.json.return_value = {
        "issues": [
            issue(3, "2026-11-12T03:59:59.999Z"),
            issue(4, "2026-11-12T04:00:00Z"),
        ],
        "isLast": True,
    }
    session = Mock()
    session.post.side_effect = [first_page, last_page]

    collector = JiraCollector(
        base_url="https://jira.example/",
        project_keys=["SMART"],
        session=session,
    )
    records = list(collector.collect(since=since, until=until))

    assert [record.source_id for record in records] == ["2", "3"]
    first_request, second_request = session.post.call_args_list
    assert first_request.args == ("https://jira.example/rest/api/3/search/jql",)
    assert first_request.kwargs["json"]["jql"] == (
        f'project IN ("SMART") AND updated >= {int(since.timestamp() * 1000)} '
        f"AND updated < {int(until.timestamp() * 1000)} "
        "ORDER BY updated ASC, key ASC"
    )
    assert "nextPageToken" not in first_request.kwargs["json"]
    assert second_request.kwargs["json"]["nextPageToken"] == "page-2"
