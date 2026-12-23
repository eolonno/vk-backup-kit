-- The catalog schema of version 0.1.0, kept to test the migration. Do not edit.
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS conversations(
    peer_id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages(
    peer_id INTEGER NOT NULL,
    msg_id TEXT NOT NULL,
    sender_id INTEGER,
    sender_name TEXT,
    is_self INTEGER NOT NULL DEFAULT 0,
    ts_text TEXT,
    ts_iso TEXT,
    PRIMARY KEY(peer_id, msg_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS attachments(
    att_id INTEGER PRIMARY KEY,
    peer_id INTEGER NOT NULL,
    msg_id TEXT NOT NULL,
    ord INTEGER NOT NULL,
    type TEXT NOT NULL,
    category TEXT NOT NULL,
    url TEXT,
    url_kind TEXT NOT NULL,
    UNIQUE(peer_id, msg_id, ord)
);
CREATE INDEX IF NOT EXISTS idx_attachments_url ON attachments(url) WHERE url IS NOT NULL;
CREATE TABLE IF NOT EXISTS files(
    sha256 TEXT PRIMARY KEY,
    size INTEGER NOT NULL,
    ext TEXT NOT NULL,
    media_type TEXT NOT NULL,
    capture_iso TEXT
);
CREATE TABLE IF NOT EXISTS results(
    att_id INTEGER PRIMARY KEY REFERENCES attachments(att_id),
    status TEXT NOT NULL,
    sha256 TEXT,
    http_status INTEGER,
    detail TEXT NOT NULL DEFAULT '',
    run_id TEXT NOT NULL,
    attempt INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_results_sha ON results(sha256) WHERE sha256 IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_results_status ON results(status);
CREATE TABLE IF NOT EXISTS stored(
    sha256 TEXT NOT NULL,
    backend TEXT NOT NULL,
    path TEXT NOT NULL,
    stored_at TEXT NOT NULL,
    PRIMARY KEY(sha256, backend)
);
CREATE TABLE IF NOT EXISTS sidecars(
    sha256 TEXT NOT NULL,
    backend TEXT NOT NULL,
    digest TEXT NOT NULL,
    PRIMARY KEY(sha256, backend)
);
CREATE TABLE IF NOT EXISTS enriched(
    backend TEXT NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    content_sha256 TEXT,
    digest TEXT,
    PRIMARY KEY(backend, path)
);
CREATE INDEX IF NOT EXISTS idx_enriched_sha ON enriched(sha256);
CREATE TABLE IF NOT EXISTS runs(
    run_id TEXT PRIMARY KEY,
    command TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    params TEXT NOT NULL
);
PRAGMA user_version = 1;
