"""Optional self-update from GitHub Releases. This is the only place the app touches the internet, and only when asked or when
'Check for updates when the app starts' is on. It sends a plain request to GitHub and nothing about you or your photos."""
import json, os, re, subprocess, tempfile, urllib.request
from .version import BUILD, REPO

API = "https://api.github.com/repos/{}/releases/latest"
ASSET = "PhotoKeeper-Setup.exe"


def parse_release(data):
    """Return (build_number, download_url, size) from a GitHub 'latest release' payload, or None."""
    m = re.search(r"(\d+)\s*$", str(data.get("tag_name", "")))
    if not m:
        return None
    for a in data.get("assets", []):
        if a.get("name") == ASSET:
            return int(m.group(1)), a.get("browser_download_url"), a.get("size", 0), (a.get("digest") or "")
    return None


def check(repo=REPO, current=BUILD, opener=urllib.request.urlopen):
    """Return (build, url) if a newer build exists, else None. Raises on network trouble."""
    req = urllib.request.Request(API.format(repo), headers={"Accept": "application/vnd.github+json", "User-Agent": "PhotoKeeper"})
    with opener(req, timeout=15) as r:
        found = parse_release(json.load(r))
    return found if found and found[0] > current else None


def download(url, progress=None, opener=urllib.request.urlopen, expected=0, tries=3, digest=""):
    """Download the installer and make sure every byte arrived (size must match what GitHub reported). Retries on a short download."""
    last = "unknown problem"
    for attempt in range(tries):
        dest = os.path.join(tempfile.mkdtemp(prefix="pk_update_"), ASSET)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "PhotoKeeper"})
            with opener(req, timeout=60) as r, open(dest, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0) or expected; done = 0
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk); done += len(chunk)
                    if progress:
                        progress(done, total)
            size = os.path.getsize(dest)
            want = expected or total
            if size < 1_000_000 or (want and size != want):
                raise IOError(f"The download stopped early ({size:,} of {want:,} bytes).")
            if digest.startswith("sha256:"):  # GitHub publishes a fingerprint for every release file
                import hashlib
                h = hashlib.sha256()
                with open(dest, "rb") as f:
                    for blk in iter(lambda: f.read(1 << 20), b""):
                        h.update(blk)
                if h.hexdigest().lower() != digest[7:].lower():
                    raise IOError("The downloaded file does not match its fingerprint, so it was not used.")
            return dest
        except InterruptedError:
            raise
        except Exception as ex:
            last = str(ex)
            try:
                os.remove(dest)
            except OSError:
                pass
    raise IOError(f"{last} Tried {tries} times.")


def log(msg):
    """Append a line to update.log in the app data folder, so a failed update can be diagnosed."""
    try:
        import time
        from .paths import data_dir
        with open(data_dir() / "update.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


def run_installer(path):
    """Start the installer so it is NOT a child of this app (the installer closes Photo Keeper, and must survive that).
    Returns the process; raises OSError if Windows refuses to start it."""
    if os.name == "nt":
        # 'start' via cmd makes the installer's parent a short-lived cmd.exe instead of us.
        flags = 0x00000008 | 0x00000200 | 0x08000000  # DETACHED_PROCESS | NEW_PROCESS_GROUP | NO_WINDOW
        cmd = f'start "" "{path}" /SILENT /CLOSEAPPLICATIONS /UPDATED=1'
        p = subprocess.Popen(["cmd.exe", "/c", cmd], creationflags=flags, close_fds=True)
    else:
        p = subprocess.Popen([path, "/SILENT", "/CLOSEAPPLICATIONS", "/UPDATED=1"], close_fds=True)
    log(f"installer launched from {path} (launcher pid {p.pid})")
    return p
