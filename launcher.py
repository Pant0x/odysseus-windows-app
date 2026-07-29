"""Standalone Windows portable launcher for Odysseus.

Features:
  - No CMD window (--noconsole + NullWriter + Win32 FreeConsole)
  - System tray with minimize-to-tray on close (pystray)
  - Background server stays running when window is hidden
  - Single-instance enforcement via named mutex
  - Dynamic port fallback if the default port is occupied
  - Clean subprocess termination on exit
  - Dual-repo auto-updater (custom fork + upstream)
  - Automatic startup check every 12 hours
"""

import os
import sys
import threading
import time


class NullWriter:
    """Swallows all writes — replaces stdout/stderr in frozen mode."""
    def write(self, text):
        pass

    def flush(self):
        pass

    def isatty(self):
        return False


if getattr(sys, 'frozen', False):
    sys.stdout = NullWriter()
    sys.stderr = NullWriter()
    try:
        import ctypes
        ctypes.windll.kernel32.FreeConsole()
    except Exception:
        pass


_MUTEX_NAME = "Global\\Odysseus-Desktop-App-1.0"
_SHOW_PORT = 17899
_MIN_PORT = 7000
_MAX_PORT = 7999


def try_claim_mutex():
    """Claim the single-instance named mutex.

    Returns True if this is the first instance, False if another is running.
    """
    try:
        import ctypes
        handle = ctypes.windll.kernel32.CreateMutexW(None, True, _MUTEX_NAME)
        if ctypes.GetLastError() == 183:
            ctypes.windll.kernel32.CloseHandle(handle)
            return False
        return True
    except Exception:
        return True


def signal_existing_instance():
    """Tell the running instance to show its window via localhost HTTP."""
    try:
        import urllib.request
        urllib.request.urlopen(f"http://127.0.0.1:{_SHOW_PORT}/", timeout=2)
    except Exception:
        pass


def find_available_port(host, preferred, min_port=_MIN_PORT, max_port=_MAX_PORT):
    """Probe ports from preferred upward, return the first available.

    If no port in the range is free, return preferred (uvicorn will fail
    with a clear error).
    """
    import socket
    for port in range(preferred, max_port + 1):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    return preferred


def kill_child_processes():
    """Terminate all child processes of the current process (Windows)."""
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x0001, False, os.getpid())
        if handle:
            kernel32.TerminateProcess(handle, 0)
            kernel32.CloseHandle(handle)
    except Exception:
        pass


def _show_window():
    """Show the webview window (called from show-server or tray)."""
    if _window_ref is not None:
        try:
            _window_ref.show()
        except Exception:
            pass


def start_show_server():
    """HTTP server that shows the window when a second instance signals us."""
    try:
        from http.server import HTTPServer, BaseHTTPRequestHandler

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                _show_window()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *a):
                pass

        server = HTTPServer(("127.0.0.1", _SHOW_PORT), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
    except Exception:
        pass


def wait_for_server(url, timeout=60):
    """Poll the server health endpoint until it responds."""
    import urllib.request

    for _ in range(timeout):
        try:
            urllib.request.urlopen(f"{url}/api/health", timeout=2)
            return True
        except Exception:
            time.sleep(1)
    return False


def get_icon_path():
    """Return the absolute path to the desktop_icon.ico file."""
    try:
        if getattr(sys, 'frozen', False):
            base = sys._MEIPASS
        else:
            base = os.path.dirname(os.path.abspath(__file__))
        candidate = os.path.join(base, "static", "icons", "desktop_icon.ico")
        if os.path.isfile(candidate):
            return candidate
    except Exception:
        pass
    return None


def get_tray_icon_path():
    """Return the absolute path to the tray icon (icon-512.png)."""
    try:
        if getattr(sys, 'frozen', False):
            base = sys._MEIPASS
        else:
            base = os.path.dirname(os.path.abspath(__file__))
        candidate = os.path.join(base, "static", "icons", "icon-512.png")
        if os.path.isfile(candidate):
            return candidate
    except Exception:
        pass
    return None


# ── Auto-start (Windows Run key) ──────────────────────────────

def _get_exe_path():
    """Return the path to the running executable."""
    if getattr(sys, 'frozen', False):
        return sys.executable
    return os.path.abspath(__file__)


def _is_auto_start():
    """Check whether the app is registered for auto-start."""
    try:
        import winreg
        k = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0, winreg.KEY_READ,
        )
        v, _ = winreg.QueryValueEx(k, "Odysseus")
        winreg.CloseKey(k)
        return v == _get_exe_path()
    except Exception:
        return False


def _set_auto_start(enabled):
    """Enable or disable Windows auto-start for the current user."""
    try:
        import winreg
        k = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0, winreg.KEY_SET_VALUE,
        )
        if enabled:
            winreg.SetValueEx(k, "Odysseus", 0, winreg.REG_SZ, _get_exe_path())
        else:
            try:
                winreg.DeleteValue(k, "Odysseus")
            except FileNotFoundError:
                pass
        winreg.CloseKey(k)
    except Exception:
        pass


# ── System tray (pystray) ─────────────────────────────────────

def setup_system_tray(url):
    """Run the pystray system-tray icon loop (blocks until Exit clicked)."""

    def _tray_log(msg):
        try:
            log = os.path.join(os.environ.get('TEMP', '.'), 'odysseus_tray.log')
            with open(log, 'a', encoding='utf-8') as f:
                f.write(f"{time.strftime('%H:%M:%S')} {msg}\n")
        except Exception:
            pass

    _tray_log("=== tray setup start ===")
    try:
        import pystray
        from PIL import Image, ImageDraw
        _tray_log("imports ok")
    except Exception as e:
        _tray_log(f"IMPORT FAILED: {e}")
        return

    image = None
    try:
        icon_path = get_tray_icon_path()
        _tray_log(f"icon_path={icon_path}")
        if icon_path and os.path.isfile(icon_path):
            img = Image.open(icon_path)
            _tray_log(f"opened {img.size} {img.mode}")
            image = img.resize((64, 64), Image.LANCZOS)
            _tray_log("resized to 64x64")
        else:
            _tray_log("no icon path found")
    except Exception as e:
        _tray_log(f"image load failed: {e}")

    if image is None:
        image = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
        dc = ImageDraw.Draw(image)
        dc.ellipse([2, 2, 62, 62], fill=(224, 108, 117, 255))
        _tray_log("fallback red circle")

    def on_open(icon, item):
        _show_window()

    def on_auto_start(icon, item):
        enabled = not _is_auto_start()
        _set_auto_start(enabled)

    def on_update(icon, item):
        threading.Thread(target=check_and_notify, args=(False,), daemon=True).start()

    def on_exit(icon, item):
        global _exit
        _exit = True
        icon.stop()

    menu = (
        pystray.MenuItem('Open Odysseus', on_open, default=True),
        pystray.MenuItem('Launch on Startup', on_auto_start, checked=lambda _: _is_auto_start()),
        pystray.MenuItem('Check for Updates', on_update),
        pystray.MenuItem('Exit', on_exit),
    )

    _tray_log("calling icon.run()")
    try:
        tray_icon = pystray.Icon("Odysseus", image, "Odysseus", menu)
        tray_icon.run()
        _tray_log("icon.run() returned")
    except Exception as e:
        _tray_log(f"TRAY FAILED: {e}")
        import traceback
        _tray_log(traceback.format_exc())
        return

    kill_child_processes()
    os._exit(0)


# ── Auto-update timer (every 12 hours) ───────────────────────

def _start_auto_update_timer():
    """Check for updates every 12 hours in a background daemon thread."""
    def _loop():
        while True:
            time.sleep(12 * 3600)
            try:
                check_and_notify(True)
            except Exception:
                pass

    threading.Thread(target=_loop, daemon=True).start()


_window_ref = None
_exit = False


def _on_closing(window):
    """Minimize to tray instead of closing when X is clicked."""
    if not _exit:
        try:
            window.native.Hide()
        except Exception:
            pass
        return False
    return True


def open_webview(url):
    """Create and start the webview window."""
    global _window_ref
    import webview

    if not wait_for_server(url):
        return
    try:
        icon_path = get_icon_path()
        _window_ref = webview.create_window(
            "Odysseus",
            url,
            width=1280,
            height=800,
            min_size=(900, 600),
            resizable=True,
            text_select=True,
        )
        _window_ref.events.closing += _on_closing
        webview.start(private_mode=False, gui='edgechromium', icon=icon_path)
    except Exception as e:
        import logging
        logging.error("Failed to open webview: %s", e)


def main_loop(url):
    """Block forever — window hides on close, never destroyed."""
    open_webview(url)


# ── Backward-compatible aliases (used by tests) ──────────────

def create_tray_image():
    """Create a 64x64 tray icon image (PIL)."""
    from PIL import Image, ImageDraw
    img = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
    dc = ImageDraw.Draw(img)
    dc.ellipse([2, 2, 62, 62], fill=(224, 108, 117, 255))
    return img


def on_open_browser(icon, item, url):
    """Open the app in the default browser (tray menu callback)."""
    import webbrowser
    webbrowser.open(url)


def on_exit(icon, item):
    """Exit the app from the tray menu."""
    global _exit
    _exit = True
    icon.stop()


def open_browser(url, splash_root=None, delay=3.5):
    """Open the app URL in the default browser."""
    import webbrowser
    if splash_root is not None:
        try:
            splash_root.after(100, splash_root.destroy)
        except Exception:
            pass
    time.sleep(delay)
    webbrowser.open(url)


if __name__ == "__main__":
    bind_host = os.getenv("APP_BIND", "127.0.0.1")
    preferred_port = int(os.getenv("APP_PORT", "7000"))

    if getattr(sys, 'frozen', False):
        if not try_claim_mutex():
            signal_existing_instance()
            sys.exit(0)

    import uvicorn
    from app import app
    from updater import check_and_notify

    if getattr(sys, 'frozen', False):
        bind_port = find_available_port(bind_host, preferred_port)
        if bind_port != preferred_port:
            import logging
            logging.warning(
                "Port %d was busy — using port %d instead", preferred_port, bind_port
            )

        url = f"http://{bind_host}:{bind_port}"
        start_show_server()

        t = threading.Thread(
            target=uvicorn.run,
            args=(app,),
            kwargs={"host": bind_host, "port": bind_port, "log_level": "warning"},
            daemon=False,
        )
        t.start()

        _start_auto_update_timer()
        threading.Thread(target=check_and_notify, args=(True,), daemon=True).start()
        threading.Thread(target=setup_system_tray, args=(url,), daemon=False).start()
        main_loop(url)
    else:
        uvicorn.run(app, host=bind_host, port=preferred_port, log_level="info")
