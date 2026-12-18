"""Phase 1 collection-service orchestration."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from sqlite3 import Connection
from typing import Any, Callable, Iterable

from app.collection.collectors.base import CollectedRecord, Collector
from app.collection.collectors.github import (
    GitHubCollector,
    fetch_known_issues,
    fetch_merged_pull_requests,
)

from app.collection.collectors.jira import collect_configured_jira
from app.collection.windows import CollectionWindow, resolve_incremental_window
from app.configuration import enabled_sources, load_configuration
from app.database.database import (
    DEFAULT_DATABASE_PATH,
    connect,
    initialize_database,
)
from app.database.repository import (
    finish_collection_run,
    get_checkpoint,
    get_release_window,
    record_source_collection_result,
    register_source,
    start_collection_run,
    store_raw_item,
    update_checkpoint,
)


FetchFunction = Callable[
    [dict[str, Any], str],
    list[dict[str, Any]],
]


def calculate_collection_start(
    configuration: dict[str, Any],
    checkpoint: dict[str, Any] | None,
    collection_until: datetime,
) -> str:
    """Return the start of the shared incremental window."""

    settings = configuration.get("collection", {})
    saved_at = checkpoint.get("last_successful_sync") if checkpoint else None

    window = resolve_incremental_window(
        until=collection_until,
        checkpoint=datetime.fromisoformat(saved_at) if saved_at else None,
        lookback=timedelta(days=settings.get("default_lookback_days", 30)),
        overlap=timedelta(minutes=settings.get("overlap_minutes", 10)),
    )
    return window.since.isoformat()


def store_github_records(
    connection,
    run_id: int,
    pull_requests: list[dict[str, Any]],
    known_issues: list[dict[str, Any]],
) -> Counter:
    """Store GitHub records and count their change statuses."""

    counts: Counter = Counter()

    for pull_request in pull_requests:
        status = store_raw_item(
            connection,
            run_id=run_id,
            source_name="github",
            source_id=f"pull-request:{pull_request['number']}",
            item_type="pull_request",
            title=pull_request["title"],
            raw_payload=pull_request,
            source_url=pull_request.get("html_url"),
            source_created_at=pull_request.get("created_at"),
            source_updated_at=pull_request.get("updated_at"),
        )

        counts[status] += 1

    for issue in known_issues:
        status = store_raw_item(
            connection,
            run_id=run_id,
            source_name="github",
            source_id=f"issue:{issue['number']}",
            item_type="known_issue",
            title=issue["title"],
            raw_payload=issue,
            source_url=issue.get("html_url"),
            source_created_at=issue.get("created_at"),
            source_updated_at=issue.get("updated_at"),
        )

        counts[status] += 1

    return counts

def store_collected_records(
    connection,
    run_id: int,
    source_name: str,
    records: Iterable[CollectedRecord],
) -> Counter:
    """Store collected records and count their change statuses."""
    counts = Counter()

    for record in records:
        status = store_raw_item(
            connection,
            run_id=run_id,
            source_name=source_name,
            source_id=record.source_id,
            item_type=record.item_type,
            title=record.title,
            raw_payload=record.raw_payload,
            source_url=record.source_url,
            source_created_at=(
                record.source_created_at.isoformat()
                if record.source_created_at is not None
                else None
            ),
            source_updated_at=(
                record.source_updated_at.isoformat()
                if record.source_updated_at is not None
                else None
            ),
        )
        counts[status] += 1

    return counts

def run_github_collection(
    configuration: dict[str, Any] | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
    collection_until: datetime | None = None,
    pull_request_fetcher: FetchFunction | None = None,
    known_issue_fetcher: FetchFunction | None = None,
    *,
    fixed_window: CollectionWindow | None = None,
    release_version: str | None = None,
) -> dict[str, Any]:
    """Collect GitHub records through the shared single-source runner."""

    settings = configuration or load_configuration()
    github_config = settings["sources"]["github"]

    if not github_config.get("enabled", False):
        raise ValueError("GitHub source is disabled.")

    uses_legacy_fetchers = (
        pull_request_fetcher is not None or known_issue_fetcher is not None
    )
    if uses_legacy_fetchers and (
        fixed_window is not None or release_version is not None
    ):
        raise ValueError("Fixed windows require the window-aware collector.")

    def collect_and_store(
        connection: Connection, run_id: int, since: datetime, until: datetime
    ) -> Counter[str]:
        if uses_legacy_fetchers:
            fetch_pull_requests = pull_request_fetcher or fetch_merged_pull_requests
            fetch_issues = known_issue_fetcher or fetch_known_issues
            return store_github_records(
                connection,
                run_id,
                fetch_pull_requests(github_config, since.isoformat()),
                fetch_issues(github_config, since.isoformat()),
            )

        records = list(GitHubCollector(github_config).collect(since=since, until=until))
        return store_collected_records(connection, run_id, "github", records)

    result = _run_collection(
        settings=settings,
        source_jobs={"github": collect_and_store},
        database_path=database_path,
        collection_until=collection_until,
        fixed_window=fixed_window,
        release_version=release_version,
        raise_source_errors=True,
    )
    github_result = result["sources"]["github"]
    return {
        "run_id": result["run_id"],
        "source": "github",
        "since": github_result["since"],
        "until": result["until"],
        "collected": result["collected"],
        "new": result["new"],
        "updated": result["updated"],
        "unchanged": result["unchanged"],
    }


CollectionJob = Callable[[Connection, int, datetime, datetime], Counter[str]]


def _collector_job(
    source_name: str,
    collect: Callable[..., Iterable[CollectedRecord]],
) -> CollectionJob:
    def collect_and_store(
        connection: Connection, run_id: int, since: datetime, until: datetime
    ) -> Counter[str]:
        records = list(collect(since=since, until=until))
        return store_collected_records(connection, run_id, source_name, records)

    return collect_and_store


def run_collection(
    collectors: dict[str, Collector],
    *,
    configuration: dict[str, Any],
    database_path: Path = DEFAULT_DATABASE_PATH,
    collection_until: datetime | None = None,
    fixed_window: CollectionWindow | None = None,
    release_version: str | None = None,
) -> dict[str, Any]:
    """Run explicitly selected collectors as one collection batch."""

    return _run_collection(
        settings=configuration,
        source_jobs={
            name: _collector_job(name, collector.collect)
            for name, collector in collectors.items()
        },
        database_path=database_path,
        collection_until=collection_until,
        fixed_window=fixed_window,
        release_version=release_version,
    )


def run_configured_collection(
    *,
    configuration: dict[str, Any],
    database_path: Path = DEFAULT_DATABASE_PATH,
    release_version: str,
) -> dict[str, Any]:
    """Collect a named release from its enabled source configuration."""
    source_jobs: dict[str, CollectionJob] = {}
    for name, config in enabled_sources(configuration).items():
        if name == "github":
            collect = GitHubCollector(config).collect
        elif name == "jira":
            collect = partial(collect_configured_jira, config)
        else:
            raise ValueError(f"No collector available for enabled source: {name}")
        source_jobs[name] = _collector_job(name, collect)

    return _run_collection(
        settings=configuration,
        source_jobs=source_jobs,
        database_path=database_path,
        collection_until=None,
        fixed_window=None,
        release_version=release_version,
    )


def _run_collection(
    *,
    settings: dict[str, Any],
    source_jobs: dict[str, CollectionJob],
    database_path: Path,
    collection_until: datetime | None,
    fixed_window: CollectionWindow | None,
    release_version: str | None,
    raise_source_errors: bool = False,
) -> dict[str, Any]:
    """Collect sources independently and record their combined outcome."""
    if not source_jobs:
        raise ValueError("Select at least one collection source.")

    source_configs = settings["sources"]
    for source_name in source_jobs:
        if not source_configs.get(source_name, {}).get("enabled", False):
            raise ValueError(f"Collection source is missing or disabled: {source_name}")

    if release_version is not None and fixed_window is not None:
        raise ValueError("Pass either release_version or fixed_window.")

    initialize_database(database_path)

    with connect(database_path) as connection:
        release_id = None
        if release_version is not None:
            release = get_release_window(connection, release_version)
            if release is None:
                raise ValueError(f"Unknown release version: {release_version}")
            if release["status"] in {"frozen", "published", "archived"}:
                raise ValueError(f"Release membership is locked: {release_version}")

            release_id = release["id"]
            fixed_window = CollectionWindow(
                since=datetime.fromisoformat(release["window_start"]),
                until=datetime.fromisoformat(release["window_end"]),
            )

        if fixed_window is not None:
            if collection_until is not None:
                raise ValueError("Pass either a fixed window or collection_until.")
            until = fixed_window.until
        else:
            until = collection_until or datetime.now(timezone.utc)

        if until.tzinfo is None:
            until = until.replace(tzinfo=timezone.utc)

        windows: dict[str, tuple[str, str | None]] = {}
        until_iso = until.astimezone(timezone.utc).isoformat()

        for source_name in source_jobs:
            register_source(connection, source_name, source_configs[source_name])
            checkpoint = get_checkpoint(connection, source_name)
            previous = checkpoint["last_successful_sync"] if checkpoint else None
            since = (
                fixed_window.since.isoformat()
                if fixed_window is not None
                else calculate_collection_start(settings, checkpoint, until)
            )
            windows[source_name] = (since, previous)

        run_id = start_collection_run(
            connection,
            mode="fixed-window" if fixed_window is not None else "incremental",
            requested_from=min(
                (since for since, _ in windows.values()),
                key=datetime.fromisoformat,
            ),
            requested_until=until_iso,
            release_id=release_id,
        )

        totals: Counter[str] = Counter()
        outcomes: dict[str, dict[str, str]] = {}
        errors: dict[str, Exception] = {}

        for source_name, collect_and_store in source_jobs.items():
            since, previous = windows[source_name]
            try:
                with connection:
                    counts = collect_and_store(
                        connection, run_id, datetime.fromisoformat(since), until
                    )
                    resulting = previous
                    if fixed_window is None:
                        update_checkpoint(connection, source_name, until_iso)
                        resulting = until_iso

                    record_source_collection_result(
                        connection,
                        run_id=run_id,
                        source_name=source_name,
                        effective_from=since,
                        effective_until=until_iso,
                        previous_checkpoint=previous,
                        resulting_checkpoint=resulting,
                        status="completed",
                        counts=counts,
                    )
            except Exception as error:
                # The connection context has rolled back this source.
                with connection:
                    record_source_collection_result(
                        connection,
                        run_id=run_id,
                        source_name=source_name,
                        effective_from=since,
                        effective_until=until_iso,
                        previous_checkpoint=previous,
                        resulting_checkpoint=previous,
                        status="failed",
                        counts={},
                        error_message=str(error),
                    )
                errors[source_name] = error
                outcomes[source_name] = {
                    "since": since,
                    "status": "failed",
                    "error": str(error),
                }
            else:
                totals.update(counts)
                outcomes[source_name] = {"since": since, "status": "completed"}

        error_message = None
        if not errors:
            status = "completed"
        else:
            status = "failed" if len(errors) == len(source_jobs) else "partial"
            if len(source_jobs) == 1:
                error_message = str(next(iter(errors.values())))
            else:
                error_message = "\n".join(
                    f"{name}: {error}" for name, error in errors.items()
                )

        finish_collection_run(
            connection,
            run_id=run_id,
            status=status,
            collected_count=sum(totals.values()),
            new_count=totals["new"],
            updated_count=totals["updated"],
            unchanged_count=totals["unchanged"],
            error_message=error_message,
        )

    if raise_source_errors and errors:
        raise next(iter(errors.values()))

    return {
        "run_id": run_id,
        "status": status,
        "until": until_iso,
        "collected": sum(totals.values()),
        "new": totals["new"],
        "updated": totals["updated"],
        "unchanged": totals["unchanged"],
        "sources": outcomes,
    }


if __name__ == "__main__":
    result = run_github_collection()
    print(json.dumps(result, indent=2))
