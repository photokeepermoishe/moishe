"""Where the app keeps its own files. Photos are never stored here."""
import os, sys
from pathlib import Path


def data_dir() -> Path:
    override = os.environ.get("PHOTOKEEPER_HOME")
    if override:
        base = Path(override)
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "PhotoKeeper"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "PhotoKeeper"
    base.mkdir(parents=True, exist_ok=True)
    return base


def sub(name: str) -> Path:
    p = data_dir() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def resource(rel: str) -> Path:
    """Files shipped inside the program (models). Works from source and from a PyInstaller exe."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return root / rel
