"""Caches and build folders that tools make again: Cargo's target, node_modules, agents' worktrees.

Only known tools are recognised, from the tables below, and a name is never enough: a ``target``
counts as Maven's only beside a ``pom.xml``. There are three kinds of rule:

- **Project folders** (:data:`RULES`), next to someone's code. They aren't looked for in places
  that hold installed software (:func:`_step`): the ``node_modules`` in an editor's extension is
  part of the extension, and nothing would bring it back.
- **Home folders** (:data:`HOME`): tools' own caches, at fixed places in the home folder.
- **Worktrees** made by coding agents, in ``.claude/worktrees`` and the like. These hold work, not
  only caches, so :mod:`diskmap.cleanup` asks git about each one before it may be cleaned. The
  caches inside are listed too, so they can go while the worktree stays.
"""

from __future__ import annotations

import os
from collections.abc import Collection, Iterable
from dataclasses import dataclass

from ..scan.tree import Dir, Tree
from .ignore import NOTHING, Ignore
from .kinds import PROTECTED_SUFFIXES

#: Caches smaller than this aren't listed.
MIN_SIZE = 10**6

#: The groups, in the order listed, with what brings back what's in them.
GROUPS = {
    "worktrees": ("Agent worktrees", "Their branches stay in the repository; check one out again."),
    "rust": ("Rust", "The next cargo build makes it again."),
    "js": ("JavaScript", "Installing or building again brings it back (npm install)."),
    "python": ("Python", "Installing again brings it back (uv sync, pip install)."),
    "go": ("Go", "The next go build downloads and builds it again."),
    "java": ("Java, Kotlin and Scala", "The next build makes or downloads it again."),
    "apple": ("Swift and Xcode", "The next build makes it again."),
    "other": ("Other tools", "The tool makes or downloads it again."),
}
WORKTREES = "worktrees"


@dataclass(frozen=True)
class Rule:
    """How to recognise one kind of cache."""

    group: str
    what: str
    #: The folder's name, one of these; none means any name.
    names: tuple[str, ...] = ()
    #: One of these must be a file or folder directly in the folder, if any are given.
    inside: tuple[str, ...] = ()
    #: One of these must be a file beside the folder, if any are given.
    beside: tuple[str, ...] = ()
    #: One of these must be a file or folder directly in the folder too, if any are given.
    also: tuple[str, ...] = ()
    #: None of these may be.
    without: tuple[str, ...] = ()

    def matches(self, name: str, inside: Collection[str], beside: Collection[str]) -> bool:
        """Return True for a folder called ``name``, given the names in it and beside it."""
        return (
            (not self.names or name in self.names)
            and (not self.inside or any(n in inside for n in self.inside))
            and (not self.beside or any(n in beside for n in self.beside))
            and (not self.also or any(n in inside for n in self.also))
            and not any(n in inside for n in self.without)
        )


WORKTREE = Rule(WORKTREES, "Worktree", inside=(".git",))
#: A Cargo build folder, whatever it's called (CARGO_TARGET_DIR). What's inside is proof enough, so
#: it's looked for everywhere, installed software included. The marker alone isn't: some published
#: crates carry their `cargo doc` output, marker and all. A project that builds into its own folder isn't one.
CARGO = Rule(
    "rust",
    "Cargo build",
    inside=(".rustc_info.json",),
    also=("debug", "release"),
    without=("Cargo.toml", ".git"),
)

_GRADLE = ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts")
_PACKAGE = ("package.json",)

RULES = (
    Rule("js", "Installed packages", ("node_modules",), beside=_PACKAGE),
    Rule(
        "js",
        "Build output and cache",
        (".next", ".nuxt", ".svelte-kit", ".turbo", ".parcel-cache", ".angular"),
        beside=_PACKAGE,
    ),
    Rule("python", "Virtual environment", (".venv", "venv"), inside=("pyvenv.cfg",)),
    Rule("python", "Test environments", (".tox", ".nox"), beside=("tox.ini", "noxfile.py", "pyproject.toml", "setup.cfg")),
    Rule("python", "Tool cache", ("__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache")),
    Rule("java", "Maven build", ("target",), beside=("pom.xml",)),
    Rule("java", "sbt build", ("target",), beside=("build.sbt",)),
    Rule("java", "Gradle build", ("build", ".gradle"), beside=_GRADLE),
    Rule("apple", "Swift build", (".build",), beside=("Package.swift",)),
    Rule(
        "other",
        "CMake build",
        ("build", "cmake-build-debug", "cmake-build-release"),
        inside=("CMakeCache.txt",),
    ),
    Rule("other", "Zig build", (".zig-cache", "zig-cache", "zig-out"), beside=("build.zig",)),
    Rule("other", "Haskell build", ("dist-newstyle", ".stack-work")),
    Rule("other", "Elixir build", ("_build",), beside=("mix.exs",)),
    Rule("other", "Dart build", (".dart_tool", "build"), beside=("pubspec.yaml",)),
)  # fmt: skip

#: Tools' own caches in the home folder. Left out on purpose, since they hold more than a cache:
#: ``~/.m2/repository`` (packages installed from this Mac), ``~/Library/Caches/JetBrains`` (local
#: history), ``~/Library/Caches/pypoetry`` itself (virtual environments), conda's ``pkgs`` (its
#: environments can link into it).
HOME: dict[str, Rule] = {
    path: Rule(group, what)
    for group, what, paths in (
        ("rust", "Downloaded crates", ("~/.cargo/registry", "~/.cargo/git")),
        ("rust", "rust-script builds", ("~/Library/Caches/rust-script",)),
        ("rust", "sccache", ("~/Library/Caches/Mozilla.sccache",)),
        ("js", "npm cache", ("~/.npm/_cacache", "~/.npm/_npx")),
        ("js", "Yarn cache", ("~/Library/Caches/Yarn", "~/.yarn/berry/cache")),
        ("js", "pnpm cache", ("~/Library/pnpm/store", "~/Library/Caches/pnpm")),
        ("js", "Bun cache", ("~/.bun/install/cache",)),
        ("js", "Deno cache", ("~/Library/Caches/deno",)),
        ("js", "Headers for native modules", ("~/Library/Caches/node-gyp",)),
        ("js", "Downloaded types", ("~/Library/Caches/typescript",)),
        (
            "js",
            "Downloaded test browsers",
            ("~/Library/Caches/ms-playwright", "~/Library/Caches/Cypress", "~/.cache/puppeteer"),
        ),
        ("python", "uv cache", ("~/.cache/uv",)),
        ("python", "pip cache", ("~/Library/Caches/pip",)),
        (
            "python",
            "Poetry cache",
            ("~/Library/Caches/pypoetry/cache", "~/Library/Caches/pypoetry/artifacts"),
        ),
        ("python", "pre-commit hooks", ("~/.cache/pre-commit",)),
        ("python", "Downloaded models", ("~/.cache/huggingface/hub", "~/.cache/torch/hub")),
        ("go", "Build cache", ("~/Library/Caches/go-build",)),
        ("go", "Downloaded modules", ("~/go/pkg/mod",)),
        ("java", "Gradle caches", ("~/.gradle/caches", "~/.gradle/wrapper/dists")),
        ("java", "Coursier cache", ("~/Library/Caches/Coursier",)),
        ("java", "Ivy cache", ("~/.ivy2/cache",)),
        ("apple", "Xcode builds", ("~/Library/Developer/Xcode/DerivedData",)),
        (
            "apple",
            "Symbols copied from devices",
            tuple(
                f"~/Library/Developer/Xcode/{system} DeviceSupport"
                for system in ("iOS", "watchOS", "tvOS", "visionOS")
            ),
        ),
        ("apple", "Simulator caches", ("~/Library/Developer/CoreSimulator/Caches",)),
        ("apple", "Swift packages", ("~/Library/Caches/org.swift.swiftpm",)),
        ("apple", "CocoaPods cache", ("~/Library/Caches/CocoaPods",)),
        ("other", "Homebrew downloads", ("~/Library/Caches/Homebrew",)),
        ("other", "ccache", ("~/Library/Caches/ccache",)),
        ("other", "C++ code index", ("~/Library/Caches/vscode-cpptools",)),
        ("other", "Zig cache", ("~/.cache/zig",)),
    )
    for path in paths
}

#: Folders whose ``worktrees`` folder a coding agent makes its worktrees in.
AGENTS = (".claude", ".codex", ".cursor")

# What kind of place a folder is in, which decides the rules used there.
_PROJECTS, _INSTALLED, _AGENT = range(3)

#: Folders at the top of the disk that hold installed software.
_SYSTEM = ("opt", "usr", "System")
_TRASHES = (".Trash", ".Trashes")


def _step(place: int, parent: str, name: str) -> int:
    """Return what kind of place folder ``name`` is, inside ``parent``, itself a ``place``.

    A folder starting with a dot, a Library or an Applications folder holds what tools and apps
    installed, not projects, except for an agent's worktrees.
    """
    if name == "worktrees" and parent in AGENTS:
        return _AGENT
    if name.startswith(".") or name in ("Library", "Applications"):
        return _INSTALLED
    if not parent and name in _SYSTEM:
        return _INSTALLED
    return place


def _place_of(path: str) -> int:
    place, parent = _PROJECTS, ""
    for name in path.strip("/").split("/"):
        place, parent = _step(place, parent, name), name
    return place


@dataclass(frozen=True, slots=True)
class Cache:
    """One folder that can be cleaned, found in a scan."""

    dir: Dir
    rule: Rule
    #: When a file in it was last modified, as a Unix time (0: it has none).
    mtime: int

    @property
    def group(self) -> str:
        """Return the key of its group in :data:`GROUPS`."""
        return self.rule.group

    @property
    def label(self) -> str:
        """Return a name that tells it apart: a project's caches start with the project's."""
        parent = self.dir.parent
        if self.rule is WORKTREE or parent is None or self.rule in HOME.values():
            return self.dir.name
        return f"{parent.name.rsplit('/', 1)[-1]}/{self.dir.name}"

    @property
    def size(self) -> int:
        """Return the space it uses."""
        return self.dir.size


def find_caches(tree: Tree, ignore: Ignore = NOTHING, min_size: int = MIN_SIZE) -> list[Cache]:
    """Return the caches in ``tree``, largest first.

    Nothing inside a cache is listed by itself, except inside a worktree. The scan's own top
    folder never is one. What the ignore list hides is left out, as on the map.
    """
    found: list[Cache] = []
    home = {
        id(d): rule
        for path, rule in HOME.items()
        if (d := tree.find(os.path.expanduser(path))) is not None
    }
    stack = [(tree.root, _place_of(tree.root.name))]
    while stack:
        d, place = stack.pop()
        beside: list[str] | None = None
        parent = "" if d.name == "/" else d.name.rsplit("/", 1)[-1]
        if place == _PROJECTS and any(c.name == "conda-meta" for c in d.dirs):
            place = _INSTALLED  # a conda environment, whatever it's called
        for c in d.dirs:
            # A folder smaller than the limit can't hold a cache that reaches it.
            if (
                c.size < min_size
                or c.name in _TRASHES
                or c.name.lower().endswith(PROTECTED_SUFFIXES)
                or ignore.hides_dir(c)
            ):
                continue
            rule = home.get(id(c))
            if rule is None:
                if beside is None:
                    beside = d.file_names()
                rule = _rule_for(c, place, beside)
            if rule is not None:
                found.append(Cache(c, rule, _newest(tree, c)))
                if rule is WORKTREE:
                    stack.append((c, _PROJECTS))
            elif c.name != "node_modules":  # one that isn't a project's is installed packages
                stack.append((c, _step(place, parent, c.name)))
    found.sort(key=lambda c: -c.size)
    return found


def _rule_for(d: Dir, place: int, beside: Collection[str]) -> Rule | None:
    # Looking in the joined names first saves splitting them for nearly every folder.
    if CARGO.inside[0] in d.names:
        names = d.file_names() + [c.name for c in d.dirs]
        if CARGO.matches(d.name, names, beside):
            return CARGO
    if place == _INSTALLED:
        return None
    if place == _AGENT and ".git" in d.names and WORKTREE.matches(d.name, d.file_names(), beside):
        return WORKTREE
    for rule in RULES:
        if d.name in rule.names and rule.matches(d.name, d.file_names(), beside):
            return rule
    return None


def _newest(tree: Tree, top: Dir) -> int:
    return max((max(d.mtimes) for d in tree.dirs(top) if d.mtimes), default=0)


def within(d: Dir, scope: Dir) -> bool:
    """Return True if ``d`` is ``scope`` or inside it."""
    node: Dir | None = d
    while node is not None:
        if node is scope:
            return True
        node = node.parent
    return False


def outermost(caches: Iterable[Cache]) -> list[Cache]:
    """Leave out the caches inside another one given, so nothing is counted or moved twice."""
    caches = list(caches)
    chosen = {id(c.dir) for c in caches}

    def covered(d: Dir | None) -> bool:
        while d is not None:
            if id(d) in chosen:
                return True
            d = d.parent
        return False

    return [c for c in caches if not covered(c.dir.parent)]


def total(caches: Iterable[Cache]) -> int:
    """Return the space the caches use together, counting one inside another once."""
    return sum(c.size for c in outermost(caches))
