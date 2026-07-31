# updater.py
"""GitHub release update checker for Odysseus.

Checks the configured custom repo (ODYSSEUS_UPDATE_REPO) AND the upstream
repo (odysseus-dev/odysseus).  Whichever has the highest version wins.
Presents a single unified update dialog — no mention of which repo the
release came from.
"""
import json
import os
import ssl
import sys
import tkinter as tk
import urllib.request
import urllib.error
from packaging.version import Version

UPSTREAM_REPO = "odysseus-dev/odysseus"
CUSTOM_REPO_DEFAULT = "Pant0x/odysseus-windows-app"
CUSTOM_REPO = os.environ.get("ODYSSEUS_UPDATE_REPO", CUSTOM_REPO_DEFAULT).strip()
# Single source of truth: APP_VERSION lives in src/constants.py. Importing it
# here means a release bump can never silently desync the updater's "current
# version" (which would make users see stale "update available" dialogs or
# wrongly claim they're up to date).
from src.constants import APP_VERSION as CURRENT_VERSION


def _get_dialog_icon_path():
    """Resolve the bundled desktop icon, frozen-build aware.

    In source runs the icon lives at <repo>/static/icons/desktop_icon.ico; in
    the frozen EXE it is inside PyInstaller's _MEIPASS extraction (bundled via
    --add-data "static;static"). Returns None when the icon is missing so the
    dialog can fall back to the default window icon.
    """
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
    """Set the dialog window icon to the Odysseus desktop icon (best effort)."""
    icon_path = _get_dialog_icon_path()
    if not icon_path:
        return
    try:
        dialog.iconbitmap(icon_path)
        dialog.iconbitmap(default=icon_path)
    except Exception:
        pass


def _fetch_release(repo: str, timeout: int):
    """Fetch the latest release metadata from a GitHub repo.

    Returns a dict with version info, or None on failure.
    """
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

    assets = data.get("assets", [])
    download_url = ""
    for asset in assets:
        name = asset.get("name", "")
        if name.endswith(".exe") or name.endswith(".zip") or "portable" in name.lower():
            download_url = asset.get("browser_download_url", "")
            break

    return {
        "version": tag,
        "download_url": download_url,
        "release_url": data.get("html_url", ""),
        "release_notes": (data.get("body") or "")[:2000],
        "repo": repo,
    }


def check_for_updates(timeout: int = 10):
    """Check all configured repos and return info for the newest version.

    Returns dict or None if already up-to-date or all checks fail.
    """
    repos = []
    if CUSTOM_REPO:
        repos.append(CUSTOM_REPO)
    repos.append(UPSTREAM_REPO)

    best = None
    for repo in repos:
        info = _fetch_release(repo, timeout)
        if info is None:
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
    """Show a unified tkinter dialog informing the user about an available update."""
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
    """Check for updates and show a dialog if a newer version is available.

    Args:
        background: If True, runs silently (no dialog if up-to-date or on error).
                    If False, always shows a result dialog.
    """
    result = check_for_updates()
    if result:
        show_update_dialog(result)
    elif not background:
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
