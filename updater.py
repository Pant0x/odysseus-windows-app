# updater.py
"""Dual-tier updater for the Windows desktop app: checks the fork's GitHub
releases (Tier 1) and tracks upstream commits on odysseus-dev/odysseus (Tier 2).

SAFETY: a frozen EXE runs Python from the PyInstaller archive and the fork has
diverged from upstream, so upstream source NEVER auto-applies at runtime —
that would produce a broken mixed-version app. scripts/sync_upstream.py
reports the drift for the maintainer to merge on the dev machine.
"""
import json
import logging
import os
import queue
import ssl
import sys
import threading
import tkinter as tk
import urllib.request
import urllib.error
from packaging.version import Version

UPSTREAM_REPO = "odysseus-dev/odysseus"
CUSTOM_REPO_DEFAULT = "Pant0x/odysseus-windows-app"
CUSTOM_REPO = os.environ.get("ODYSSEUS_UPDATE_REPO", CUSTOM_REPO_DEFAULT).strip()
# Single source of truth — APP_VERSION lives in src/constants.py so a release
# bump can never desync the updater's "current version".
from src.constants import APP_VERSION as CURRENT_VERSION

logger = logging.getLogger("updater")

# Only one check at a time (12h timer, startup check, manual tray click all
# funnel through check_and_notify); drop duplicates instead of stacking dialogs.
_check_lock = threading.Lock()

# Tk isn't thread-safe, so every dialog is queued and run on one dedicated
# daemon thread instead of letting workers touch Tk directly.
_ui_queue = None
_ui_thread = None


def _start_ui_dispatcher():
    """Ensure the single dialog-owning thread is running."""
    global _ui_queue, _ui_thread
    if _ui_thread is not None and _ui_thread.is_alive():
        return
    _ui_queue = queue.Queue()

    def _worker():
        while True:
            fn = _ui_queue.get()
            if fn is None:
                return
            try:
                fn()
            except Exception:
                logger.exception("update dialog failed")

    _ui_thread = threading.Thread(
        target=_worker, daemon=True, name="odysseus-update-ui"
    )
    _ui_thread.start()


def _show_dialog_on_ui_thread(builder):
    """Queue a dialog builder onto the single UI thread."""
    _start_ui_dispatcher()
    _ui_queue.put(builder)


def _get_dialog_icon_path():
    """Bundled desktop icon path, frozen-build aware (None if missing)."""
    try:
        if getattr(sys, "frozen", False):
            base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.executable)))
        else:
            base = os.path.dirname(os.path.abspath(__file__))
        candidate = os.path.join(base, "static", "icons", "desktop_icon.ico")
        if os.path.isfile(candidate):
            return candidate
    except Exception:
        pass
    return None


def _apply_dialog_icon(dialog):
    """Set the dialog icon to the desktop icon (best effort)."""
    icon_path = _get_dialog_icon_path()
    if not icon_path:
        return
    try:
        dialog.iconbitmap(icon_path)
        dialog.iconbitmap(default=icon_path)
    except Exception:
        pass


def _pick_download_url(assets):
    """Prefer .exe, then .zip, then 'portable' assets; '' if none match."""
    exe = zip_ = portable = ""
    for asset in assets or []:
        name = str(asset.get("name", "")).lower()
        if name.endswith(".exe") and not exe:
            exe = asset.get("browser_download_url", "")
        elif name.endswith(".zip") and not zip_:
            zip_ = asset.get("browser_download_url", "")
        elif "portable" in name and not portable:
            portable = asset.get("browser_download_url", "")
    return exe or zip_ or portable


def _fetch_release(repo: str, timeout: int):
    """Fetch latest release metadata for a repo, or None on any failure."""
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    try:
        ctx = ssl.create_default_context()
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Odysseus-Updater/1.0", "Accept": "application/vnd.github.v3+json"},
        )
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.HTTPError, urllib.error.URLError, ssl.SSLError, OSError, json.JSONDecodeError):
        return None

    tag = (data.get("tag_name") or "").lstrip("vV")
    if not tag:
        return None

    download_url = _pick_download_url(data.get("assets", []))

    return {
        "version": tag,
        "download_url": download_url,
        "release_url": data.get("html_url", ""),
        "release_notes": (data.get("body") or "")[:2000],
        "repo": repo,
    }


# Tier 2: upstream commit tracking (informational)

def fetch_upstream_commit(owner: str = "odysseus-dev", repo: str = "odysseus",
                          branch: str = "main", timeout: int = 10):
    """Fetch the latest upstream commit: returns (sha, date, message)."""
    url = f"https://api.github.com/repos/{owner}/{repo}/commits/{branch}"
    try:
        ctx = ssl.create_default_context()
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Odysseus-Updater/1.0", "Accept": "application/vnd.github.v3+json"},
        )
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return (
            data.get("sha") or "",
            data.get("commit", {}).get("committer", {}).get("date", ""),
            (data.get("commit", {}).get("message") or "")[:80],
        )
    except (urllib.error.HTTPError, urllib.error.URLError, ssl.SSLError,
            OSError, json.JSONDecodeError):
        return None


def _upstream_state_path():
    """Path of the persisted last-seen SHA (lives with all app data)."""
    from src.constants import DATA_DIR
    return os.path.join(DATA_DIR, "current_commit.json")


def load_upstream_state():
    """Return the persisted upstream state dict ({} if none)."""
    try:
        with open(_upstream_state_path(), encoding="utf-8") as fh:
            state = json.load(fh)
        return state if isinstance(state, dict) else {}
    except Exception:
        return {}


def save_upstream_state(sha: str, date: str):
    """Atomically persist the last-seen upstream SHA."""
    try:
        path = _upstream_state_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        state = load_upstream_state()
        state.update({"sha": sha, "checked_at": date})
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2)
        os.replace(tmp, path)
    except Exception as e:
        logger.debug("Failed to persist upstream state: %s", e)


def check_upstream_source(timeout: int = 5):
    """Compare upstream main to the persisted SHA; persists the new SHA."""
    info = fetch_upstream_commit(timeout=timeout)
    if not info or not info[0]:
        return None
    sha, date, message = info
    old = load_upstream_state().get("sha")
    result = {
        "behind": bool(old) and old != sha,
        "new_commits": None,
        "sha": sha,
        "date": date,
        "message": message,
    }
    if old and old != sha:
        try:
            compare_url = (
                "https://api.github.com/repos/odysseus-dev/odysseus/compare/"
                f"{old}...main"
            )
            ctx = ssl.create_default_context()
            req = urllib.request.Request(
                compare_url,
                headers={"User-Agent": "Odysseus-Updater/1.0", "Accept": "application/vnd.github.v3+json"},
            )
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
                cmp_data = json.loads(resp.read().decode("utf-8"))
            result["new_commits"] = int(cmp_data.get("ahead_by") or 0) or None
        except Exception:
            result["new_commits"] = None
    # TODO: we burn a second API call here on every check; if GH starts
    # rate-limiting us this is the first thing to gate behind the 12h timer.
    save_upstream_state(sha, date)
    return result


def check_for_updates(timeout: int = 10):
    """Check all configured repos; return info for the newest version or None."""
    repos = []
    if CUSTOM_REPO:
        repos.append(CUSTOM_REPO)
    repos.append(UPSTREAM_REPO)

    best = None
    for repo in repos:
        info = _fetch_release(repo, timeout)
        if info is None:
            continue
        if not info["download_url"]:
            logger.info(
                "Skipping %s release %s: no Windows installer asset",
                repo, info["version"],
            )
            continue
        try:
            v = Version(info["version"])
            if v <= Version(CURRENT_VERSION):
                continue
            if best is None or v > Version(best["version"]):
                best = info
        except Exception:
            continue

    if best is None:
        return None

    return {
        "latest_version": best["version"],
        "current_version": CURRENT_VERSION,
        "release_url": best["release_url"],
        "download_url": best["download_url"],
        "release_notes": best["release_notes"],
    }


def show_update_dialog(update_info: dict):
    """tkinter dialog telling the user an update is available."""
    try:
        dialog = tk.Tk()
        dialog.title("Update Available")
        dialog.configure(bg="#1a1c23")
        dialog.config(highlightbackground="#e06c75", highlightcolor="#e06c75", highlightthickness=1)
        dialog.resizable(False, False)
        _apply_dialog_icon(dialog)

        w, h = 420, 260
        ws = dialog.winfo_screenwidth()
        hs = dialog.winfo_screenheight()
        x = (ws - w) // 2
        y = (hs - h) // 2
        dialog.geometry(f"{w}x{h}+{x}+{y}")

        header = tk.Label(
            dialog, text="Update Available",
            font=("Segoe UI", 16, "bold"), bg="#1a1c23", fg="#e06c75"
        )
        header.pack(pady=(20, 4))

        info = tk.Label(
            dialog,
            text=f"Version {update_info['latest_version']} is now available.\nYou have {update_info['current_version']}.",
            font=("Segoe UI", 10),
            bg="#1a1c23",
            fg="#d1d4e0",
            justify="center",
        )
        info.pack(pady=(4, 8))

        notes = update_info.get("release_notes", "")
        if notes:
            notes_text = notes[:300] + ("..." if len(notes) > 300 else "")
            notes_label = tk.Label(
                dialog,
                text=notes_text,
                font=("Segoe UI", 8),
                bg="#1a1c23",
                fg="#5c6370",
                wraplength=360,
                justify="left",
            )
            notes_label.pack(pady=(0, 10), padx=20)

        upstream = update_info.get("upstream")
        if upstream and upstream.get("behind"):
            count = upstream.get("new_commits")
            count_txt = f"{count} new" if count else "New"
            upstream_label = tk.Label(
                dialog,
                text=f"Core source: {count_txt} upstream commit(s) since your base.",
                font=("Segoe UI", 8),
                bg="#1a1c23",
                fg="#61afef",
            )
            upstream_label.pack(pady=(0, 6))

        btn_frame = tk.Frame(dialog, bg="#1a1c23")
        btn_frame.pack(pady=(4, 16))

        def on_download():
            import webbrowser
            url = update_info.get("download_url") or update_info.get("release_url", "")
            if url:
                webbrowser.open(url)
            dialog.destroy()

        def on_later():
            dialog.destroy()

        download_btn = tk.Button(
            btn_frame, text="Download Update", font=("Segoe UI", 10, "bold"),
            bg="#e06c75", fg="#ffffff", activebackground="#c75f68", activeforeground="#ffffff",
            relief="flat", padx=16, pady=4, cursor="hand2", command=on_download
        )
        download_btn.pack(side="left", padx=(0, 8))

        later_btn = tk.Button(
            btn_frame, text="Later", font=("Segoe UI", 10),
            bg="#3b4048", fg="#d1d4e0", activebackground="#4a4f58", activeforeground="#d1d4e0",
            relief="flat", padx=16, pady=4, cursor="hand2", command=on_later
        )
        later_btn.pack(side="left")

        dialog.attributes("-topmost", True)
        dialog.mainloop()
    except Exception:
        pass


def check_and_notify(background: bool = False):
    """Run both tiers and notify the user (silently when background=True)."""
    # TODO: retry once on 429 — the release API occasionally rate-limits us
    # right after a manual click + the 12h timer firing together.
    if not _check_lock.acquire(blocking=False):
        logger.info("update check already in flight — skipping duplicate")
        return
    try:
        result = check_for_updates()
        upstream = check_upstream_source()
        if upstream and upstream.get("behind"):
            logger.info(
                "upstream core behind by %s commits (head %s)",
                upstream.get("new_commits"), upstream.get("sha", "")[:12],
            )
        if result:
            if upstream and upstream.get("behind"):
                result["upstream"] = upstream
            _show_dialog_on_ui_thread(lambda: show_update_dialog(result))
        elif not background:
            _show_dialog_on_ui_thread(_show_no_updates_dialog)
    finally:
        _check_lock.release()


def _show_no_updates_dialog():
    """Dialog for a manual check when everything is current."""
    try:
        dialog = tk.Tk()
        dialog.title("No Updates")
        dialog.configure(bg="#1a1c23")
        dialog.config(highlightbackground="#e06c75", highlightcolor="#e06c75", highlightthickness=1)
        dialog.resizable(False, False)
        _apply_dialog_icon(dialog)

        w, h = 300, 120
        ws = dialog.winfo_screenwidth()
        hs = dialog.winfo_screenheight()
        x = (ws - w) // 2
        y = (hs - h) // 2
        dialog.geometry(f"{w}x{h}+{x}+{y}")

        tk.Label(
            dialog, text="You're up to date!",
            font=("Segoe UI", 14, "bold"), bg="#1a1c23", fg="#98c379"
        ).pack(pady=(24, 4))
        tk.Label(
            dialog, text=f"Odysseus {CURRENT_VERSION} is the latest version.",
            font=("Segoe UI", 10), bg="#1a1c23", fg="#d1d4e0"
        ).pack(pady=(4, 12))

        ok_btn = tk.Button(
            dialog, text="OK", font=("Segoe UI", 10, "bold"),
            bg="#3b4048", fg="#d1d4e0", activebackground="#4a4f58", activeforeground="#d1d4e0",
            relief="flat", padx=20, pady=4, cursor="hand2", command=dialog.destroy
        )
        ok_btn.pack(pady=(4, 16))

        dialog.attributes("-topmost", True)
        dialog.mainloop()
    except Exception:
        pass
