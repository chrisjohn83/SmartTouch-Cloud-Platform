CREATE TRIGGER IF NOT EXISTS lock_release_items_insert
BEFORE INSERT ON release_items
WHEN EXISTS (
    SELECT 1 FROM release_windows
    WHERE id = NEW.release_id
      AND status IN ('frozen', 'published', 'archived')
)
BEGIN
    SELECT RAISE(ABORT, 'Release membership is locked');
END;

CREATE TRIGGER IF NOT EXISTS lock_release_items_update
BEFORE UPDATE ON release_items
WHEN EXISTS (
    SELECT 1 FROM release_windows
    WHERE id IN (OLD.release_id, NEW.release_id)
      AND status IN ('frozen', 'published', 'archived')
)
BEGIN
    SELECT RAISE(ABORT, 'Release membership is locked');
END;

CREATE TRIGGER IF NOT EXISTS lock_release_items_delete
BEFORE DELETE ON release_items
WHEN EXISTS (
    SELECT 1 FROM release_windows
    WHERE id = OLD.release_id
      AND status IN ('frozen', 'published', 'archived')
)
BEGIN
    SELECT RAISE(ABORT, 'Release membership is locked');
END;
