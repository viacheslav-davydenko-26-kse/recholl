-- Design §3, schema version 1. Times are ISO 8601 UTC text, money is Decimal text,
-- lists and maps are JSON text. A note's identity is `note.id`: a rename updates `path`.

CREATE TABLE note (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL,  -- POSIX, relative to the notes root, NFC
    status TEXT NOT NULL CHECK (status IN ('active', 'ignored', 'deleted')),
    git_blob_hash TEXT,
    content_hash TEXT,
    last_commit TEXT,
    title TEXT,
    course TEXT
);
-- A deleted note keeps its path for history; a new or renamed note may take that path.
CREATE UNIQUE INDEX note_live_path ON note (path) WHERE status != 'deleted';

CREATE TABLE card (
    id TEXT PRIMARY KEY,
    note_id INTEGER NOT NULL REFERENCES note (id),
    heading TEXT NOT NULL,   -- JSON list
    text TEXT NOT NULL,      -- blanked when its note becomes ignored
    content_hash TEXT NOT NULL,
    words INTEGER NOT NULL,
    sections TEXT NOT NULL,  -- JSON list of card IDs; first = id
    position INTEGER NOT NULL,  -- order within the note
    status TEXT NOT NULL CHECK (status IN ('active', 'gone'))
);
CREATE INDEX card_note ON card (note_id, position);

-- Kept when its card goes away, so a restored note gets its progress back.
CREATE TABLE review_state (
    card_id TEXT PRIMARY KEY,
    due TEXT,
    stability REAL,
    difficulty REAL,
    reps INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    last_review TEXT
);

CREATE TABLE question (
    id TEXT PRIMARY KEY,
    note_id INTEGER NOT NULL REFERENCES note (id),
    card_ids TEXT NOT NULL,     -- JSON list
    type TEXT NOT NULL CHECK (type IN ('choice', 'open')),
    prompt TEXT NOT NULL,
    options TEXT,               -- JSON list (choice)
    correct TEXT NOT NULL,
    explanation TEXT NOT NULL,
    rubric TEXT,                -- JSON list (open)
    language TEXT NOT NULL,
    generated_by TEXT NOT NULL,
    source_commit TEXT NOT NULL,
    card_hashes TEXT NOT NULL,  -- JSON map
    status TEXT NOT NULL CHECK (status IN ('active', 'stale', 'retired'))
);
CREATE INDEX question_note ON question (note_id);

CREATE TABLE quiz (
    id INTEGER PRIMARY KEY,
    date TEXT NOT NULL,
    question_ids TEXT NOT NULL,  -- JSON list
    status TEXT NOT NULL CHECK (status IN ('new', 'in_progress', 'submitted'))
);

CREATE TABLE daily_session (
    date TEXT PRIMARY KEY,
    shown_card_ids TEXT NOT NULL,  -- JSON list
    read_at TEXT,
    quiz_id INTEGER REFERENCES quiz (id)
);

CREATE TABLE answer (
    quiz_id INTEGER NOT NULL REFERENCES quiz (id),
    question_id TEXT NOT NULL REFERENCES question (id),
    given TEXT NOT NULL,
    score REAL,  -- 0..1, NULL = pending
    feedback TEXT,
    answered_at TEXT NOT NULL,
    graded_by TEXT,
    PRIMARY KEY (quiz_id, question_id)
);

-- Owner settings changed in the bot (§3 Settings); defaults live in code.
CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE note_issue (
    id INTEGER PRIMARY KEY,
    note_path TEXT NOT NULL,
    line INTEGER,
    quote TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('fact', 'code', 'typo', 'broken_char')),
    suggestion TEXT,
    status TEXT NOT NULL CHECK (status IN ('open', 'fixed', 'dismissed')),
    found_at_commit TEXT
);

CREATE TABLE ai_usage (
    id INTEGER PRIMARY KEY,
    date TEXT NOT NULL,  -- YYYY-MM-DD (UTC)
    purpose TEXT NOT NULL,
    model TEXT NOT NULL,
    tokens_in INTEGER NOT NULL,
    tokens_out INTEGER NOT NULL,
    cost TEXT NOT NULL   -- Decimal, USD
);
CREATE INDEX ai_usage_date ON ai_usage (date);

-- Owner notices (e.g. budget reached): at most one per kind and month.
CREATE TABLE notice (
    kind TEXT NOT NULL,
    month TEXT NOT NULL,  -- YYYY-MM
    text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    sent_at TEXT,
    PRIMARY KEY (kind, month)
);

CREATE TABLE web_token (
    token_hash TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0
);

-- Sync bookkeeping, e.g. last_commit.
CREATE TABLE sync_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
