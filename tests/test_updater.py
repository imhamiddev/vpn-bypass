import hashlib
import io

import pytest

from account_cleaner import updater


class FakeResp(io.BytesIO):
    def __init__(self, data: bytes):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def payload(tag="v9.9.9", **over):
    d = {
        "tag_name": tag, "draft": False, "prerelease": False, "body": "notes",
        "assets": [
            {"name": "AccountRecordCleaner.exe", "browser_download_url": "http://x/app.exe"},
            {"name": "SHA256SUMS.txt", "browser_download_url": "http://x/sums"},
        ],
    }
    d.update(over)
    return d


def test_version_parsing_and_comparison():
    assert updater.parse_version("v1.10.2") == (1, 10, 2)
    assert updater.is_newer("1.10.0", "1.9.9")
    assert not updater.is_newer("1.2.0", "1.2.0")
    assert not updater.is_newer("garbage", "1.0.0")


def test_parse_release_skips_drafts_prereleases_and_missing_exe():
    assert updater.parse_release(payload(draft=True)) is None
    assert updater.parse_release(payload(prerelease=True)) is None
    assert updater.parse_release(payload(assets=[])) is None
    rel = updater.parse_release(payload())
    assert rel.version == "9.9.9" and rel.url.endswith("app.exe")


def test_check_latest_returns_newer_only():
    import json

    def opener(url, accept=""):
        return FakeResp(json.dumps(payload("v9.9.9")).encode())

    assert updater.check_latest(opener).version == "9.9.9"

    def same(url, accept=""):
        return FakeResp(json.dumps(payload("v" + updater.__version__)).encode())

    assert updater.check_latest(same) is None


def test_check_latest_wraps_network_errors():
    def boom(url, accept=""):
        raise OSError("offline")

    with pytest.raises(updater.UpdateError):
        updater.check_latest(boom)


def test_expected_hash_parsing():
    text = "ABC123  AccountRecordCleaner.exe\nfff  AccountRecordCleaner-cli.exe\n"
    assert updater.expected_hash(text) == "abc123"
    assert updater.expected_hash("nothing here") is None


def _release():
    return updater.Release("9.9.9", "http://x/app.exe", "http://x/sums")


def test_download_verifies_checksum(tmp_path):
    data = b"MZ" + b"\0" * 200_000
    good = hashlib.sha256(data).hexdigest()

    def opener(url, accept=""):
        if url.endswith("sums"):
            return FakeResp(f"{good}  AccountRecordCleaner.exe\n".encode())
        return FakeResp(data)

    seen = []
    path = updater.download(_release(), tmp_path, lambda d, t: seen.append((d, t)), opener)
    assert path.read_bytes() == data and seen[-1][0] == len(data)


def test_download_rejects_bad_checksum_and_cleans_up(tmp_path):
    data = b"MZ" + b"\0" * 200_000

    def opener(url, accept=""):
        if url.endswith("sums"):
            return FakeResp(b"deadbeef  AccountRecordCleaner.exe\n")
        return FakeResp(data)

    with pytest.raises(updater.UpdateError, match="Checksum"):
        updater.download(_release(), tmp_path, opener=opener)
    assert not list(tmp_path.glob("*.exe"))


def test_swap_script_waits_for_pid_and_relaunches(tmp_path):
    script = updater.build_swap_script(tmp_path / "new.exe", tmp_path / "app.exe", 4242)
    assert "PID eq 4242" in script
    assert script.index("move /Y") < script.index("start \"\"")


def test_install_refuses_when_not_frozen(tmp_path):
    with pytest.raises(updater.UpdateError):
        updater.install(tmp_path / "x.exe")
