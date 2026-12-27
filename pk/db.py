"""SQLite catalog. Labels, groups, review decisions and settings live here, never in the photo files."""
import sqlite3, threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS roots(id INTEGER PRIMARY KEY, path TEXT UNIQUE, excluded INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS excluded_dirs(path TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS photos(
  id INTEGER PRIMARY KEY, path TEXT UNIQUE, root_id INTEGER, size INTEGER, mtime REAL,
  sha256 TEXT, dhash INTEGER, width INTEGER, height INTEGER, taken TEXT, sharp REAL,
  kind TEXT DEFAULT '', has_exif INTEGER DEFAULT 0, nfaces INTEGER DEFAULT 0,
  decision TEXT, dup_keep INTEGER DEFAULT 0, hidden INTEGER DEFAULT 0, missing INTEGER DEFAULT 0,
  stage INTEGER DEFAULT 0, error TEXT);
CREATE INDEX IF NOT EXISTS ix_photos_sha ON photos(sha256);
CREATE INDEX IF NOT EXISTS ix_photos_state ON photos(missing, hidden, stage, decision);
CREATE INDEX IF NOT EXISTS ix_photos_taken ON photos(taken);
CREATE TABLE IF NOT EXISTS not_same(a INTEGER, b INTEGER, PRIMARY KEY(a, b));
CREATE TABLE IF NOT EXISTS flags(photo_id INTEGER, code TEXT, reason TEXT, PRIMARY KEY(photo_id, code));
CREATE TABLE IF NOT EXISTS dupgroups(photo_id INTEGER PRIMARY KEY, grp INTEGER, kind TEXT, keeper INTEGER);
CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY, name TEXT DEFAULT '', profile_face INTEGER, portrait TEXT, portrait_ok INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS faces(
  id INTEGER PRIMARY KEY, photo_id INTEGER, x REAL, y REAL, w REAL, h REAL, score REAL, quality REAL,
  emb BLOB, person_id INTEGER, state TEXT DEFAULT 'auto', sim REAL);
CREATE INDEX IF NOT EXISTS ix_faces_photo ON faces(photo_id);
CREATE INDEX IF NOT EXISTS ix_faces_person ON faces(person_id, state);
CREATE TABLE IF NOT EXISTS seeds(id INTEGER PRIMARY KEY, person_id INTEGER, emb BLOB, quality REAL);
CREATE TABLE IF NOT EXISTS rejected(face_id INTEGER, person_id INTEGER, PRIMARY KEY(face_id, person_id));
CREATE TABLE IF NOT EXISTS corrections(id INTEGER PRIMARY KEY, at TEXT DEFAULT CURRENT_TIMESTAMP, action TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS collections(id INTEGER PRIMARY KEY, name TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS collection_photos(collection_id INTEGER, photo_id INTEGER, PRIMARY KEY(collection_id, photo_id));
CREATE TABLE IF NOT EXISTS boards(id INTEGER PRIMARY KEY, name TEXT, data TEXT, updated TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, mode TEXT, dest TEXT, state TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS ops(id INTEGER PRIMARY KEY, job_id INTEGER, photo_id INTEGER, src TEXT, dst TEXT, sha256 TEXT, state TEXT DEFAULT 'pending', error TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""


class DB:
    def __init__(self, path):
        self.path = str(path)
        self._local = threading.local()
        self.lock = threading.RLock()
        self.q("PRAGMA journal_mode=WAL")
        self.ensure_schema()

    def ensure_schema(self):
        """Create missing tables and add columns that catalogs made by an older version lack."""
        self.con.executescript(SCHEMA)
        cols = [r[1] for r in self.con.execute("PRAGMA table_info(ops)")]
        if "error" not in cols:
            self.con.execute("ALTER TABLE ops ADD COLUMN error TEXT")
        self.con.commit()

    @property
    def con(self):
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA synchronous=NORMAL")
            self._local.c = c
        return c

    def q(self, sql, args=()):
        return self.con.execute(sql, args)

    def one(self, sql, args=()):
        return self.con.execute(sql, args).fetchone()

    def all(self, sql, args=()):
        return self.con.execute(sql, args).fetchall()

    def commit(self):
        self.con.commit()

    def log(self, action, detail=""):
        self.q("INSERT INTO corrections(action,detail) VALUES(?,?)", (action, str(detail)))

    def get(self, key, default=None):
        r = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return r["value"] if r else default

    def set(self, key, value):
        self.q("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))
        self.commit()


def u64(n: int) -> int:
    """Store 64-bit hashes as signed ints in SQLite."""
    return n - (1 << 64) if n >= (1 << 63) else n


def from_s64(n: int) -> int:
    return n + (1 << 64) if n < 0 else n
