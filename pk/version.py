"""Build number. The cloud build overwrites _build.py with the run number; a source checkout counts as build 0."""
try:
    from ._build import BUILD
except Exception:
    BUILD = 0
VERSION = f"1.{BUILD}"
REPO = "photokeepermoishe/moishe"
