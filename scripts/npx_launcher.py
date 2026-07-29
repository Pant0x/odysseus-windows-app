"""Wrapper that launches npx without creating a console window on Windows.

Usage: python npx_launcher.py <npx_args...>

Passes all args through to npx, suppresses the console window using
CREATE_NO_WINDOW flag.
"""
import subprocess
import sys

if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(0)
    args = [sys.argv[1]] + sys.argv[2:]
    proc = subprocess.Popen(
        args,
        stdin=sys.stdin,
        stdout=sys.stdout,
        stderr=sys.stderr,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        proc.wait()
    sys.exit(proc.returncode)
