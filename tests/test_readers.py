from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from diskmap.scan import bulk, fallback
from helpers import write


def as_dict(listing):
    return {
        name: (listing.sizes[i], listing.logical[i], listing.mtimes[i])
        for i, name in enumerate(listing.names)
    }


def test_bulk_matches_lstat(sample: Path):
    listing = bulk.list_dir(str(sample / "media"), bulk.new_buffer())
    for name, (alloc, logical, mtime) in as_dict(listing).items():
        st = os.lstat(sample / "media" / name)
        assert (alloc, logical, mtime) == (st.st_blocks * 512, st.st_size, int(st.st_mtime))
    assert sorted(listing.names) == sorted(os.listdir(sample / "media"))


def test_bulk_and_fallback_agree(sample: Path):
    for folder in (sample, sample / "docs", sample / "media"):
        a = bulk.list_dir(str(folder), bulk.new_buffer())
        b = fallback.list_dir(str(folder), None, os.stat(folder).st_dev)
        assert as_dict(a) == as_dict(b)
        assert sorted(a.dirs) == sorted(b.dirs)
        assert len(a.links) == len(b.links)
        assert [fid for _, fid in sorted(a.links)] == [fid for _, fid in sorted(b.links)]


def test_awkward_names_survive(sample: Path):
    names = bulk.list_dir(str(sample / "media"), bulk.new_buffer()).names
    assert "with space and\nnewline" in names
    # APFS keeps the normalisation a name was created with; compare with what listdir sees.
    assert next(n for n in os.listdir(sample / "media") if n.startswith("caf")) in names


def test_symlink_is_a_file_not_a_folder(sample: Path):
    listing = bulk.list_dir(str(sample / "media"), bulk.new_buffer())
    assert "to-docs" in listing.names
    assert not any(name == "to-docs" for name, _ in listing.dirs)


def test_hard_links_are_reported(sample: Path):
    listing = bulk.list_dir(str(sample), bulk.new_buffer())
    (index, fileid) = listing.links[0]
    assert listing.names[index] == "a.bin"
    assert fileid == os.stat(sample / "a.bin").st_ino


def test_small_buffer_takes_several_calls(tmp_path: Path):
    for i in range(300):
        write(tmp_path / f"file-{i:04d}-with-a-longish-name.txt", i)
    listing = bulk.list_dir(str(tmp_path), bulk.new_buffer(2048))
    assert len(listing.names) == 300
    assert sorted(listing.logical) == list(range(300))


def test_unreadable_folder_raises(tmp_path: Path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        with pytest.raises(PermissionError):
            bulk.list_dir(str(locked), bulk.new_buffer())
    finally:
        locked.chmod(0o755)


@pytest.fixture
def mounted(tmp_path: Path):
    """A tiny APFS disk image attached inside tmp_path/outer/mnt."""
    outer = tmp_path / "outer"
    (outer / "mnt").mkdir(parents=True)
    write(outer / "outside.bin", 5000)
    image = tmp_path / "tiny.dmg"
    try:
        subprocess.run(
            ["hdiutil", "create", "-size", "8m", "-fs", "APFS", "-volname", "Tiny", str(image)],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["hdiutil", "attach", "-nobrowse", "-mountpoint", str(outer / "mnt"), str(image)],
            check=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError) as e:
        pytest.skip(f"hdiutil unavailable: {e}")
    write(outer / "mnt" / "inside.bin", 100_000)
    yield outer
    subprocess.run(["hdiutil", "detach", "-force", str(outer / "mnt")], capture_output=True)


@pytest.mark.mount
def test_mount_points_are_not_entered(mounted: Path):
    a = bulk.list_dir(str(mounted), bulk.new_buffer())
    b = fallback.list_dir(str(mounted), None, os.stat(mounted).st_dev)
    for listing in (a, b):
        assert listing.mounts == ["mnt"]
        assert listing.dirs == []
