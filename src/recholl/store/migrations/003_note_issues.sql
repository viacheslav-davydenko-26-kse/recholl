-- M7: recognise an issue on the next check, and know which notes were checked.
ALTER TABLE note_issue ADD COLUMN line_text TEXT;         -- the whole line, with its indentation
ALTER TABLE note_issue ADD COLUMN last_seen_commit TEXT;  -- synced commit that still had it;
                                                          -- NULL: a newer check no longer reports it
ALTER TABLE note_issue ADD COLUMN notified_at TEXT;       -- ISO 8601 UTC; NULL = tell the owner
ALTER TABLE note_issue ADD COLUMN reopened INTEGER NOT NULL DEFAULT 0;  -- was fixed, is back

CREATE TABLE note_check (
    note_path TEXT PRIMARY KEY,
    content_hash TEXT NOT NULL,  -- of the note text that was checked
    checked_commit TEXT NOT NULL
);
