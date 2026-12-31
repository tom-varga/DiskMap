"""Move caches to the Trash, after checking on the disk that each is still what the scan found.

A scan can be days old, so nothing is trusted from it but the path. An agent's worktree can hold
work that's nowhere else, so git is asked about it as well: one with changes not committed, with
commits on no branch, or in use is left alone, and so is one git can't read.

Everything goes through :func:`diskmap.finder.trash`, one of the three changes DiskMap may make
(see CLAUDE.md), and only after the user confirms it. Nothing here writes to a repository: git
still lists a worktree that's gone until ``git worktree prune``, so Put Back restores it whole.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import cache

from . import finder
from .layout.caches import WORKTREE, Cache, Rule, outermost
from .scan.online import ONLINE_ONLY, no_downloads
from .scan.tree import Tree
from .units import fmt_count

#: Worktrees checked at once.
THREADS = 8
#: Seconds to wait for one git command.
TIMEOUT = 120


@dataclass(frozen=True)
class Outcome:
    """What happened to one cache: moved, or left where it was and why."""

    #: Its path as shown.
    path: str
    size: int
    #: Why it wasn't moved, or None if it was.
    reason: str | None


def why_not(path: str, shown: str, rule: Rule) -> str | None:
    """Return why the folder at ``path`` can't be cleaned, or None if it can.

    Args:
        shown: its path as shown, which differs from ``path`` in a scan of the startup disk.
    """
    try:
        if not stat.S_ISDIR(os.lstat(path).st_mode):
            return "it isn't a folder any more"
        with no_downloads():
            inside, beside = os.listdir(path), os.listdir(os.path.dirname(path))
        if not rule.matches(os.path.basename(path), inside, beside):
            return "it has changed since the scan"
    except FileNotFoundError:
        return "it's gone already"
    except OSError as e:
        if e.errno == ONLINE_ONLY:
            return "it's only in iCloud, so it takes no space here"
        return f"it can't be read ({e.strerror})"
    top = os.path.realpath(shown)
    for mine in (sys.prefix, os.getcwd()):
        if (os.path.realpath(mine) + "/").startswith(top + "/"):
            return "DiskMap is running from it"
    return _worktree_in_use(path) if rule is WORKTREE else None


def _worktree_in_use(path: str) -> str | None:
    """Return why the worktree at ``path`` has to stay, or None if nothing in it would be lost."""
    try:
        git_dir = _git(path, "rev-parse", "--absolute-git-dir").strip()
        if os.path.basename(os.path.dirname(git_dir)) != "worktrees":
            return "it isn't a git worktree"
        if os.path.exists(os.path.join(git_dir, "locked")):
            return "it's locked: a session may be using it"
        changes = _git(path, "status", "--porcelain", "-z", "--untracked-files=normal")
        if changes:
            return "it has changes that aren't committed"
        on_branch = _git(path, "rev-parse", "--symbolic-full-name", "HEAD").strip() != "HEAD"
        if not on_branch and not _git(path, "for-each-ref", "--count=1", "--contains", "HEAD"):
            return "it has commits that are on no branch"
    except GitError as e:
        return str(e)
    return None


class GitError(Exception):
    """Git couldn't answer, so the worktree has to stay."""


def _git(path: str, *args: str) -> str:
    """Run a git command that only reads, in the worktree at ``path``."""
    git = _git_path()
    if git is None:
        raise GitError("git isn't installed, so it can't be checked")
    # Variables such as GIT_DIR, set when running from a git hook, would name another repository.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    # No optional locks: `git status` would otherwise write the index. The file system monitor is
    # a program the repository can name.
    command = [git, "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", path, *args]
    try:
        done = subprocess.run(command, capture_output=True, env=env, timeout=TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GitError("git didn't answer, so it can't be checked") from e
    if done.returncode:
        raise GitError("git can't read it: its repository may have moved or gone")
    return os.fsdecode(done.stdout)


@cache
def _git_path() -> str | None:
    git = shutil.which("git")
    if git == "/usr/bin/git":
        # Without Apple's developer tools this one only opens a window offering to install them.
        tools = subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True, check=False)
        if tools.returncode:
            return None
    return git


@dataclass(frozen=True)
class Plan:
    """What cleaning some caches would do: ask about this, then :func:`clean` it."""

    #: What can go, none inside another.
    ready: list[Cache]
    #: What has to stay, as (path shown, why).
    left: list[tuple[str, str]]
    #: About how much space it frees, once the Trash is emptied.
    frees: int


def plan(tree: Tree, chosen: Iterable[Cache]) -> Plan:
    """Check each of the ``chosen`` caches on the disk. Changes nothing.

    A cache inside a worktree that has to stay can still go by itself.
    """
    chosen = list(chosen)
    with ThreadPoolExecutor(THREADS) as pool:
        reasons = list(
            pool.map(lambda c: why_not(tree.real_path(c.dir), c.dir.path(), c.rule), chosen)
        )
    ready = [c for c, why in zip(chosen, reasons, strict=True) if why is None]
    left = [(c.dir.path(), why) for c, why in zip(chosen, reasons, strict=True) if why]
    ready = outermost(ready)
    return Plan(ready, left, frees(tree, ready))


def frees(tree: Tree, caches: Iterable[Cache]) -> int:
    """Return how much space is freed if ``caches`` go, none of them inside another.

    That's less than their size if files in them are clones of files that stay: the scan counts a
    group of clones once, at its first copy, but the space is in use until the last one goes.
    """
    caches = list(caches)
    going = {id(d) for c in caches for d in tree.dirs(c.dir)}
    kept = 0
    for group in tree.clones.groups.values():
        counted = sum(c.dir.sizes[c.index] for c in group if id(c.dir) in going)
        if counted and any(id(c.dir) not in going for c in group):
            kept += counted
    return sum(c.size for c in caches) - kept


def clean(
    tree: Tree, caches: Iterable[Cache], cancelled: Callable[[], bool] = lambda: False
) -> list[Outcome]:
    """Move ``caches`` to the Trash, checking each again first. The tree isn't changed."""
    outcomes = []
    for c in caches:
        if cancelled():
            break
        real, shown = tree.real_path(c.dir), c.dir.path()
        reason = why_not(real, shown, c.rule)
        if reason is None:
            try:
                finder.trash(real)
            except OSError as e:
                reason = str(e)
        outcomes.append(Outcome(shown, c.size, reason))
    return outcomes


def forget(tree: Tree, outcomes: Iterable[Outcome]) -> int:
    """Take what was moved out of ``tree``; return how much space it used there."""
    before = tree.root.size
    for o in outcomes:
        d = tree.find(o.path) if o.reason is None else None
        if d is not None:
            tree.remove_dir(d)
    return before - tree.root.size


def list_left(left: Iterable[tuple[str, str]], limit: int = 8) -> list[str]:
    """Return lines saying what stays and why, at most ``limit`` of them."""
    left = list(left)
    lines = [f"• {path}: {why}" for path, why in left[:limit]]
    if len(left) > limit:
        lines.append(f"• … and {fmt_count(len(left) - limit, 'more folder')}")
    return lines
