"""Database operations for sources and collection checkpoints."""

from __future__ import annotations

import json
import hashlib
import sqlite3
from datetime import datetime, timezone
from typing import Any


def utc_now() -> str:
    """Return the current UTC timestamp."""

    return datetime.now(timezone.utc).isoformat()


def register_source(
    connection: sqlite3.Connection,
    name: str,
    configuration: dict[str, Any] | None = None,
    enabled: bool = True,
) -> None:
    """Create or update a configured collection source."""

    now = utc_now()
    configuration_json = json.dumps(
        configuration or {},
        sort_keys=True,
    )

    connection.execute(
        """
        INSERT INTO sources (
            name,
            enabled,
            configuration_json,
            created_at,
            updated_at
        )
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET
            enabled = excluded.enabled,
            configuration_json = excluded.configuration_json,
            updated_at = excluded.updated_at
        """,
        (
            name,
            int(enabled),
            configuration_json,
            now,
            now,
        ),
    )

    connection.commit()


def get_checkpoint(
    connection: sqlite3.Connection,
    source_name: str,
) -> dict[str, Any] | None:
    """Return the latest checkpoint for a source."""

    row = connection.execute(
        """
        SELECT
            source_name,
            cursor_value,
            last_successful_sync,
            updated_at
        FROM source_checkpoints
        WHERE source_name = ?
        """,
        (source_name,),
    ).fetchone()

    return dict(row) if row else None


def update_checkpoint(
    connection: sqlite3.Connection,
    source_name: str,
    last_successful_sync: str,
    cursor_value: str | None = None,
) -> None:
    """Create or replace a source checkpoint."""

    connection.execute(
        """
        INSERT INTO source_checkpoints (
            source_name,
            cursor_value,
            last_successful_sync,
            updated_at
        )
        VALUES (?, ?, ?, ?)
        ON CONFLICT(source_name) DO UPDATE SET
            cursor_value = excluded.cursor_value,
            last_successful_sync = excluded.last_successful_sync,
            updated_at = excluded.updated_at
        """,
        (
            source_name,
            cursor_value,
            last_successful_sync,
            utc_now(),
        ),
    )

def create_release_window(
    connection: sqlite3.Connection,
    release_version: str,
    name: str,
    window_start: str,
    window_end: str,
    status: str = "draft",
) -> int:
    """Create a named release collection window."""

    valid_statuses = {
        "draft",
        "open",
        "frozen",
        "published",
        "archived",
    }

    if status not in valid_statuses:
        raise ValueError(f"Unsupported release status: {status}")

    start = datetime.fromisoformat(
        window_start.replace("Z", "+00:00")
    )
    end = datetime.fromisoformat(
        window_end.replace("Z", "+00:00")
    )

    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("Release-window dates must include a timezone.")

    if start >= end:
        raise ValueError(
            "Release-window start must be before its end."
        )

    now = utc_now()

    cursor = connection.execute(
        """
        INSERT INTO release_windows (
            release_version,
            name,
            window_start,
            window_end,
            status,
            created_at,
            updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            release_version,
            name,
            start.astimezone(timezone.utc).isoformat(),
            end.astimezone(timezone.utc).isoformat(),
            status,
            now,
            now,
        ),
    )

    connection.commit()
    return int(cursor.lastrowid)

def set_release_status(
    connection: sqlite3.Connection,
    release_version: str,
    status: str,
) -> None:
    """Advance a release through its protected lifecycle."""

    allowed_transitions = {
        "draft": {"open"},
        "open": {"frozen"},
        "frozen": {"published"},
        "published": {"archived"},
        "archived": set(),
    }

    release = get_release_window(connection, release_version)

    if release is None:
        raise ValueError(f"Unknown release: {release_version}")

    current_status = release["status"]

    if status == current_status:
        return

    if status not in allowed_transitions[current_status]:
        raise ValueError(
            "Cannot transition release "
            f"from '{current_status}' to '{status}'."
        )

    now = utc_now()
    frozen_at = release["frozen_at"]
    published_at = release["published_at"]

    if status == "frozen":
        frozen_at = now

    if status == "published":
        published_at = now

    connection.execute(
        """
        UPDATE release_windows
        SET
            status = ?,
            updated_at = ?,
            frozen_at = ?,
            published_at = ?
        WHERE release_version = ?
        """,
        (
            status,
            now,
            frozen_at,
            published_at,
            release_version,
        ),
    )

    connection.commit()

def get_release_window(
    connection: sqlite3.Connection,
    release_version: str,
) -> dict[str, Any] | None:
    """Return a release window by version."""

    row = connection.execute(
        """
        SELECT
            release_windows.*,
            COUNT(DISTINCT release_items.id) AS item_count,
            COUNT(
                DISTINCT collection_run_context.collection_run_id
            ) AS run_count
        FROM release_windows
        LEFT JOIN release_items
            ON release_items.release_id = release_windows.id
        LEFT JOIN collection_run_context
            ON collection_run_context.release_id = release_windows.id
        WHERE release_windows.release_version = ?
        GROUP BY release_windows.id
        """,
        (release_version,),
    ).fetchone()

    return dict(row) if row else None


def list_release_windows(
    connection: sqlite3.Connection,
) -> list[dict[str, Any]]:
    """List release windows for interface navigation."""

    rows = connection.execute(
        """
        SELECT
            release_windows.*,
            COUNT(DISTINCT release_items.id) AS item_count,
            COUNT(
                DISTINCT collection_run_context.collection_run_id
            ) AS run_count
        FROM release_windows
        LEFT JOIN release_items
            ON release_items.release_id = release_windows.id
        LEFT JOIN collection_run_context
            ON collection_run_context.release_id = release_windows.id
        GROUP BY release_windows.id
        ORDER BY
            release_windows.window_end DESC,
            release_windows.release_version DESC
        """
    ).fetchall()

    return [dict(row) for row in rows]

    connection.commit()

def set_release_status(
    connection: sqlite3.Connection,
    release_version: str,
    status: str,
) -> None:
    """Advance a release through its lifecycle."""

    next_status = {
        "draft": "open",
        "open": "frozen",
        "frozen": "published",
        "published": "archived",
    }

    release = get_release_window(connection, release_version)
    if release is None:
        raise ValueError(f"Unknown release: {release_version}")

    current_status = release["status"]
    if status == current_status:
        return

    if next_status.get(current_status) != status:
        raise ValueError(
            f"Cannot transition release from '{current_status}' to '{status}'."
        )

    now = utc_now()
    frozen_at = now if status == "frozen" else release["frozen_at"]
    published_at = now if status == "published" else release["published_at"]

    connection.execute(
        """
        UPDATE release_windows
        SET status = ?, updated_at = ?, frozen_at = ?, published_at = ?
        WHERE release_version = ?
        """,
        (status, now, frozen_at, published_at, release_version),
    )
    connection.commit()



def start_collection_run(
    connection: sqlite3.Connection,
    trigger_type: str = "manual",
    *,
    mode: str = "incremental",
    requested_from: str | None = None,
    requested_until: str | None = None,
    release_id: int | None = None,
) -> int:
    """Create a collection run and save its window when supplied."""

    if release_id is not None and requested_from is None:
        raise ValueError("A named release run requires collection window dates.")
    if (requested_from is None) != (requested_until is None):
        raise ValueError("Both collection window dates must be supplied.")

    with connection:
        cursor = connection.execute(
            """
            INSERT INTO collection_runs (started_at, status, trigger_type)
            VALUES (?, 'running', ?)
            """,
            (utc_now(), trigger_type),
        )
        run_id = int(cursor.lastrowid)

        if requested_from is not None and requested_until is not None:
            connection.execute(
                """
                INSERT INTO collection_run_context (
                    collection_run_id, mode, release_id, requested_from,
                    requested_until, advances_checkpoint
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    mode,
                    release_id,
                    requested_from,
                    requested_until,
                    int(mode == "incremental"),
                ),
            )

    return run_id

def record_source_collection_result(
    connection: sqlite3.Connection,
    *,
    run_id: int,
    source_name: str,
    effective_from: str,
    effective_until: str,
    previous_checkpoint: str | None,
    resulting_checkpoint: str | None,
    status: str,
    counts: dict[str, int],
    error_message: str | None = None,
) -> None:
    """Save the final outcome for one source."""
    connection.execute(
        """
        INSERT INTO source_collection_runs (
            collection_run_id, source_name, effective_from, effective_until,
            previous_checkpoint, resulting_checkpoint, status, collected_count,
            new_count, updated_count, unchanged_count, error_message
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id, source_name, effective_from, effective_until,
            previous_checkpoint, resulting_checkpoint, status,
            sum(counts.values()), counts.get("new", 0),
            counts.get("updated", 0), counts.get("unchanged", 0),
            error_message,
        ),
    )

def record_source_collection_result(
    connection: sqlite3.Connection,
    *,
    run_id: int,
    source_name: str,
    effective_from: str,
    effective_until: str,
    previous_checkpoint: str | None,
    resulting_checkpoint: str | None,
    status: str,
    counts: dict[str, int],
    error_message: str | None = None,
) -> None:
    """Stage a source outcome for commit with the run summary."""
    connection.execute(
        """
        INSERT INTO source_collection_runs (
            collection_run_id, source_name, effective_from, effective_until,
            previous_checkpoint, resulting_checkpoint, status, collected_count,
            new_count, updated_count, unchanged_count, error_message
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            source_name,
            effective_from,
            effective_until,
            previous_checkpoint,
            resulting_checkpoint,
            status,
            sum(counts.values()),
            counts.get("new", 0),
            counts.get("updated", 0),
            counts.get("unchanged", 0),
            error_message,
        ),
    )


def finish_collection_run(
    connection: sqlite3.Connection,
    run_id: int,
    status: str,
    collected_count: int = 0,
    new_count: int = 0,
    updated_count: int = 0,
    unchanged_count: int = 0,
    error_message: str | None = None,
) -> None:
    """Complete a collection run and store its totals."""

    connection.execute(
        """
        UPDATE collection_runs
        SET
            completed_at = ?,
            status = ?,
            collected_count = ?,
            new_count = ?,
            updated_count = ?,
            unchanged_count = ?,
            error_message = ?
        WHERE id = ?
        """,
        (
            utc_now(),
            status,
            collected_count,
            new_count,
            updated_count,
            unchanged_count,
            error_message,
            run_id,
        ),
    )

    connection.commit()


def store_raw_item(
    connection: sqlite3.Connection,
    run_id: int,
    source_name: str,
    source_id: str,
    item_type: str,
    title: str,
    raw_payload: dict[str, Any],
    source_url: str | None = None,
    source_created_at: str | None = None,
    source_updated_at: str | None = None,
) -> str:
    """Stage the record, snapshot, and any release membership for commit."""

    serialized_payload = json.dumps(
        raw_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    content_hash = hashlib.sha256(
        serialized_payload.encode("utf-8")
    ).hexdigest()

    existing = connection.execute(
        """
        SELECT content_hash
        FROM raw_items
        WHERE source_name = ? AND source_id = ?
        """,
        (source_name, source_id),
    ).fetchone()

    now = utc_now()

    if existing is None:
        collection_status = "new"

        connection.execute(
            """
            INSERT INTO raw_items (
                source_name,
                source_id,
                source_url,
                item_type,
                title,
                raw_json,
                source_created_at,
                source_updated_at,
                content_hash,
                first_seen_at,
                last_seen_at,
                collection_status,
                collection_run_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                source_name,
                source_id,
                source_url,
                item_type,
                title,
                serialized_payload,
                source_created_at,
                source_updated_at,
                content_hash,
                now,
                now,
                collection_status,
                run_id,
            ),
        )
    else:
        collection_status = (
            "unchanged"
            if existing["content_hash"] == content_hash
            else "updated"
        )

        connection.execute(
            """
            UPDATE raw_items
            SET
                source_url = ?,
                item_type = ?,
                title = ?,
                raw_json = ?,
                source_created_at = ?,
                source_updated_at = ?,
                content_hash = ?,
                last_seen_at = ?,
                collection_status = ?,
                collection_run_id = ?
            WHERE source_name = ? AND source_id = ?
            """,
            (
                source_url,
                item_type,
                title,
                serialized_payload,
                source_created_at,
                source_updated_at,
                content_hash,
                now,
                collection_status,
                run_id,
                source_name,
                source_id,
            ),
        )

    connection.execute(
        """
        INSERT INTO raw_item_snapshots (
            source_name, source_id, source_url, item_type, title,
            raw_json, source_created_at, source_updated_at,
            content_hash, first_seen_at, collection_run_id
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (source_name, source_id, content_hash) DO NOTHING
        """,
        (
            source_name,
            source_id,
            source_url,
            item_type,
            title,
            serialized_payload,
            source_created_at,
            source_updated_at,
            content_hash,
            now,
            run_id,
        ),
    )

    connection.execute(
        """
        INSERT INTO release_items (release_id, snapshot_id, included_at)
        SELECT context.release_id, snapshot.id, ?
        FROM collection_run_context AS context
        JOIN raw_item_snapshots AS snapshot
            ON snapshot.source_name = ?
           AND snapshot.source_id = ?
           AND snapshot.content_hash = ?
        WHERE context.collection_run_id = ?
          AND context.release_id IS NOT NULL
        ON CONFLICT (release_id, snapshot_id) DO NOTHING
        """,
        (now, source_name, source_id, content_hash, run_id),
    )
    return collection_status
