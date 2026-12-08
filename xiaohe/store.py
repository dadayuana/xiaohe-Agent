from contextlib import contextmanager
from pathlib import Path
import json
import sqlite3

def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

class Store:
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.file = self.root / "workspace.sqlite3"
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS workspaces(id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id), status TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS runs_workspace ON runs(workspace_id);
            CREATE TABLE IF NOT EXISTS run_hidden(id TEXT PRIMARY KEY REFERENCES runs(id));
            CREATE TABLE IF NOT EXISTS attachments(id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id), name TEXT NOT NULL, size INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS docs(id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id), title TEXT NOT NULL, chars INTEGER NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS chunks(doc_id TEXT NOT NULL REFERENCES docs(id) ON DELETE CASCADE, n INTEGER NOT NULL, text TEXT NOT NULL, PRIMARY KEY(doc_id,n));
            CREATE VIRTUAL TABLE IF NOT EXISTS chunk_fts USING fts5(doc_id UNINDEXED, n UNINDEXED, text);
            CREATE TABLE IF NOT EXISTS catalog(id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT NOT NULL, run_id TEXT, created_at TEXT NOT NULL, detail TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS automation(id TEXT PRIMARY KEY, name TEXT NOT NULL, workspace_id TEXT NOT NULL REFERENCES workspaces(id), prompt TEXT NOT NULL, interval_minutes INTEGER NOT NULL, next_at REAL NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, last_run_id TEXT);
            CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            db.execute("INSERT OR IGNORE INTO meta VALUES ('schema_version','1')")
            db.execute("INSERT OR IGNORE INTO workspaces VALUES ('default','本地工作区',datetime('now'))")

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.file, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def rows(self, sql, args=()):
        with self.db() as db:
            return [dict(row) for row in db.execute(sql, args)]
