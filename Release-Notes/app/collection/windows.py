"""Shared time boundaries for release-notes collection."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


def _as_utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("Collection timestamps must include a timezone.")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class CollectionWindow:
    """A UTC window with an inclusive start and exclusive end."""

    since: datetime
    until: datetime

    def __post_init__(self) -> None:
        since = _as_utc(self.since)
        until = _as_utc(self.until)

        if since >= until:
            raise ValueError("Collection window start must be before its end.")

        object.__setattr__(self, "since", since)
        object.__setattr__(self, "until", until)

    def contains(self, changed_at: datetime) -> bool:
        return self.since <= _as_utc(changed_at) < self.until


def resolve_incremental_window(
    *,
    until: datetime,
    checkpoint: datetime | None,
    lookback: timedelta,
    overlap: timedelta,
) -> CollectionWindow:
    """Use the saved checkpoint or the first-run lookback."""

    until = _as_utc(until)

    if checkpoint is None:
        return CollectionWindow(since=until - lookback, until=until)

    checkpoint = _as_utc(checkpoint)
    if checkpoint > until:
        raise ValueError("Collection end cannot be before the saved checkpoint.")

    return CollectionWindow(since=checkpoint - overlap, until=until)
