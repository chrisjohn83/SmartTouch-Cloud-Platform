CREATE TRIGGER IF NOT EXISTS lock_raw_item_snapshot_updates
BEFORE UPDATE ON raw_item_snapshots
BEGIN
    SELECT RAISE(ABORT, 'Snapshot is immutable');
END;
