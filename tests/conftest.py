from __future__ import annotations

import os
from pathlib import Path

import pytest

from helpers import write


@pytest.fixture
def sample(tmp_path: Path) -> Path:
    """A small tree with nested folders, a hard link, a symlink and awkward names."""
    root = tmp_path / "sample"
    write(root / "a.bin", 10_000)
    write(root / "docs" / "notes.txt", 300)
    write(root / "docs" / "deep" / "deeper" / "big.bin", 200_000)
    write(root / "media" / "café.mov", 50_000)
    write(root / "media" / "with space and\nnewline", 1234)
    (root / "empty").mkdir()
    os.link(root / "a.bin", root / "docs" / "a-link.bin")
    (root / "media" / "to-docs").symlink_to(root / "docs")
    return root


@pytest.fixture(autouse=True)
def support_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep saved scans out of the real Application Support folder."""
    d = tmp_path / "support"
    monkeypatch.setenv("DISKMAP_SUPPORT_DIR", str(d))
    return d
