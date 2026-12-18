"""Shared interface for release-notes source collectors."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, Protocol


@dataclass(frozen=True)
class CollectedRecord:
    """One source record with its original payload."""

    source_id: str
    item_type: str
    title: str
    changed_at: datetime
    raw_payload: dict[str, Any]
    source_url: str | None = None
    source_created_at: datetime | None = None
    source_updated_at: datetime | None = None


class Collector(Protocol):
    def collect(
        self, *, since: datetime, until: datetime
    ) -> Iterable[CollectedRecord]:
        """Yield records where since <= changed_at < until."""
        ...
