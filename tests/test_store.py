from __future__ import annotations

from pathlib import Path

import pytest

from diskmap.scan import store, walker
from helpers import write


def snapshot(tree):
    return [
        (d.path(), d.mtime, d.error, d.names, list(d.sizes), list(d.logical), list(d.mtimes))
        for d in tree.dirs()
    ]


def test_round_trip(sample: Path):
    tree = walker.scan(str(sample), display_root="/Shown")
    back = store.loads(store.dumps(tree))
    assert snapshot(back) == snapshot(tree)
    assert (back.root.size, back.root.count) == (tree.root.size, tree.root.count)
    for attr in ("real_root", "scanned_at", "elapsed", "mounts", "hardlink_dupes", "cancelled"):
        assert getattr(back, attr) == getattr(tree, attr)


def test_round_trip_across_chunks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(store, "_CHUNK", 3)
    for i in range(10):
        write(tmp_path / f"d{i}" / f"sub{i}" / "f.bin", 100 * i)
    tree = walker.scan(str(tmp_path))
    assert snapshot(store.loads(store.dumps(tree))) == snapshot(tree)


def test_save_and_load_default_location(sample: Path, support_dir: Path):
    tree = walker.scan(str(sample))
    path = store.save(tree)
    assert path == store.path_for(str(sample))
    assert path.parent == support_dir / "scans"
    assert not list(path.parent.glob("*.tmp"))
    assert snapshot(store.load(path)) == snapshot(tree)


@pytest.mark.parametrize("data", [b"", b"not a scan", b"\x28\xb5\x2f\xfd garbage"])
def test_garbage_is_rejected(data: bytes):
    with pytest.raises(ValueError):
        store.loads(data)


def test_truncated_file_is_rejected(sample: Path):
    data = store.dumps(walker.scan(str(sample)))
    with pytest.raises(ValueError):
        store.loads(data[: len(data) // 2])


def test_other_format_is_rejected(sample: Path, monkeypatch: pytest.MonkeyPatch):
    data = store.dumps(walker.scan(str(sample)))
    monkeypatch.setattr(store, "FORMAT", store.FORMAT + 1)
    with pytest.raises(ValueError, match="another version"):
        store.loads(data)


def test_header_and_list(tmp_path: Path, sample: Path):
    first = walker.scan(str(sample), display_root="/Shown")
    store.save(first)
    other = tmp_path / "other"
    write(other / "x.bin", 5000)
    second = walker.scan(str(other))
    second.scanned_at = first.scanned_at + 10
    store.save(second)
    (store.support_dir() / "scans" / ("junk" + store.SUFFIX)).write_bytes(b"junk")

    saved = store.list_saved()
    assert [s.real_root for s in saved] == [str(other), str(sample)]  # newest first
    head = store.read_header(store.path_for(str(sample)))
    assert head.display_root == "/Shown"
    assert (head.size, head.logical_size, head.count) == (
        first.root.size,
        first.root.logical_size,
        first.root.count,
    )

    store.remove(saved[0].path)
    assert [s.real_root for s in store.list_saved()] == [str(sample)]
    store.remove(saved[0].path)  # already gone: no error


def test_header_totals_follow_changes(sample: Path):
    tree = walker.scan(str(sample))
    docs = tree.find(str(sample / "docs"))
    tree.remove_dir(docs)
    path = store.save(tree)
    assert store.read_header(path).size == tree.root.size


def test_the_support_folder_is_private(tmp_path, monkeypatch):
    monkeypatch.delenv("DISKMAP_SUPPORT_DIR")
    monkeypatch.setenv("HOME", str(tmp_path))
    folder = store.support_dir()
    folder.mkdir(parents=True)
    folder.chmod(0o755)  # as earlier versions made it
    store.make_private()
    assert folder.is_relative_to(tmp_path) and folder.stat().st_mode & 0o777 == 0o700
