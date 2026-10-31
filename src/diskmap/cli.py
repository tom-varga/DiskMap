"""Command-line interface, installed as ``diskmap`` and ``dmap``."""

from __future__ import annotations

import heapq
import os
import sys
import threading
import time
from collections import Counter
from pathlib import Path

import click

from . import __version__
from .scan import access, bulk, fallback, store, volumes, walker
from .scan.tree import Dir, Tree, join
from .units import fmt_count, fmt_size

PATH = click.argument(
    "path", required=False, default="/", type=click.Path(exists=True, file_okay=False)
)
THREADS = click.option(
    "--threads", default=walker.DEFAULT_THREADS, show_default=True, help="Folders read at once."
)


@click.group()
@click.version_option(version=__version__, prog_name="diskmap")
def main() -> None:
    """See where disk space goes."""


@main.command()
@click.argument("path", required=False, type=click.Path(exists=True, file_okay=False))
def gui(path: str | None) -> None:
    """Open DiskMap: the map of PATH (from its saved scan if there is one), or the home page."""
    # Imported lazily so PySide6 never loads for plain CLI use.
    from .gui import run_gui

    raise SystemExit(run_gui(path=path))


def _run_scan(real: str, display: str, threads: int, reader: str) -> Tree:
    """Scan with a live progress line on stderr when it's a terminal."""
    scanner = walker.Scanner(
        real,
        display_root=display,
        threads=threads,
        reader=fallback if reader == "scandir" else bulk,
    )
    done = threading.Event()

    def report() -> None:
        while not done.wait(0.25):
            p = scanner.progress()
            line = f"{p.files:,} files, {p.dirs:,} folders, {fmt_size(p.bytes)}  {p.current}"
            width = os.get_terminal_size(sys.stderr.fileno()).columns
            click.echo("\r" + line[: width - 1].ljust(width - 1), nl=False, err=True)
        click.echo("\r\033[K", nl=False, err=True)

    reporter = threading.Thread(target=report, daemon=True)
    if sys.stderr.isatty():
        reporter.start()
    try:
        return scanner.run()
    except KeyboardInterrupt:
        scanner.cancel()
        raise
    finally:
        done.set()
        if reporter.is_alive():
            reporter.join()


def _summary(tree: Tree, logical: bool) -> None:
    root = tree.root
    size = root.logical_size if logical else root.size
    click.echo(
        f"Scanned {root.name} in {tree.elapsed:.1f} s: {fmt_count(root.count, 'file')} in "
        f"{fmt_count(tree.folder_count - 1, 'folder')}, {fmt_size(size)}"
        + (" (logical sizes)" if logical else "")
    )
    vol = volumes.scanned_volume(tree.real_root)
    if vol is not None and not logical:
        if root.size > vol.used:
            click.echo(
                f"The {vol.name} volume uses {fmt_size(vol.used)}: the scan counts "
                f"{fmt_size(root.size - vol.used)} more, because some files share space on the "
                "disk (APFS clones, such as copies made in Finder) and each copy counts in full."
            )
        else:
            click.echo(
                f"The {vol.name} volume uses {fmt_size(vol.used)}, so "
                f"{fmt_size(vol.used - root.size)} wasn't seen."
            )
    denied = tree.denied()
    if denied:
        reasons = Counter(access.why_denied(d.error) for d in denied)
        detail = "; ".join(f"{n:,} {why}" for why, n in reasons.most_common())
        click.echo(f"{fmt_count(len(denied), 'folder')} couldn't be read ({detail}).")
    if tree.mounts:
        click.echo("Other volumes, not entered: " + ", ".join(tree.mounts))
    if tree.hardlink_dupes:
        click.echo(f"{fmt_count(tree.hardlink_dupes, 'extra hard link')} counted once.")
    copies, shared = tree.clones.counted_once()
    if copies and not logical:
        click.echo(
            f"{fmt_size(shared)} in {fmt_count(copies, 'copy', 'copies')} shared with other files "
            "(APFS clones), counted once."
        )


def _print_tree(d: Dir, depth: int, limit: int, logical: bool, indent: int = 0) -> None:
    def size_of(x: Dir) -> int:
        return x.logical_size if logical else x.size

    pad = "  " * indent
    click.echo(f"{fmt_size(size_of(d)):>10}  {pad}{d.name}{'' if d.name.endswith('/') else '/'}")
    if depth <= 0:
        return
    files = d.logical if logical else d.sizes
    items: list[tuple[int, str, Dir | None]] = [(size_of(c), c.name, c) for c in d.dirs]
    items += [(s, n, None) for n, s in zip(d.file_names(), files, strict=True)]
    items.sort(key=lambda it: it[0], reverse=True)
    for size, name, child in items[:limit]:
        if child is not None:
            _print_tree(child, depth - 1, limit, logical, indent + 1)
        else:
            click.echo(f"{fmt_size(size):>10}  {pad}  {name}")
    rest = items[limit:]
    if rest:
        rest_size = sum(it[0] for it in rest)
        click.echo(f"{fmt_size(rest_size):>10}  {pad}  … {fmt_count(len(rest), 'more item')}")


@main.command()
@PATH
@click.option("--depth", default=1, show_default=True, help="Folder levels to list.")
@click.option("--limit", default=12, show_default=True, help="Largest items listed per folder.")
@THREADS
@click.option("--logical", is_flag=True, help="Use file lengths instead of space used on disk.")
@click.option("--denied", is_flag=True, help="List the folders that couldn't be read.")
@click.option("--admin", is_flag=True, help="Scan as root, after a macOS password prompt.")
@click.option("--no-save", is_flag=True, help="Don't keep the scan for `diskmap top`.")
@click.option(
    "--reader",
    type=click.Choice(["bulk", "scandir"]),
    default="bulk",
    show_default=True,
    help="How folders are read (scandir is slower; for comparison).",
)
def scan(
    path: str,
    depth: int,
    limit: int,
    threads: int,
    logical: bool,
    denied: bool,
    admin: bool,
    no_save: bool,
    reader: str,
) -> None:
    """Scan PATH (default: the startup disk) and list what uses the most space."""
    real, display = volumes.scan_target(path)
    if admin:
        click.echo("Waiting for the administrator password…", err=True)
        try:
            tree = access.admin_scan(real, display, threads)
        except access.AdminScanError as e:
            raise click.ClickException(str(e)) from e
    else:
        tree = _run_scan(real, display, threads, reader)
    _summary(tree, logical)
    if not no_save:
        saved = store.save(tree)
        click.echo(f"Saved to {saved}")
    click.echo()
    _print_tree(tree.root, depth, limit, logical)
    if denied:
        click.echo("\nFolders that couldn't be read:")
        for d in tree.denied():
            click.echo(f"  {d.path()}  ({access.why_denied(d.error)})")


def _load_or_scan(path: str, rescan: bool, threads: int) -> Tree:
    real, display = volumes.scan_target(path)
    saved = store.path_for(real)
    if not rescan and saved.exists():
        try:
            tree = store.load(saved)
        except ValueError:
            pass
        else:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(tree.scanned_at))
            click.echo(f"Using the scan from {when} (--rescan for a fresh one).", err=True)
            return tree
    tree = _run_scan(real, display, threads, "bulk")
    store.save(tree)
    return tree


@main.command()
@PATH
@click.option("-n", "count", default=25, show_default=True, help="How many to list.")
@click.option("--folders", is_flag=True, help="Rank folders by the files directly inside them.")
@click.option("--rescan", is_flag=True, help="Scan again instead of using the saved scan.")
@THREADS
def top(path: str, count: int, folders: bool, rescan: bool, threads: int) -> None:
    """List the largest files (or folders) under PATH."""
    tree = _load_or_scan(path, rescan, threads)
    if folders:
        ranked = heapq.nlargest(count, ((sum(d.sizes), d.path()) for d in tree.dirs()))
    else:
        ranked = heapq.nlargest(
            count,
            (
                (size, join(d.path(), [name]))
                for d in tree.dirs()
                if d.names
                for name, size in zip(d.file_names(), d.sizes, strict=True)
            ),
        )
    for size, p in ranked:
        click.echo(f"{fmt_size(size):>10}  {p}")


@main.command(name="volumes")
def volumes_cmd() -> None:
    """List mounted volumes with their size and free space."""
    for v in volumes.list_volumes():
        flags = ", ".join(
            f for f, on in (("read-only", v.read_only), ("network", not v.local)) if on
        )
        click.echo(
            f"{v.name:<20} {v.mount_point:<28} uses {fmt_size(v.used):>9}, "
            f"{fmt_size(v.available):>9} free of {fmt_size(v.capacity):>9}"
            + (f"  ({flags})" if flags else "")
        )


@main.command(name="access")
@click.option("--open", "open_settings", is_flag=True, help="Open the Full Disk Access settings.")
def access_cmd(open_settings: bool) -> None:
    """Show whether this process has Full Disk Access."""
    fda = access.full_disk_access()
    state = {True: "yes", False: "no", None: "couldn't tell"}[fda]
    click.echo(f"Full Disk Access: {state}")
    if not access.is_root():
        click.echo("Running as: your user (`diskmap scan --admin` scans as root)")
    if fda is False:
        click.echo(
            "From a terminal, macOS grants this to the terminal app; in DiskMap.app, to DiskMap."
        )
    if open_settings:
        access.open_full_disk_access_settings()


@main.command(name="scan-worker", hidden=True)
@click.argument("real_root")
@click.option("--display-root", required=True)
@click.option("--out", required=True, type=click.Path(dir_okay=False, path_type=Path))
@THREADS
def scan_worker(real_root: str, display_root: str, out: Path, threads: int) -> None:
    """Scan REAL_ROOT and save the result to OUT. Run as root by `scan --admin`."""
    tree = walker.scan(real_root, display_root=display_root, threads=threads)
    store.save(tree, out)
    # The file is created by root inside the user's private temporary folder; make sure the user
    # can read it back whatever root's umask is.
    out.chmod(0o644)
