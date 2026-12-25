import io, json
from pk import updater

REL = {"tag_name": "v1.7", "assets": [{"name": "PhotoKeeper-Setup.exe", "browser_download_url": "https://example/x.exe"}]}


class R(io.BytesIO):
    headers = {}
    def __enter__(self): return self
    def __exit__(self, *a): pass


def test_parse():
    assert updater.parse_release(REL) == (7, "https://example/x.exe", 0)
    assert updater.parse_release({"tag_name": "v1.7", "assets": []}) is None
    assert updater.parse_release({"tag_name": "beta"}) is None


def test_check_newer_and_not():
    op = lambda req, timeout=0: R(json.dumps(REL).encode())
    assert updater.check("a/b", current=3, opener=op) == (7, "https://example/x.exe", 0)
    assert updater.check("a/b", current=7, opener=op) is None


def test_download_rejects_tiny():
    import pytest
    with pytest.raises(IOError):
        updater.download("https://example/x.exe", opener=lambda req, timeout=0: R(b"oops"))
    p = updater.download("https://example/x.exe", opener=lambda req, timeout=0: R(b"x" * 1_500_000))
    import os; assert os.path.getsize(p) == 1_500_000
    with pytest.raises(IOError):  # short download is rejected even if over 1 MB
        updater.download('u', opener=lambda req, timeout=0: R(b'x' * 1_200_000), expected=1_500_000, tries=2)
