from __future__ import annotations

import errno
import shlex
import sys
from pathlib import Path

import pytest

from diskmap.scan import access, volumes
from diskmap.units import fmt_count, fmt_size


def test_startup_disk_is_listed():
    vols = volumes.list_volumes()
    root = next(v for v in vols if v.mount_point == "/")
    assert root.name
    assert 0 < root.available < root.capacity
    assert 0 < root.used < root.capacity


def test_volume_for_a_folder(tmp_path: Path):
    vol = volumes.volume_for(str(tmp_path))
    assert str(tmp_path).startswith(vol.mount_point) or vol.mount_point == "/System/Volumes/Data"
    assert vol.fs_type == "apfs"


def test_scanning_the_startup_disk_reads_the_data_volume():
    if not volumes.is_mount_point(volumes.DATA_VOLUME):
        pytest.skip("no separate Data volume")
    assert volumes.scan_target("/") == (volumes.DATA_VOLUME, "/")
    data = volumes.scanned_volume(volumes.DATA_VOLUME)
    assert data is not None and data.used > 0


def test_other_folders_are_scanned_as_they_are(tmp_path: Path):
    assert volumes.scan_target(str(tmp_path) + "/") == (str(tmp_path), str(tmp_path))
    assert volumes.scanned_volume(str(tmp_path)) is None


def test_full_disk_access_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    readable, locked = tmp_path / "readable", tmp_path / "locked"
    readable.mkdir()
    locked.mkdir()
    locked.chmod(0)
    try:
        monkeypatch.setattr(access, "_PROTECTED", (str(tmp_path / "missing"), str(locked)))
        assert access.full_disk_access() is False
        monkeypatch.setattr(access, "_PROTECTED", (str(tmp_path / "missing"), str(readable)))
        assert access.full_disk_access() is True
        monkeypatch.setattr(access, "_PROTECTED", (str(tmp_path / "missing"),))
        assert access.full_disk_access() is None
    finally:
        locked.chmod(0o755)


def test_why_denied():
    assert "privacy" in access.why_denied(errno.EPERM)
    assert "administrator" in access.why_denied(errno.EACCES)
    assert access.why_denied(errno.EIO) == "Input/output error"


def test_admin_command_quotes_awkward_paths():
    root = '/Users/me/My "odd" \\ folder'
    cmd = access.worker_command(root, "/", "/tmp/out.dmscan", 8)
    assert cmd[:4] == [sys.executable, "-B", "-m", "diskmap"]
    script = access.admin_script(cmd)
    assert script.startswith('do shell script "')
    assert script.endswith("with administrator privileges")
    # Undo AppleScript's escaping, then the shell's: the original argv comes back.
    inner = script[len('do shell script "') : script.index('" with prompt')]
    shell = inner.replace('\\"', '"').replace("\\\\", "\\")
    assert shlex.split(shell) == cmd


def test_fmt_size():
    assert fmt_size(0) == "0 bytes"
    assert fmt_size(1) == "1 byte"
    assert fmt_size(999) == "999 bytes"
    assert fmt_size(1000) == "1.0 KB"
    assert fmt_size(67_600_000_000) == "67.6 GB"
    assert fmt_size(999_960_000) == "1.0 GB"
    assert fmt_size(2_000_000_000_000_000_000) == "2000.0 PB"


def test_fmt_count():
    assert fmt_count(1, "file") == "1 file"
    assert fmt_count(2048, "file") == "2,048 files"
    assert fmt_count(2, "child", "children") == "2 children"
