PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS release_windows (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    release_version TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    window_start TEXT NOT NULL,
    window_end TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (
        status IN (
            'draft',
            'open',
            'frozen',
            'published',
            'archived'
        )
    ),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    frozen_at TEXT,
    published_at TEXT
);

CREATE TABLE IF NOT EXISTS release_sources (
    release_id INTEGER NOT NULL,
    source_name TEXT NOT NULL,

    PRIMARY KEY (release_id, source_name),

    FOREIGN KEY (release_id)
        REFERENCES release_windows(id),
    FOREIGN KEY (source_name)
        REFERENCES sources(name)
);

CREATE TABLE IF NOT EXISTS collection_run_context (
    collection_run_id INTEGER PRIMARY KEY,
    mode TEXT NOT NULL CHECK (
        mode IN (
            'incremental',
            'fixed-window',
            'scheduled-window',
            'backfill'
        )
    ),
    release_id INTEGER,
    requested_from TEXT NOT NULL,
    requested_until TEXT NOT NULL,
    advances_checkpoint INTEGER NOT NULL DEFAULT 0,

    FOREIGN KEY (collection_run_id)
        REFERENCES collection_runs(id),
    FOREIGN KEY (release_id)
        REFERENCES release_windows(id)
);

CREATE TABLE IF NOT EXISTS source_collection_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    collection_run_id INTEGER NOT NULL,
    source_name TEXT NOT NULL,
    effective_from TEXT NOT NULL,
    effective_until TEXT NOT NULL,
    previous_checkpoint TEXT,
    resulting_checkpoint TEXT,
    status TEXT NOT NULL CHECK (
        status IN ('running', 'completed', 'failed')
    ),
    collected_count INTEGER NOT NULL DEFAULT 0,
    new_count INTEGER NOT NULL DEFAULT 0,
    updated_count INTEGER NOT NULL DEFAULT 0,
    unchanged_count INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,

    UNIQUE (collection_run_id, source_name),

    FOREIGN KEY (collection_run_id)
        REFERENCES collection_runs(id),
    FOREIGN KEY (source_name)
        REFERENCES sources(name)
);

CREATE TABLE IF NOT EXISTS raw_item_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_name TEXT NOT NULL,
    source_id TEXT NOT NULL,
    source_url TEXT,
    item_type TEXT NOT NULL,
    title TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    source_created_at TEXT,
    source_updated_at TEXT,
    content_hash TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    collection_run_id INTEGER NOT NULL,

    UNIQUE (source_name, source_id, content_hash),

    FOREIGN KEY (source_name)
        REFERENCES sources(name),
    FOREIGN KEY (collection_run_id)
        REFERENCES collection_runs(id)
);

CREATE TABLE IF NOT EXISTS release_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    release_id INTEGER NOT NULL,
    snapshot_id INTEGER NOT NULL,
    included_at TEXT NOT NULL,
    inclusion_reason TEXT NOT NULL DEFAULT 'collected-in-window',
    review_status TEXT NOT NULL DEFAULT 'pending' CHECK (
        review_status IN (
            'pending',
            'included',
            'excluded',
            'approved'
        )
    ),

    UNIQUE (release_id, snapshot_id),

    FOREIGN KEY (release_id)
        REFERENCES release_windows(id),
    FOREIGN KEY (snapshot_id)
        REFERENCES raw_item_snapshots(id)
);

CREATE INDEX IF NOT EXISTS idx_release_windows_status
    ON release_windows(status);

CREATE INDEX IF NOT EXISTS idx_collection_context_release
    ON collection_run_context(release_id);

CREATE INDEX IF NOT EXISTS idx_source_runs_source
    ON source_collection_runs(source_name, collection_run_id);

CREATE INDEX IF NOT EXISTS idx_snapshots_source_item
    ON raw_item_snapshots(source_name, source_id);

CREATE INDEX IF NOT EXISTS idx_release_items_release
    ON release_items(release_id);
