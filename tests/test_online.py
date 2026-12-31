"""Nothing that's only in iCloud is downloaded by reading it."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from diskmap import clonify
from diskmap.scan import access, bulk, duplicates, online
from diskmap.scan.walker import Scanner, scan
from helpers import write

OFF = 1


def refuse(path: str) -> OSError:
    return OSError(online.ONLINE_ONLY, os.strerror(online.ONLINE_ONLY), path)


def reader(seen: list[int], cloud: str = "") -> SimpleNamespace:
    """The bulk reader, noting the policy it's called with; ``cloud`` is only online."""

    def list_dir(path, buf, dev=0):
        seen.append(online._policy())
        if path == cloud:
            raise refuse(path)
        return bulk.list_dir(path, buf, dev)

    return SimpleNamespace(list_dir=list_dir, new_buffer=bulk.new_buffer)


def test_downloads_are_off_only_inside():
    before = online._policy()
    with online.no_downloads():
        assert online._policy() == OFF
        with online.no_downloads():
            pass
        assert online._policy() == OFF
    assert online._policy() == before != OFF


def test_every_folder_is_read_with_downloads_off(sample: Path):
    seen: list[int] = []
    before = online._policy()
    tree = Scanner(str(sample), reader=reader(seen)).run()
    assert tree.root.count == 7
    assert len(seen) == sum(1 for _ in tree.dirs()) and set(seen) == {OFF}
    assert online._policy() == before


def test_a_folder_only_online_is_left_empty(sample: Path):
    cloud = str(sample / "docs")
    tree = Scanner(str(sample), reader=reader([], cloud)).run()
    docs = tree.find(cloud)
    assert docs.count == 0 and docs.error == online.ONLINE_ONLY
    assert tree.denied() == [docs] and access.locked([docs]) == []
    assert "iCloud" in access.why_denied(docs.error)
    with pytest.raises(OSError, match="Download it first"):
        Scanner(cloud, reader=reader([], cloud)).run()


def test_finding_duplicates_downloads_nothing(tmp_path: Path, monkeypatch):
    for name in ("a", "b"):
        write(tmp_path / "files" / name, 1_200_000)
    seen: list[int] = []
    for name in ("_edges", "_digest"):
        real = getattr(duplicates, name)

        def noting(c, stop, real=real):
            seen.append(online._policy())
            return real(c, stop)

        monkeypatch.setattr(duplicates, name, noting)
    tree = scan(str(tmp_path / "files"))
    found = duplicates.DuplicateFinder(tree, tree.root).run()
    assert found.candidates == 2 and len(seen) >= 2 and set(seen) == {OFF}


def test_a_copy_only_online_isnt_replaced(tmp_path: Path, monkeypatch):
    write(tmp_path / "keep", 5000)
    write(tmp_path / "copy", 5000)

    def same_bytes(a, b, stop=None):
        assert online._policy() == OFF
        raise refuse(a)

    monkeypatch.setattr(clonify, "same_bytes", same_bytes)
    [outcome] = clonify.replace_copies(str(tmp_path / "keep"), [str(tmp_path / "copy")])
    assert not outcome.replaced and "iCloud" in outcome.reason
