# tests/test_updater.py
import json
import threading
import time
from unittest import mock

import pytest

import updater


def _resp(payload):
    """A urllib response mock supporting `with` usage."""
    m = mock.Mock()
    m.read.return_value = json.dumps(payload).encode("utf-8")
    m.__enter__ = mock.Mock(return_value=m)
    m.__exit__ = mock.Mock(return_value=False)
    return m


# ── Asset filtering ────────────────────────────────────────────────────────

def test_pick_download_url_prefers_exe():
    assets = [
        {"name": "README.txt", "browser_download_url": "x"},
        {"name": "portable.zip", "browser_download_url": "zip"},
        {"name": "OdysseusSetup-1.0.5.exe", "browser_download_url": "exe"},
    ]
    assert updater._pick_download_url(assets) == "exe"


def test_pick_download_url_zip_fallback():
    assets = [
        {"name": "Odysseus-portable.zip", "browser_download_url": "zip"},
        {"name": "notes.md", "browser_download_url": "y"},
    ]
    assert updater._pick_download_url(assets) == "zip"


def test_pick_download_url_none_matches():
    assert updater._pick_download_url([]) == ""
    assert updater._pick_download_url(
        [{"name": "notes.md", "browser_download_url": "y"}]
    ) == ""


def test_fetch_release_extracts_download_url(monkeypatch):
    release = {
        "tag_name": "v1.0.6",
        "assets": [{"name": "OdysseusSetup-1.0.6.exe",
                    "browser_download_url": "https://dl/1.0.6.exe"}],
        "html_url": "https://rel",
        "body": "notes",
    }
    monkeypatch.setattr(updater.urllib.request, "urlopen",
                        lambda *a, **k: _resp(release))
    info = updater._fetch_release("Pant0x/odysseus-windows-app", 5)
    assert info["version"] == "1.0.6"
    assert info["download_url"] == "https://dl/1.0.6.exe"


def test_fetch_release_returns_empty_url_when_assetless(monkeypatch):
    release = {
        "tag_name": "v1.1.0",
        "assets": [{"name": "docker-image.txt", "browser_download_url": "u"}],
        "html_url": "https://rel",
        "body": "",
    }
    monkeypatch.setattr(updater.urllib.request, "urlopen",
                        lambda *a, **k: _resp(release))
    info = updater._fetch_release("odysseus-dev/odysseus", 5)
    assert info["download_url"] == ""


def test_fetch_release_returns_none_on_http_error(monkeypatch):
    def boom(*a, **k):
        raise updater.urllib.error.HTTPError("url", 404, "nope", None, None)
    monkeypatch.setattr(updater.urllib.request, "urlopen", boom)
    assert updater._fetch_release("x/y", 5) is None


# ── Tier 1: release selection ──────────────────────────────────────────────

def test_check_for_updates_skips_assetless_releases(monkeypatch):
    monkeypatch.setattr(updater, "CURRENT_VERSION", "1.0.5")
    calls = []

    def fake_fetch(repo, timeout):
        calls.append(repo)
        return {"version": "1.1.0", "download_url": "",
                "release_url": "r", "release_notes": "", "repo": repo}

    monkeypatch.setattr(updater, "_fetch_release", fake_fetch)
    assert updater.check_for_updates() is None
    assert calls == ["Pant0x/odysseus-windows-app", "odysseus-dev/odysseus"]


def test_check_for_updates_prefers_newest_with_asset(monkeypatch):
    monkeypatch.setattr(updater, "CURRENT_VERSION", "1.0.5")

    def fake_fetch(repo, timeout):
        if repo == "Pant0x/odysseus-windows-app":
            return {"version": "1.0.6", "download_url": "https://dl/1.0.6",
                    "release_url": "r1", "release_notes": "", "repo": repo}
        return {"version": "1.1.0", "download_url": "",   # no asset -> skipped
                "release_url": "r2", "release_notes": "", "repo": repo}

    monkeypatch.setattr(updater, "_fetch_release", fake_fetch)
    result = updater.check_for_updates()
    assert result["latest_version"] == "1.0.6"
    assert result["download_url"] == "https://dl/1.0.6"


def test_check_for_updates_none_when_up_to_date(monkeypatch):
    monkeypatch.setattr(updater, "CURRENT_VERSION", "1.0.5")

    def fake_fetch(repo, timeout):
        return {"version": "1.0.5", "download_url": "u",
                "release_url": "r", "release_notes": "", "repo": repo}

    monkeypatch.setattr(updater, "_fetch_release", fake_fetch)
    assert updater.check_for_updates() is None


# ── Tier 2: upstream commit tracking ───────────────────────────────────────

def test_fetch_upstream_commit(monkeypatch):
    payload = {
        "sha": "abc123",
        "commit": {"committer": {"date": "2026-08-01T00:00:00Z"},
                   "message": "feat: something\n\nbody"},
    }
    monkeypatch.setattr(updater.urllib.request, "urlopen",
                        lambda *a, **k: _resp(payload))
    sha, date, msg = updater.fetch_upstream_commit()
    assert sha == "abc123"
    assert date == "2026-08-01T00:00:00Z"
    assert "feat: something" in msg


def test_fetch_upstream_commit_network_failure(monkeypatch):
    def boom(*a, **k):
        raise updater.urllib.error.URLError("down")
    monkeypatch.setattr(updater.urllib.request, "urlopen", boom)
    assert updater.fetch_upstream_commit() is None


def test_upstream_state_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(
        updater, "_upstream_state_path",
        lambda: str(tmp_path / "current_commit.json"),
    )
    updater.save_upstream_state("sha-old", "2026-07-01T00:00:00Z")
    assert updater.load_upstream_state()["sha"] == "sha-old"
    # second save keeps prior fields
    updater.save_upstream_state("sha-new", "2026-08-01T00:00:00Z")
    state = updater.load_upstream_state()
    assert state["sha"] == "sha-new"
    assert state["checked_at"] == "2026-08-01T00:00:00Z"


def test_check_upstream_source_first_run_not_behind(tmp_path, monkeypatch):
    monkeypatch.setattr(
        updater, "_upstream_state_path",
        lambda: str(tmp_path / "current_commit.json"),
    )
    payload = {
        "sha": "sha1",
        "commit": {"committer": {"date": "d"}, "message": "m"},
    }
    monkeypatch.setattr(updater.urllib.request, "urlopen",
                        lambda *a, **k: _resp(payload))
    result = updater.check_upstream_source()
    assert result["behind"] is False
    assert updater.load_upstream_state()["sha"] == "sha1"


def test_check_upstream_source_behind_with_count(tmp_path, monkeypatch):
    monkeypatch.setattr(
        updater, "_upstream_state_path",
        lambda: str(tmp_path / "current_commit.json"),
    )
    updater.save_upstream_state("oldsha", "2026-07-01T00:00:00Z")
    responses = [
        _resp({"sha": "newsha",
               "commit": {"committer": {"date": "2026-08-01T00:00:00Z"},
                          "message": "feat: x"}}),
        _resp({"ahead_by": 3, "status": "ahead"}),
    ]
    monkeypatch.setattr(updater.urllib.request, "urlopen",
                        lambda *a, **k: responses.pop(0))
    result = updater.check_upstream_source()
    assert result["behind"] is True
    assert result["new_commits"] == 3
    # state advanced to the new head
    assert updater.load_upstream_state()["sha"] == "newsha"


def test_check_upstream_source_behind_without_count(tmp_path, monkeypatch):
    monkeypatch.setattr(
        updater, "_upstream_state_path",
        lambda: str(tmp_path / "current_commit.json"),
    )
    updater.save_upstream_state("oldsha", "2026-07-01T00:00:00Z")

    def fake_urlopen(*a, **k):
        url = a[0].full_url if hasattr(a[0], "full_url") else str(a[0])
        if "compare" in url:
            raise updater.urllib.error.HTTPError(url, 404, "nope", None, None)
        return _resp({"sha": "newsha",
                      "commit": {"committer": {"date": "d"}, "message": "m"}})

    monkeypatch.setattr(updater.urllib.request, "urlopen", fake_urlopen)
    result = updater.check_upstream_source()
    assert result["behind"] is True
    assert result["new_commits"] is None


# ── Concurrency: single check in flight ────────────────────────────────────

def test_check_and_notify_drops_overlapping_runs(monkeypatch):
    entered = threading.Event()
    release_finished = threading.Event()

    def slow_check():
        entered.set()
        release_finished.wait(2)
        return None

    monkeypatch.setattr(updater, "check_for_updates", slow_check)
    monkeypatch.setattr(updater, "check_upstream_source", lambda: None)
    dialogs = []
    monkeypatch.setattr(updater, "_show_dialog_on_ui_thread",
                        lambda b: dialogs.append(b))

    t1 = threading.Thread(target=lambda: updater.check_and_notify(background=True))
    t1.start()
    assert entered.wait(2), "first check never started"
    # second call while the first is still running must be dropped
    updater.check_and_notify(background=True)
    release_finished.set()
    t1.join(2)

    assert len(dialogs) == 0
    assert not t1.is_alive(), "first check did not finish"
