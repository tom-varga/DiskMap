from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from diskmap.gui import items
from diskmap.layout import treemap as tm
from diskmap.scan import fallback, store, walker
from helpers import oracle, write


def clone(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["/bin/cp", "-c", str(src), str(dst)], check=True)


@pytest.fixture
def cloned(tmp_path: Path) -> Path:
    """a/orig.bin with clones a/copy2.bin and b/copy.bin, and an unrelated file."""
    root = tmp_path / "cloned"
    (root / "a").mkdir(parents=True)
    (root / "a" / "orig.bin").write_bytes(os.urandom(300_000))
    clone(root / "a" / "orig.bin", root / "a" / "copy2.bin")
    clone(root / "a" / "orig.bin", root / "b" / "copy.bin")
    write(root / "a" / "plain.txt", 100)
    if walker.scan(str(root)).clones.counted_once()[0] != 2:
        pytest.skip("this volume doesn't report APFS clones")
    return root


def alloc(path: Path) -> int:
    return os.lstat(path).st_blocks * 512


def sizes(tree, folder: Path) -> dict[str, int]:
    d = tree.find(str(folder))
    return dict(zip(d.file_names(), d.sizes, strict=True))


def test_clones_count_once(cloned: Path):
    tree = walker.scan(str(cloned))
    one = alloc(cloned / "a" / "orig.bin")
    assert tree.root.size == oracle(str(cloned))[0] - 2 * one
    assert tree.clones.counted_once() == (2, 2 * one)
    # The copy whose path sorts first carries the size.
    assert sizes(tree, cloned / "a") == {"orig.bin": 0, "copy2.bin": one, "plain.txt": alloc(cloned / "a" / "plain.txt")}  # fmt: skip
    assert sizes(tree, cloned / "b") == {"copy.bin": 0}
    # Logical sizes are each file's own length.
    assert tree.root.logical_size == oracle(str(cloned))[1]


def test_fallback_reader_counts_every_copy(cloned: Path):
    tree = walker.scan(str(cloned), reader=fallback)
    assert tree.root.size == oracle(str(cloned))[0]
    assert len(tree.clones) == 0


def test_trashing_copies_moves_the_size(cloned: Path):
    tree = walker.scan(str(cloned))
    one = alloc(cloned / "a" / "orig.bin")
    total = tree.root.size
    a = tree.find(str(cloned / "a"))
    tree.remove_file(a, a.file_names().index("copy2.bin"))  # the owner
    assert tree.root.size == total  # other copies remain, so nothing is freed
    assert sizes(tree, cloned / "a")["orig.bin"] == one
    tree.remove_file(a, a.file_names().index("orig.bin"))
    assert tree.root.size == total
    assert sizes(tree, cloned / "b") == {"copy.bin": one}
    b = tree.find(str(cloned / "b"))
    tree.remove_file(b, 0)  # the last copy: now its space is freed
    assert tree.root.size == total - one
    for d in tree.dirs():
        assert d.size == sum(d.sizes) + sum(c.size for c in d.dirs)


def test_indexes_shift_after_removing_an_earlier_file(cloned: Path):
    tree = walker.scan(str(cloned))
    a = tree.find(str(cloned / "a"))
    tree.remove_file(a, a.file_names().index("plain.txt"))
    assert sorted(a.file_names()) == ["copy2.bin", "orig.bin"]
    for i in range(len(a.file_names())):
        found = tree.clones.find(a, i)
        assert found is not None and found[0].index == i


def test_trashing_a_folder_moves_the_size(cloned: Path):
    tree = walker.scan(str(cloned))
    one = alloc(cloned / "a" / "orig.bin")
    total = tree.root.size
    tree.remove_dir(tree.find(str(cloned / "a")))
    assert sizes(tree, cloned / "b") == {"copy.bin": one}
    assert tree.root.size == total - alloc(cloned / "a" / "plain.txt")


@pytest.mark.parametrize("folder", ["a", "b"])
def test_rescanning_part_keeps_counting_once(cloned: Path, folder: str):
    tree = walker.scan(str(cloned))
    total = tree.root.size
    walker.rescan(tree, tree.find(str(cloned / folder)))
    assert tree.root.size == total
    assert tree.clones.counted_once()[0] == 2
    for d in tree.dirs():
        assert d.size == sum(d.sizes) + sum(c.size for c in d.dirs)


def test_saved_scans_keep_the_groups(cloned: Path):
    tree = walker.scan(str(cloned))
    back = store.loads(store.dumps(tree))
    assert back.root.size == tree.root.size
    assert back.clones.counted_once() == tree.clones.counted_once()
    a = back.find(str(cloned / "a"))
    back.remove_file(a, a.file_names().index("copy2.bin"))
    assert back.root.size == tree.root.size


def test_tooltips_say_where_the_space_is_counted(cloned: Path):
    tree = walker.scan(str(cloned))
    a, b = tree.find(str(cloned / "a")), tree.find(str(cloned / "b"))
    owner_box = tm.Box(0, 0, 1, 1, tm.FILE, 1, 0, a, "copy2.bin", a.file_names().index("copy2.bin"))
    owner = items.item_for(owner_box, tree)
    assert owner.copies == 2 and owner.counted_at == ""
    rows = items.describe(owner).rows
    assert ("Shared", "with 2 other copies (APFS clones), so it's counted once") in rows
    assert ("Counted", "here") in rows

    copy = items.item_for(tm.Box(0, 0, 1, 1, tm.FILE, 1, 0, b, "copy.bin", 0), tree)
    assert copy.counted_at == str(cloned / "a" / "copy2.bin")
    assert ("Counted", f"at {cloned / 'a' / 'copy2.bin'}") in items.describe(copy).rows
    assert "counted on another copy" in items.status_text(copy)


def test_cli_reports_clones(cloned: Path):
    from click.testing import CliRunner

    from diskmap.cli import main

    out = CliRunner().invoke(main, ["scan", str(cloned), "--no-save"]).output
    assert "in 2 copies shared with other files (APFS clones), counted once." in out
