"""Backups of the catalog (names, people, choices, boards). Photos are never copied or touched.
A backup is one small file in the app data folder under 'backups'. The newest 15 are kept."""
import sqlite3
import time
from pathlib import Path

from .paths import data_dir

KEEP = 15


def folder() -> Path:
    p = data_dir() / "backups"
    p.mkdir(parents=True, exist_ok=True)
    return p


def make(db, reason="manual") -> Path:
    """Copy the whole catalog safely (works while the app is using it)."""
    db.commit()
    safe = "".join(c for c in reason if c.isalnum() or c in "-_")[:30] or "backup"
    dst_path = folder() / f"catalog-{time.strftime('%Y%m%d-%H%M%S')}-{safe}.db"
    n = 1
    while dst_path.exists():
        dst_path = folder() / f"catalog-{time.strftime('%Y%m%d-%H%M%S')}-{safe}-{n}.db"; n += 1
    dst = sqlite3.connect(dst_path)
    try:
        db.con.backup(dst)
    finally:
        dst.close()
    prune()
    return dst_path


def listing():
    """Newest first: (path, when, reason, people, photos)."""
    out = []
    for f in sorted(folder().glob("catalog-*.db"), reverse=True):
        parts = f.stem.split("-", 3)
        when = time.strftime("%d %b %Y, %H:%M", time.strptime(parts[1] + parts[2], "%Y%m%d%H%M%S")) if len(parts) >= 3 else f.name
        reason = parts[3] if len(parts) > 3 else ""
        try:
            c = sqlite3.connect(f"file:{f}?mode=ro", uri=True)
            people = c.execute("SELECT COUNT(*) FROM people WHERE name IS NOT NULL AND name!=''").fetchone()[0]
            photos = c.execute("SELECT COUNT(*) FROM photos").fetchone()[0]
            c.close()
        except Exception:
            continue  # damaged file: not offered
        out.append((f, when, reason, people, photos))
    return out


def prune(keep=KEEP):
    files = sorted(folder().glob("catalog-*.db"), reverse=True)
    for f in files[keep:]:
        try:
            f.unlink()
        except OSError:
            pass


def make_daily(db):
    """At most one automatic backup a day."""
    today = time.strftime("%Y%m%d")
    if not any(f.name.startswith(f"catalog-{today}") for f in folder().glob("catalog-*.db")):
        return make(db, "daily")
    return None


def restore(db, path):
    """Put a backup back. The current catalog is saved first, so even a restore can be undone."""
    path = Path(path)
    check = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("This backup file is damaged.")
        check.execute("SELECT COUNT(*) FROM photos")
    finally:
        check.close()
    saved = make(db, "before-restore")
    src = sqlite3.connect(path)
    try:
        src.backup(db.con)
    finally:
        src.close()
    db.ensure_schema()
    return saved
