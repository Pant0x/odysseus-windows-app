#!/usr/bin/env python3
"""Read-only upstream sync helper for developers (SOURCE mode only).

Fetches upstream main and reports how far the local fork has drifted,
without merging, checking out, or touching the working tree. Run it on the
development machine (this repo is a git worktree there); it must never run
inside the packaged app — frozen installs have no git repo to update.

Usage:
    python scripts/sync_upstream.py            # git fetch + drift report
    python scripts/sync_upstream.py --dry-run  # report only, no fetch
"""
import argparse
import subprocess
import sys
from pathlib import Path


def run(cmd, cwd):
    try:
        return subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, timeout=120
        )
    except (subprocess.TimeoutExpired, OSError) as e:
        print(f"[!] failed to run {' '.join(cmd)}: {e}")
        return None


def count_of(result):
    try:
        return int(result.stdout.strip())
    except (AttributeError, ValueError):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true",
                        help="do not fetch, just report the last-known drift")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    if not (repo_root / ".git").exists():
        print("[!] not a git worktree (frozen/installed app?) — nothing to sync.")
        return 2

    if not args.dry_run:
        fetch = run(["git", "fetch", "upstream", "main"], cwd=repo_root)
        if fetch is None or fetch.returncode != 0:
            print("[!] `git fetch upstream main` failed")
            print("    Add the upstream remote first: git remote add upstream"
                  " https://github.com/odysseus-dev/odysseus.git")
            return 1

    behind = run(["git", "rev-list", "--count", "HEAD..upstream/main"], cwd=repo_root)
    ahead = run(["git", "rev-list", "--count", "upstream/main..HEAD"], cwd=repo_root)
    b, a = count_of(behind), count_of(ahead)

    print("local fork  vs  upstream/main")
    print(f"  commits behind upstream : {b if b is not None else '?'}")
    print(f"  commits ahead (local)   : {a if a is not None else '?'}")
    if b:
        print(f"  -> {b} upstream commit(s) not yet in the Windows port.")
    if a:
        print(f"  -> {a} local commit(s) not yet upstream (Windows port work).")
    print("Note: merge manually with `git merge upstream/main` on the dev")
    print("machine. The packaged app NEVER merges upstream source at runtime.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
