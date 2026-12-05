"""The SessionStart hook keeps the main checkout on the current origin/main and leaves anything else alone."""
from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("sync_main", ROOT / ".claude/hooks/sync_main.py")
sync_main = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync_main)


def git(place: Path, *args: str) -> str:
    # without GIT_* variables: under the pre-push hook GIT_DIR would point these commands at the real repository
    return subprocess.run(["git", "-C", str(place), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                           *args], capture_output=True, text=True, check=True, env=sync_main.clean_env()).stdout.strip()


def commit(place: Path, name: str) -> None:
    (place / name).write_text(name)
    git(place, "add", name)
    git(place, "commit", "-q", "-m", name)


def repos(tmp_path: Path) -> tuple[Path, Path]:
    """An upstream with one commit more than the clone (the main checkout) knows."""
    up = tmp_path / "up"
    up.mkdir()
    git(up, "init", "-q", "-b", "main")
    commit(up, "a")
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", str(up), str(clone))
    commit(up, "b")
    return up, clone


def test_main_is_fast_forwarded_also_from_a_worktree(tmp_path):
    up, clone = repos(tmp_path)
    git(clone, "worktree", "add", "-q", str(tmp_path / "wt"), "-b", "feat/x")
    note = sync_main.sync(tmp_path / "wt")
    assert "fast-forwarded by 1" in note
    assert git(clone, "rev-parse", "HEAD") == git(up, "rev-parse", "HEAD")
    assert sync_main.sync(clone) is None                                 # up to date: nothing to say


def test_other_branch_and_local_changes_are_left_alone(tmp_path):
    up, clone = repos(tmp_path)
    head = git(clone, "rev-parse", "HEAD")
    (clone / "a").write_text("changed")
    assert "local changes" in sync_main.sync(clone)
    assert git(clone, "rev-parse", "HEAD") == head
    git(clone, "checkout", "-q", "--", "a")
    git(clone, "switch", "-q", "-c", "other")
    assert "on 'other'" in sync_main.sync(clone)
    assert git(clone, "rev-parse", "HEAD") == head


def test_a_failed_fetch_is_reported(tmp_path):
    up, clone = repos(tmp_path)
    git(clone, "remote", "set-url", "origin", str(tmp_path / "gone"))
    assert "fetch origin failed" in sync_main.sync(clone)
