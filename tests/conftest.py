from __future__ import annotations

import os
import subprocess
from pathlib import Path

# Draw the GUI tests' windows off-screen. This must be set before the QApplication is made, which
# pytest-qt does when the first test asks for it. Without it every test run opened real windows
# on the screen, which also made tests that depend on focus fail now and then. The screen is
# 1600 x 1000, like a laptop's, rather than the default 800 x 800, which is narrower than the
# window can be.
_SCREEN = Path(__file__).with_name("offscreen.json")
os.environ["QT_QPA_PLATFORM"] = f"offscreen:configfile={_SCREEN}"

import pytest  # noqa: E402

from helpers import write  # noqa: E402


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


@pytest.fixture(autouse=True)
def _no_icloud(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the user's own iCloud Drive, and the space left in their plan, out of the tests."""
    from diskmap.scan import cloud

    monkeypatch.setattr(cloud, "FOLDER", str(tmp_path / "Mobile Documents"))
    monkeypatch.setattr(
        cloud, "QUOTA_COMMAND", ("/bin/echo", "5000000000 bytes of quota remaining")
    )


@pytest.fixture(autouse=True)
def _no_update_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the tests off the network."""
    from diskmap import updates

    monkeypatch.setattr(updates, "COMMAND", ("/usr/bin/false",))


@pytest.fixture(autouse=True)
def _no_modals(monkeypatch: pytest.MonkeyPatch) -> None:
    """An unexpected modal wedges the offscreen event loop forever."""
    from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox

    for name in ("information", "warning", "critical", "about", "question"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(QDialog, "exec", lambda self, *a, **k: 0)
    # The static convenience dialogs run their own C++ event loop, which the
    # exec() patch above doesn't reach. Default: cancelled.
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: ""))


@pytest.fixture(autouse=True)
def _no_snapshot_removal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any test that would really remove Time Machine snapshots, directly or as root."""
    real_run = subprocess.run

    def guarded(command, *args, **kwargs):
        if any("localsnapshots" in str(part) and "list" not in str(part) for part in command):
            raise AssertionError(f"a test tried to remove snapshots: {command}")
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", guarded)
