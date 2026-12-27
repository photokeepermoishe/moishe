import io, json
from pk import updater

REL = {"tag_name": "v1.7", "assets": [{"name": "PhotoKeeper-Setup.exe", "browser_download_url": "https://example/x.exe"}]}


class R(io.BytesIO):
    headers = {}
    def __enter__(self): return self
    def __exit__(self, *a): pass


def test_parse():
    assert updater.parse_release(REL) == (7, "https://example/x.exe", 0, "")
    assert updater.parse_release({"tag_name": "v1.7", "assets": []}) is None
    assert updater.parse_release({"tag_name": "beta"}) is None


def test_check_newer_and_not():
    op = lambda req, timeout=0: R(json.dumps(REL).encode())
    assert updater.check("a/b", current=3, opener=op) == (7, "https://example/x.exe", 0, "")
    assert updater.check("a/b", current=7, opener=op) is None


def test_download_rejects_tiny():
    import pytest
    with pytest.raises(IOError):
        updater.download("https://example/x.exe", opener=lambda req, timeout=0: R(b"oops"))
    p = updater.download("https://example/x.exe", opener=lambda req, timeout=0: R(b"x" * 1_500_000))
    import os; assert os.path.getsize(p) == 1_500_000
    with pytest.raises(IOError):  # short download is rejected even if over 1 MB
        updater.download('u', opener=lambda req, timeout=0: R(b'x' * 1_200_000), expected=1_500_000, tries=2)


def test_digest_checked():
    import hashlib, pytest
    data = b"y" * 1_200_000
    good = "sha256:" + hashlib.sha256(data).hexdigest()
    assert updater.download("https://example/x", opener=lambda req, timeout=0: R(data), digest=good, tries=1)
    with pytest.raises(IOError):
        updater.download("https://example/x", opener=lambda req, timeout=0: R(data), digest="sha256:" + "0" * 64, tries=1)


def test_installer_command_is_plain_argument_list():
    cmd = updater.installer_command(r"C:\Temp\pk_update_x\PhotoKeeper-Setup.exe")
    assert cmd[0].endswith("PhotoKeeper-Setup.exe") and "cmd" not in cmd[0].lower() and "/UPDATED=1" in cmd
    assert not any('"' in c for c in cmd)  # embedded quotes were what broke the launch on Windows
