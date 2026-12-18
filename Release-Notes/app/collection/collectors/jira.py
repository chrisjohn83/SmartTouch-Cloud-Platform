"""Jira Cloud collector for release-notes intake."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable
from urllib.parse import urlsplit

import requests

from app.collection.collectors.base import CollectedRecord
from app.collection.windows import CollectionWindow


def _parse_timestamp(value: str) -> datetime:
    timestamp = datetime.fromisoformat(value)
    if timestamp.utcoffset() is None:
        raise ValueError("Jira timestamps must include a timezone.")
    return timestamp.astimezone(timezone.utc)


def parse_jira_issue(
    issue: dict[str, Any], *, base_url: str
) -> CollectedRecord:
    fields = issue["fields"]
    updated_at = _parse_timestamp(fields["updated"])
    created = fields.get("created")

    return CollectedRecord(
        source_id=issue["id"],
        item_type="jira_issue",
        title=fields["summary"],
        changed_at=updated_at,
        raw_payload=issue,
        source_url=f"{base_url.rstrip('/')}/browse/{issue['key']}",
        source_created_at=_parse_timestamp(created) if created else None,
        source_updated_at=updated_at,
    )


class JiraCollector:
    """Collect updated Jira issues using an authenticated session."""

    def __init__(
        self,
        *,
        base_url: str,
        project_keys: list[str],
        session: requests.Session,
        release_note_field: str = "",
    ) -> None:
        if not project_keys:
            raise ValueError("Select at least one Jira project.")

        self.base_url = base_url.rstrip("/")
        self.projects = ", ".join(json.dumps(key) for key in project_keys)
        self.session = session
        self.fields = [
            "summary", "description", "issuetype", "labels", "status",
            "created", "updated", "resolutiondate", "versions", "fixVersions",
        ]
        if release_note_field:
            self.fields.append(release_note_field)

    def collect(
        self, *, since: datetime, until: datetime
    ) -> Iterable[CollectedRecord]:
        window = CollectionWindow(since=since, until=until)
        epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
        millisecond = timedelta(milliseconds=1)
        start_ms = (window.since - epoch) // millisecond
        end_ms = -((epoch - window.until) // millisecond)

        body = {
            "jql": (
                f"project IN ({self.projects}) AND updated >= {start_ms} "
                f"AND updated < {end_ms} ORDER BY updated ASC, key ASC"
            ),
            "fields": self.fields,
            "maxResults": 100,
        }

        seen_tokens: set[str] = set()
        while True:
            response = self.session.post(
                f"{self.base_url}/rest/api/3/search/jql",
                json=body,
                timeout=30,
            )
            response.raise_for_status()
            page = response.json()

            for issue in page["issues"]:
                record = parse_jira_issue(issue, base_url=self.base_url)
                if window.contains(record.changed_at):
                    yield record

            if page.get("isLast") is True:
                return

            token = page.get("nextPageToken")
            if not token:
                if page.get("isLast") is False:
                    raise ValueError("Jira indicated another page without a token.")
                return
            if token in seen_tokens:
                raise ValueError("Jira returned a repeated pagination token.")

            seen_tokens.add(token)
            body = {**body, "nextPageToken": token}


def collect_configured_jira(
    config: dict[str, Any], *, since: datetime, until: datetime
) -> Iterable[CollectedRecord]:
    """Open the Jira session within the source job's failure boundary."""
    values = {}
    for setting, default in (
        ("base_url_env", "ATLASSIAN_BASE_URL"),
        ("email_env", "ATLASSIAN_EMAIL"),
        ("token_env", "ATLASSIAN_API_TOKEN"),
    ):
        variable = config.get(setting, default)
        value = os.environ.get(variable)
        if not value or not value.strip():
            raise ValueError(f"Missing Jira environment variable: {variable}")
        values[setting] = value.strip()

    base_url = values["base_url_env"]
    parsed = urlsplit(base_url)
    if (
        parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
        or parsed.password is not None or parsed.query or parsed.fragment
    ):
        raise ValueError("Jira base URL must be an HTTPS URL without credentials, query, or fragment.")

    project_keys = config.get("project_keys")
    if not isinstance(project_keys, list) or not all(
        isinstance(key, str) and key.strip() for key in project_keys
    ):
        raise ValueError("Jira project_keys must be a list of non-empty strings.")

    with requests.Session() as session:
        session.auth = (values["email_env"], values["token_env"])
        session.headers["Accept"] = "application/json"
        collector = JiraCollector(
            base_url=base_url,
            project_keys=project_keys,
            session=session,
            release_note_field=config.get("release_note_field", ""),
        )
        yield from collector.collect(since=since, until=until)
