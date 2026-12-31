"""Make a saved scan of a pretend disk, for taking screenshots that show nothing private.

Every name in it is made up, and no files are created, only the saved scan. It goes in a DiskMap
folder of its own, so the user's own scans don't show either:

    make demo
"""

from __future__ import annotations

import os
import random
import sys
import time
from array import array
from pathlib import Path

from diskmap.scan import store
from diskmap.scan.tree import Dir, Tree
from diskmap.settings import Settings

ROOT = "/Volumes/Demo Mac"  # doesn't exist, so nothing done in the window can reach a real file
MB = 1_000_000
GB = 1000 * MB

rng = random.Random(7)
now = int(time.time())


def folder(parent: Dir, path: str) -> Dir:
    """Return the folder at ``path`` below ``parent``, making what's missing."""
    for name in path.split("/"):
        found = next((d for d in parent.dirs if d.name == name), None)
        if found is None:
            found = Dir(name, parent, now - rng.randrange(400 * 86_400))
            parent.dirs.append(found)
        parent = found
    return parent


def fill(d: Dir, files: list[tuple[str, float]]) -> None:
    """Add ``files`` to ``d``, each a name and a size in bytes."""
    names = [*d.file_names(), *(name for name, _ in files)]
    sizes = array("q", d.sizes)
    sizes.extend(round(size / 4096) * 4096 for _, size in files)
    dates = array("q", d.mtimes)
    dates.extend(now - rng.randrange(900 * 86_400) for _ in files)
    d.names, d.sizes, d.logical, d.mtimes = "\0".join(names), sizes, array("q", sizes), dates


def many(d: Dir, pattern: str, count: int, total: float, spread: float = 0.6) -> None:
    """Add ``count`` files named by ``pattern``, of uneven sizes that add up to ``total``."""
    weights = [rng.lognormvariate(0, spread) for _ in range(count)]
    scale = total / sum(weights)
    fill(d, [(pattern.format(i + 1), w * scale) for i, w in enumerate(weights)])


def home(root: Dir) -> None:
    """Fill the pretend user's home folder."""
    me = folder(root, "Users/sam")
    movies = folder(me, "Movies")
    for name, count, gb in (
        ("Iceland Road Trip", 38, 62),
        ("Garden Time-Lapse", 22, 24),
        ("Surfing Lessons", 17, 19),
        ("School Play", 6, 11),
    ):
        many(folder(movies, f"{name}/Footage"), "Clip {:03}.mov", count, gb * GB)
        fill(folder(movies, name), [(f"{name} – Final.mp4", gb * GB * 0.12)])
    many(folder(movies, "Screen Recordings"), "Recording {}.mov", 14, 9 * GB)

    library = folder(me, "Pictures/Photos Library.photoslibrary")
    for i in range(16):
        many(folder(library, f"originals/{i:X}"), "IMG_{:04}.heic", 160, rng.uniform(2, 6) * GB)
    many(folder(library, "resources/derivatives"), "preview_{}.jpg", 500, 9 * GB)
    for name, count, gb in (("Birds", 90, 7), ("Street", 60, 5), ("Portraits", 45, 4)):
        many(folder(me, f"Pictures/Raw/{name}"), "DSC_{:04}.nef", count, gb * GB, 0.2)

    for artist in ("The Paper Boats", "Night Garden", "Marlow & Finch", "Tin Orchard", "Low Tide"):
        for album in range(1, 5):
            many(
                folder(me, f"Music/Library/{artist}/Album {album}"),
                "{:02} Track.m4a",
                11,
                rng.uniform(0.3, 0.9) * GB,
            )
    for song in ("Harbour Lights", "Slow Train"):
        many(folder(me, f"Music/Sessions/{song}.logicx/Media"), "Take {}.wav", 24, 3.5 * GB)

    papers = folder(me, "Documents")
    fill(folder(papers, "Thesis"), [("Thesis.docx", 48 * MB), ("Sources.pdf", 610 * MB)])
    many(folder(papers, "Thesis/Papers"), "Paper {}.pdf", 80, 1.6 * GB)
    many(folder(papers, "Recipes"), "Recipe {}.pdf", 60, 0.7 * GB)
    many(folder(papers, "Taxes"), "Statement {}.pdf", 40, 0.4 * GB)
    many(folder(papers, "Presentations"), "Talk {}.key", 12, 3.2 * GB)
    fill(folder(papers, "Virtual Machines"), [("Linux.qcow2", 34 * GB), ("Test.vdi", 12 * GB)])

    fill(
        folder(me, "Downloads"),
        [
            ("installer.dmg", 6.1 * GB),
            ("old-laptop-backup.zip", 21 * GB),
            ("dataset.tar.gz", 8.4 * GB),
            ("concert.mp4", 3.9 * GB),
            ("manual.pdf", 90 * MB),
        ],
    )
    many(folder(me, "Downloads"), "download-{}.zip", 25, 4 * GB, 1.0)

    for project, weight in (("weather-app", 3.1), ("robot-arm", 2.2), ("website", 1.4)):
        code = folder(me, f"Projects/{project}")
        for package in range(24):
            many(folder(code, f"node_modules/package-{package}"), "file{}.js", 20, weight * GB / 24)
        many(folder(code, ".git/objects"), "pack-{}", 9, weight * GB / 4)
        many(folder(code, "src"), "module{}.py", 30, 20 * MB)
    many(folder(me, "Library/Developer/CoreSimulator/Devices"), "image-{}", 6, 18 * GB)
    many(folder(me, "Library/Developer/Xcode/DerivedData"), "build-{}.o", 180, 9 * GB)
    for app, size in (("Browser", 5.0), ("Music Player", 7.0), ("Maps", 3.0), ("Chat", 4.0)):
        many(folder(me, f"Library/Caches/{app}"), "cache-{}", 130, size * GB)
    for app, size in (("Mail", 6.0), ("Notes", 2.0), ("Chess Club", 5.0)):
        many(folder(me, f"Library/Application Support/{app}"), "data-{}.db", 24, size * GB)


def system(root: Dir) -> None:
    """Fill the pretend disk's folders outside the home folder."""
    sizes: tuple[tuple[str, float], ...] = (
        ("Film Editor", 11),
        ("Space Explorer", 26),
        ("Photo Studio", 7),
        ("Office Suite", 9),
        ("Music Maker", 14),
        ("Code Editor", 1.2),
        ("Browser", 0.9),
        ("Chess Club", 2.3),
    )
    for app, size in sizes:
        inside = folder(root, f"Applications/{app}.app/Contents")
        many(folder(inside, "Resources"), "asset{}.pak", 14, size * GB * 0.8, 1.0)
        many(folder(inside, "Frameworks"), "lib{}.dylib", 20, size * GB * 0.2)
    many(folder(root, "Library/Audio/Loops"), "Loop {}.caf", 220, 8 * GB)
    many(folder(root, "Library/Printers"), "driver{}", 30, 1.5 * GB)
    many(folder(root, "opt/tools/lib"), "lib{}.a", 60, 4 * GB)
    many(folder(root, "private/var/vm"), "sleepimage{}", 1, 4 * GB)


def main(out: Path) -> None:
    """Save the pretend scan, and the settings to show it with, in the folder ``out``."""
    os.environ["DISKMAP_SUPPORT_DIR"] = str(out)
    root = Dir(ROOT, mtime=now)
    home(root)
    system(root)
    tree = Tree(root=root, real_root=ROOT, scanned_at=float(now), elapsed=9.0)
    tree.add_totals()
    store.save(tree, keep_earlier=False)
    Settings(colour_by="kind", show_list=True, update_checks="off").save()
    print(f"Saved {tree.root.count:,} pretend files, {tree.root.size / GB:.0f} GB, in {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
