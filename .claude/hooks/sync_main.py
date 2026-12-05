"""Claude Code SessionStart hook: bring the main checkout up to `origin/main`.

Every session loads `CLAUDE.md`, the hooks and the skills from the main checkout, and new worktrees branch from
`origin/main`. Without this hook both stay at whatever state the last manual `git pull` left: sessions then follow
old rules and start their work on an old `main`.

The hook fetches `origin` and fast-forwards the main checkout when it is on `main` without local changes. Code work
runs in worktrees, so a fast-forward there touches no one's work; anything else (another branch, local
changes, a `main` that diverged) is left alone and reported to the session. A failed fetch (offline) is reported too
and never blocks the session.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

FETCH_TIMEOUT = 30


def clean_env() -> dict[str, str]:
    """The environment without git's own variables: inside a git hook GIT_DIR and the like point at the repository
    that runs the hook and would win over -C."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(place: Path, *args: str, timeout: float = 10) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(place), *args], capture_output=True, text=True, check=False,
                          timeout=timeout, env=clean_env())


def main_checkout(place: Path) -> Path | None:
    """The main checkout of the repository place belongs to: the folder of the shared git directory."""
    common = _git(place, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    return Path(common).parent if common else None


def sync(place: Path) -> str | None:
    """Fetch and fast-forward the main checkout; a line for the session when something is not up to date."""
    main = main_checkout(place)
    if main is None:
        return None
    try:
        fetched = _git(main, "fetch", "--quiet", "origin", timeout=FETCH_TIMEOUT)
    except subprocess.TimeoutExpired:
        return "git fetch origin timed out: origin/main may be old. Fetch before starting a worktree."
    if fetched.returncode:
        return f"git fetch origin failed ({fetched.stderr.strip()[:200]}): origin/main may be old."
    branch = _git(main, "branch", "--show-current").stdout.strip()
    behind = int(_git(main, "rev-list", "--count", "HEAD..origin/main").stdout.strip() or 0)
    if not behind:
        return None
    stale = (f"The main checkout ({main}) is {behind} commits behind origin/main, so CLAUDE.md, hooks and skills of "
             "this session may be old")
    if branch != "main":
        return f"{stale}: it is on '{branch or 'a detached HEAD'}' instead of main. Ask the maintainer to put it back."
    if _git(main, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        return f"{stale}: it has local changes, so it was not fast-forwarded."
    merged = _git(main, "merge", "--ff-only", "--quiet", "origin/main")
    if merged.returncode:
        return f"{stale}: main has commits of its own, so it was not fast-forwarded."
    return (f"The main checkout was fast-forwarded by {behind} commits to origin/main. CLAUDE.md and skills this "
            "session already loaded may be from before; the files on disk are current.")


if __name__ == "__main__":
    try:
        note = sync(Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()))
    except Exception as error:      # noqa: BLE001 - a broken sync must never block a session
        note = f"sync_main hook failed: {error}"
    if note:
        print(note)
    sys.exit(0)
