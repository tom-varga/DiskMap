"""Finding caches, checking them on the disk, and cleaning them (never into the real Trash)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox

from diskmap import cleanup, finder
from diskmap.cli import main
from diskmap.gui.main_window import MainWindow
from diskmap.layout import ignore
from diskmap.layout.caches import find_caches, outermost, total
from diskmap.scan.tree import Tree
from diskmap.scan.walker import Scanner
from helpers import write

BIG = 1_200_000


def git(where: Path, *args: str) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env |= {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
    who = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
    subprocess.run(["git", *who, *args], cwd=where, env=env, check=True, capture_output=True)


def cargo(target: Path) -> Path:
    write(target / ".rustc_info.json", 10)
    write(target / "debug" / "app", BIG)
    return target


def scan(root: Path) -> Tree:
    return Scanner(str(root)).run()


def names(tree: Tree, root: Path, **kw) -> set[str]:
    return {os.path.relpath(c.dir.path(), root) for c in find_caches(tree, **kw)}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository with agent worktrees: clean, changed, detached with a commit, locked, broken."""
    root = tmp_path / "code"
    repo = root / "app"
    write(repo / "Cargo.toml", 10)
    (repo / ".gitignore").write_text("target\n.env\n")
    git(repo, "init", "-b", "main")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "first")
    for name in ("clean", "changed", "detached", "locked", "broken"):
        tree = repo / ".claude" / "worktrees" / name
        git(repo, "worktree", "add", "-b", name, str(tree))
        cargo(tree / "target")
    trees = repo / ".claude" / "worktrees"
    write(trees / "clean" / ".env", 10)
    write(trees / "changed" / "new.rs", 10)
    git(trees / "detached", "checkout", "--detach")
    git(trees / "detached", "commit", "--allow-empty", "-m", "only here")
    git(repo, "worktree", "lock", str(trees / "locked"))
    shutil.rmtree(repo / ".git" / "worktrees" / "broken")
    cargo(repo / "target")
    return root


@pytest.fixture
def trashed(monkeypatch) -> list[str]:
    """Record trashing instead of filling the real Trash; the folder is deleted instead."""
    done: list[str] = []

    def fake_trash(path: str) -> str:
        done.append(path)
        shutil.rmtree(path)
        return ""

    monkeypatch.setattr(finder, "trash", fake_trash)
    return done


def test_only_marked_folders_are_caches(tmp_path: Path):
    root = tmp_path / "code"
    cargo(root / "rs" / "target")
    write(root / "photos" / "target" / "a.jpg", BIG)  # only the name matches
    write(root / "web" / "package.json", 10)
    write(root / "web" / "node_modules" / "x" / "package.json", 10)
    write(root / "web" / "node_modules" / "x" / "node_modules" / "y.js", BIG)
    write(root / "py" / ".venv" / "pyvenv.cfg", 10)
    write(root / "py" / ".venv" / "lib.so", BIG)
    write(root / "java" / "pom.xml", 10)
    write(root / "java" / "target" / "app.jar", BIG)
    write(root / "small" / "package.json", 10)
    write(root / "small" / "node_modules" / "x.js", 100)
    tree = scan(root)
    expected = {"rs/target", "web/node_modules", "py/.venv", "java/target"}
    assert names(tree, root) == expected
    hidden = ignore.build(["node_modules"], tree)
    assert names(tree, root, ignore=hidden) == expected - {"web/node_modules"}


def test_cargo_builds_are_found_under_any_name(tmp_path: Path):
    root = tmp_path / "code"
    cargo(root / ".agency" / "caches" / "app" / "s1")
    # Documentation published in a crate has the marker, but no build.
    write(root / "crate" / "docs" / ".rustc_info.json", 10)
    write(root / "crate" / "docs" / "doc" / "index.html", BIG)
    # A project that builds into its own folder.
    write(cargo(root / "own") / "Cargo.toml", 10)
    write(root / ".Trash" / "x", 10)
    cargo(root / ".Trash" / "target")
    assert names(scan(root), root) == {".agency/caches/app/s1"}


def test_installed_software_is_left_alone(tmp_path: Path):
    root = tmp_path / "home"
    for place in (
        ".vscode/extensions/ext",
        "Library/Application Support/app",
        "Tool.app/Contents",
        "lib/node_modules/npm",  # npm itself, installed globally
        "conda/share",
    ):
        write(root / place / "package.json", 10)
        write(root / place / "node_modules" / "x.js", BIG)
    write(root / "conda" / "conda-meta" / "history", 10)
    assert names(scan(root), root) == set()
    inside = root / ".vscode" / "extensions"  # nor when that's all that's scanned
    assert names(scan(inside), inside) == set()


def test_home_caches(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    write(home / ".cargo" / "registry" / "x.crate", BIG)
    write(home / ".cargo" / "bin" / "tool", BIG)
    write(home / "Library" / "Caches" / "JetBrains" / "history", BIG)
    assert names(scan(home), home) == {".cargo/registry"}


def test_worktrees_and_the_caches_in_them(repo: Path):
    tree = scan(repo)
    found = find_caches(tree)
    worktrees = [c for c in found if c.group == "worktrees"]
    assert {c.dir.name for c in worktrees} == {"clean", "changed", "detached", "locked", "broken"}
    assert len([c for c in found if c.group == "rust"]) == 6
    assert len(outermost(found)) == 6  # the targets inside worktrees aren't counted again
    assert total(found) < tree.root.size


def test_worktrees_holding_work_stay(repo: Path):
    tree = scan(repo)
    plan = cleanup.plan(tree, find_caches(tree))
    why = {Path(p).name: reason for p, reason in plan.left}
    assert why.keys() == {"changed", "detached", "locked", "broken"}
    assert "aren't committed" in why["changed"]
    assert "on no branch" in why["detached"]
    assert "locked" in why["locked"]
    assert "can't read" in why["broken"]
    # What can go: the clean one whole, and only the builds of the others.
    app = repo / "app"
    trees = app / ".claude" / "worktrees"
    assert {c.dir.path() for c in plan.ready} == {
        str(app / "target"),
        str(trees / "clean"),
        *(str(trees / n / "target") for n in why),
    }


def test_a_submodule_isnt_a_worktree(tmp_path: Path):
    top, lib = tmp_path / "top", tmp_path / "lib"
    for r in (lib, top):
        write(r / "a", 10)
        git(r, "init", "-b", "main")
        git(r, "add", ".")
        git(r, "commit", "-m", "first")
    git(top, "-c", "protocol.file.allow=always", "submodule", "add", str(lib), "sub")
    assert cleanup._worktree_in_use(str(top / "sub")) == "it isn't a git worktree"


def test_without_git_worktrees_stay(repo: Path, monkeypatch):
    monkeypatch.setattr(cleanup, "_git_path", lambda: None)
    tree = scan(repo)
    plan = cleanup.plan(tree, [c for c in find_caches(tree) if c.group == "worktrees"])
    assert not plan.ready and all("git isn't installed" in why for _, why in plan.left)


def test_a_folder_changed_since_the_scan_stays(tmp_path: Path, trashed: list[str], monkeypatch):
    root = tmp_path / "code"
    for name in ("same", "gone", "changed", "link", "running"):
        cargo(root / name / "target")
    tree = scan(root)
    found = find_caches(tree)
    shutil.rmtree(root / "gone" / "target")
    (root / "changed" / "target" / ".rustc_info.json").unlink()
    shutil.move(root / "link" / "target", root / "elsewhere")
    (root / "link" / "target").symlink_to(root / "elsewhere")
    monkeypatch.setattr("sys.prefix", str(root / "running" / "target" / "debug"))
    outcomes = cleanup.clean(tree, found)
    assert trashed == [str(root / "same" / "target")]
    reasons = {Path(o.path).parent.name: o.reason for o in outcomes}
    assert reasons == {
        "same": None,
        "gone": "it's gone already",
        "changed": "it has changed since the scan",
        "link": "it isn't a folder any more",
        "running": "DiskMap is running from it",
    }
    before = tree.root.size
    assert cleanup.forget(tree, outcomes) == before - tree.root.size > 0
    assert tree.find(str(root / "same" / "target")) is None
    assert tree.find(str(root / "changed" / "target")) is not None


def test_clones_of_what_stays_free_nothing(tmp_path: Path):
    root = tmp_path / "code"
    first, second = cargo(root / "a" / "target"), root / "b" / "target"
    write(second / ".rustc_info.json", 10)
    (second / "debug").mkdir()
    subprocess.run(["/bin/cp", "-c", first / "debug/app", second / "debug/app"], check=True)
    write(second / "debug" / "own", BIG)
    tree = scan(root)
    found = {c.label: c for c in find_caches(tree)}
    a, b = found["a/target"], found["b/target"]
    assert cleanup.frees(tree, [a]) < 100_000 < BIG <= a.size
    assert cleanup.frees(tree, [b]) == b.size
    assert cleanup.frees(tree, [a, b]) == a.size + b.size


def test_command_line(repo: Path, trashed: list[str]):
    def run(*args: str, **kw):
        return CliRunner().invoke(main, ["caches", str(repo), *args], **kw)

    out = run().output
    assert "Rust (rust)" in out and "Agent worktrees (worktrees)" in out and not trashed
    assert "worktrees)" not in run("--only", "rust").output
    assert run("--trash", input="n\n").exit_code == 0 and not trashed
    result = run("--trash", "--only", "worktrees", input="y\n")
    assert result.exit_code == 0, result.output
    assert trashed == [str(repo / "app" / ".claude" / "worktrees" / "clean")]
    assert "such as .env" in result.output and "Moved 1 folder" in result.output
    assert "/clean" not in run().output  # the saved scan was updated


@pytest.fixture
def window(qtbot, repo: Path) -> MainWindow:
    w = MainWindow()
    qtbot.addWidget(w)
    w.resize(1500, 800)
    w.show()
    w.open_path(str(repo))
    qtbot.waitUntil(lambda: not w.runner.is_running(), timeout=10_000)
    w.act_caches.trigger()
    return w


@pytest.mark.gui
def test_cleaning_in_the_window(qtbot, window: MainWindow, repo: Path, trashed, monkeypatch):
    asked: list[str] = []
    monkeypatch.setattr(
        QMessageBox,
        "question",
        lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.Yes,
    )
    tab = window.panel.caches
    assert window.panel.tabs.currentWidget() is tab and not tab.button.isEnabled()
    trees = repo / "app" / ".claude" / "worktrees"
    window.zoom_to(window.tree.find(str(trees / "clean" / "target")))
    window.zoom_to(window.tree.root)
    window.go_back()  # showing a folder that's about to go
    window.zoom_to(window.tree.find(str(trees)))
    head = tab.groups.topLevelItem(0)
    head.setCheckState(0, Qt.CheckState.Checked)  # ticks the whole group
    assert len(tab.ticked()) == 5 and "5 Folders" in tab.button.text()
    tab.button.click()
    qtbot.waitUntil(lambda: bool(trashed) and not window.runner.is_running(), timeout=10_000)
    assert trashed == [str(trees / "clean")]
    assert "Left as they are" in asked[0] and "aren't committed" in asked[0]
    qtbot.waitUntil(lambda: window.info.text().startswith("Moved 1 folder"), timeout=10_000)
    assert window.tree.find(str(trees / "clean")) is None
    assert tab.groups.topLevelItem(0).childCount() == 4
    assert len(tab.ticked()) == 4  # what stayed keeps its tick
    assert all(window.tree.find(d.path()) is d for d in window._history)


@pytest.mark.gui
def test_cancelling_cleans_nothing(qtbot, window: MainWindow, trashed: list[str]):
    tab = window.panel.caches  # the question is answered with nothing: see conftest
    tab.groups.topLevelItem(1).setCheckState(0, Qt.CheckState.Checked)
    tab.button.click()
    qtbot.waitUntil(lambda: not window.runner.is_running(), timeout=10_000)
    assert not trashed and tab.button.isEnabled()
    window.zoom_to(window.tree.find(str(window.tree.root.path() + "/app/target")))
    assert len(tab.ticked()) == 1  # only what's listed can be cleaned
    window.go_back()
    assert len(tab.ticked()) == 6  # but the other ticks are kept


@pytest.mark.gui
def test_the_folder_shown_can_go(qtbot, window: MainWindow, repo: Path, trashed, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    target = window.tree.find(str(repo / "app" / "target"))
    [cache] = [c for c in find_caches(window.tree) if c.dir is target]
    window.zoom_to(target.dirs[0])
    window.clean_caches([cache])
    qtbot.waitUntil(lambda: bool(trashed) and not window.runner.is_running(), timeout=10_000)
    assert window.map.top.path() == str(repo / "app")
