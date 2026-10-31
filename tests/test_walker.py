from __future__ import annotations

import errno
import os
from pathlib import Path

import pytest

from diskmap.scan import bulk, fallback, walker
from diskmap.scan.tree import Dir
from helpers import oracle, write


def test_totals_match_lstat(sample: Path):
    tree = walker.scan(str(sample))
    alloc, logical, files = oracle(str(sample))
    assert (tree.root.size, tree.root.logical_size, tree.root.count) == (alloc, logical, files)


@pytest.mark.parametrize("threads", [1, 3, 8])
@pytest.mark.parametrize("reader", [bulk, fallback])
def test_every_thread_count_and_reader_agree(sample: Path, threads: int, reader):
    tree = walker.scan(str(sample), threads=threads, reader=reader)
    alloc, logical, files = oracle(str(sample))
    assert (tree.root.size, tree.root.logical_size, tree.root.count) == (alloc, logical, files)
    assert tree.folder_count == 6


def test_hard_link_counted_once(sample: Path):
    tree = walker.scan(str(sample))
    assert tree.hardlink_dupes == 1
    files = {f.name: f for d in tree.dirs() for f in d.files()}
    # Whichever path was read first carries the size; the other has 0.
    assert sorted([files["a.bin"].logical, files["a-link.bin"].logical]) == [0, 10_000]


def test_symlinks_are_not_followed(sample: Path):
    tree = walker.scan(str(sample))
    media = tree.find(str(sample / "media"))
    assert media is not None
    assert [c.name for c in media.dirs] == []
    assert "to-docs" in media.file_names()


def test_sparse_file_uses_allocated_size(tmp_path: Path):
    with open(tmp_path / "sparse.img", "wb") as f:
        f.seek(64 * 1024 * 1024)
        f.write(b"x")
    tree = walker.scan(str(tmp_path))
    assert tree.root.logical_size == 64 * 1024 * 1024 + 1
    assert tree.root.size < 1024 * 1024


def test_unreadable_folder_is_recorded_and_scan_goes_on(sample: Path):
    locked = sample / "docs" / "deep"
    locked.chmod(0)
    try:
        tree = walker.scan(str(sample))
    finally:
        locked.chmod(0o755)
    denied = tree.denied()
    assert [d.path() for d in denied] == [str(locked)]
    assert denied[0].error == errno.EACCES
    assert tree.find(str(sample / "media")).count == 3


def test_unreadable_root_raises(tmp_path: Path):
    tmp_path.chmod(0)
    try:
        with pytest.raises(PermissionError):
            walker.scan(str(tmp_path))
    finally:
        tmp_path.chmod(0o755)


def test_display_root_and_real_paths(sample: Path):
    tree = walker.scan(str(sample), display_root="/Shown")
    deeper = tree.find("/Shown/docs/deep/deeper")
    assert deeper is not None
    assert deeper.path() == "/Shown/docs/deep/deeper"
    assert tree.real_path(deeper) == str(sample / "docs" / "deep" / "deeper")
    assert tree.find("/Shown") is tree.root
    assert tree.find("/Shown/nope") is None
    assert tree.find("/Elsewhere") is None


def test_folder_sizes_add_up(sample: Path):
    tree = walker.scan(str(sample))
    for d in tree.dirs():
        assert d.size == sum(d.sizes) + sum(c.size for c in d.dirs)
        assert d.count == len(d.sizes) + sum(c.count for c in d.dirs)


def test_cancel_before_start_leaves_an_empty_tree(sample: Path):
    scanner = walker.Scanner(str(sample))
    scanner.cancel()
    tree = scanner.run()
    assert tree.cancelled
    # The top folder is still read; nothing below it is.
    assert tree.root.count == 1
    assert all(not c.dirs and not c.names for c in tree.root.dirs)


def test_progress_after_run(sample: Path):
    scanner = walker.Scanner(str(sample))
    tree = scanner.run()
    p = scanner.progress()
    assert (p.files, p.dirs) == (tree.root.count, tree.folder_count)


def test_rescan_updates_parents(sample: Path):
    tree = walker.scan(str(sample))
    before = tree.root.size
    deep = tree.find(str(sample / "docs" / "deep"))
    assert isinstance(deep, Dir)
    added = write(sample / "docs" / "deep" / "new.bin", 300_000)
    fresh = walker.rescan(tree, deep)
    grown = os.lstat(added).st_blocks * 512
    assert tree.find(str(sample / "docs" / "deep")) is fresh
    assert fresh.parent is tree.find(str(sample / "docs"))
    assert tree.root.size == before + grown
    assert tree.root.count == oracle(str(sample))[2]
    for d in tree.dirs():
        assert d.size == sum(d.sizes) + sum(c.size for c in d.dirs)


def test_remove_file_updates_parents(sample: Path):
    tree = walker.scan(str(sample))
    deeper = tree.find(str(sample / "docs" / "deep" / "deeper"))
    write(sample / "docs" / "deep" / "deeper" / "small.bin", 10)
    deeper = walker.rescan(tree, deeper)
    index = deeper.file_names().index("big.bin")
    big = deeper.sizes[index]
    before = (tree.root.size, tree.root.count)
    tree.remove_file(deeper, index)
    assert deeper.file_names() == ["small.bin"]
    assert len(deeper.sizes) == len(deeper.logical) == len(deeper.mtimes) == 1
    assert (tree.root.size, tree.root.count) == (before[0] - big, before[1] - 1)
    tree.remove_file(deeper, 0)
    assert deeper.file_names() == [] and deeper.size == 0


def test_remove_dir_updates_parents(sample: Path):
    tree = walker.scan(str(sample))
    docs = tree.find(str(sample / "docs"))
    before = tree.root.size
    tree.remove_dir(docs)
    assert tree.find(str(sample / "docs")) is None
    assert tree.root.size == before - docs.size
    for d in tree.dirs():
        assert d.size == sum(d.sizes) + sum(c.size for c in d.dirs)
        assert d.count == len(d.sizes) + sum(c.count for c in d.dirs)
    with pytest.raises(ValueError):
        tree.remove_dir(tree.root)
