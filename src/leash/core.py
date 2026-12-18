"""Core logic for Leash: snapshot the repo, compare, and undo.

How it works
------------
`start` takes a snapshot of the whole working tree (tracked and untracked
files, minus anything in .gitignore) and stores it as a git tree object.
It never touches your real index, your branches or your commits.

`check` takes a second snapshot and diffs the two. Every changed file is
then sorted into "inside the leash" (matches an allowed path) or "outside
the leash" (everything else).

`undo` puts the outside-the-leash files back exactly as they were in the
first snapshot: edited files are restored, deleted files come back, and
newly created files are removed.
"""

from __future__ import annotations

import fnmatch
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

STATE_FILE = "leash.json"
BASELINE_REF = "refs/leash/baseline"

STATUS_WORDS = {"A": "added", "M": "modified", "D": "deleted", "T": "modified"}


class LeashError(Exception):
    """A problem we can explain to the user in one line."""


@dataclass(frozen=True)
class Change:
    status: str  # A (added), M (modified), D (deleted), T (type changed)
    path: str

    @property
    def word(self) -> str:
        return STATUS_WORDS.get(self.status, self.status)


@dataclass
class Report:
    allowed: list[str]
    inside: list[Change]
    outside: list[Change]

    @property
    def ok(self) -> bool:
        return not self.outside

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "allowed": self.allowed,
            "inside": [{"status": c.word, "path": c.path} for c in self.inside],
            "outside": [{"status": c.word, "path": c.path} for c in self.outside],
        }


# --------------------------------------------------------------------------- git


def _git(*args: str, cwd: Path | str, env: dict | None = None) -> str:
    try:
        result = subprocess.run(
            ["git", *args], cwd=cwd, env=env, capture_output=True, text=True
        )
    except FileNotFoundError:
        raise LeashError("git is not installed or not on your PATH.") from None
    if result.returncode != 0:
        msg = result.stderr.strip() or f"git {' '.join(args)} failed"
        raise LeashError(msg)
    return result.stdout


def repo_root(start: Path | str = ".") -> Path:
    try:
        out = _git("rev-parse", "--show-toplevel", cwd=start)
    except LeashError:
        raise LeashError(
            "This folder isn't a git repository. Run `git init` first."
        ) from None
    return Path(out.strip())


def _git_dir(root: Path) -> Path:
    p = Path(_git("rev-parse", "--git-dir", cwd=root).strip())
    return p if p.is_absolute() else root / p


def snapshot(root: Path) -> str:
    """Record the whole working tree as a git tree object and return its id.

    Uses a throwaway index file, so the user's staging area is untouched.
    """
    gd = _git_dir(root)
    with tempfile.TemporaryDirectory() as tmp:
        index = Path(tmp) / "index"
        real_index = gd / "index"
        if real_index.exists():
            shutil.copy2(real_index, index)  # reuse git's stat cache: much faster
        env = {**os.environ, "GIT_INDEX_FILE": str(index)}
        _git("add", "--all", "--", ".", cwd=root, env=env)
        return _git("write-tree", cwd=root, env=env).strip()


def diff(root: Path, before: str, after: str) -> list[Change]:
    out = _git("diff", "--name-status", "--no-renames", "-z", before, after, cwd=root)
    parts = [p for p in out.split("\0") if p]
    return [Change(parts[i][0], parts[i + 1]) for i in range(0, len(parts) - 1, 2)]


# ------------------------------------------------------------------------- scope


def normalize(pattern: str) -> str:
    p = pattern.strip().replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p.rstrip("/") or "."


def in_scope(path: str, patterns: list[str]) -> bool:
    """True if `path` is covered by any allowed pattern.

    A pattern can be a file (src/app.py), a folder (src/login, which covers
    everything inside it) or a glob (src/**/*.py, *.md).
    """
    for raw in patterns:
        pat = normalize(raw)
        if pat == ".":
            return True
        if path == pat or path.startswith(pat + "/"):
            return True
        if fnmatch.fnmatchcase(path, pat):
            return True
    return False


# ------------------------------------------------------------------------- state


def _state_path(root: Path) -> Path:
    return _git_dir(root) / STATE_FILE


def load_state(root: Path) -> dict:
    path = _state_path(root)
    if not path.exists():
        raise LeashError("No leash is on. Start one with `leash start <paths>`.")
    return json.loads(path.read_text())


def is_active(root: Path) -> bool:
    return _state_path(root).exists()


# -------------------------------------------------------------------- operations


def start(root: Path, allowed: list[str]) -> dict:
    if not allowed:
        raise LeashError("Tell Leash what the agent may touch, e.g. `leash start src/login`.")
    allowed = [normalize(a) for a in allowed]
    tree = snapshot(root)
    _git("update-ref", BASELINE_REF, tree, cwd=root)  # keeps the snapshot safe from gc
    state = {
        "allowed": allowed,
        "baseline": tree,
        "started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    _state_path(root).write_text(json.dumps(state, indent=2))
    return state


def check(root: Path) -> Report:
    state = load_state(root)
    changes = diff(root, state["baseline"], snapshot(root))
    inside = [c for c in changes if in_scope(c.path, state["allowed"])]
    outside = [c for c in changes if not in_scope(c.path, state["allowed"])]
    return Report(state["allowed"], inside, outside)


def undo(root: Path, only: list[str] | None = None) -> list[Change]:
    """Put every out-of-scope change back. Returns what was undone.

    If `only` is given, just those paths (or folders/globs) are undone.
    """
    state = load_state(root)
    report = check(root)
    targets = report.outside
    if only:
        targets = [c for c in targets if in_scope(c.path, only)]

    restore = [c.path for c in targets if c.status != "A"]
    if restore:
        _git(
            "restore", f"--source={state['baseline']}", "--worktree", "--",
            *restore, cwd=root,
        )

    for c in targets:
        if c.status == "A":
            path = root / c.path
            if path.is_symlink() or path.is_file():
                path.unlink()
            _prune_empty_dirs(path.parent, root)

    return targets


def stop(root: Path) -> None:
    load_state(root)  # raises if there's nothing to stop
    _state_path(root).unlink()
    try:
        _git("update-ref", "-d", BASELINE_REF, cwd=root)
    except LeashError:
        pass


def _prune_empty_dirs(folder: Path, root: Path) -> None:
    root = root.resolve()
    folder = folder.resolve()
    while folder != root and root in folder.parents:
        try:
            folder.rmdir()
        except OSError:
            return
        folder = folder.parent
