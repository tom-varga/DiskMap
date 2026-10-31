from __future__ import annotations

from pathlib import Path

from click.testing import CliRunner

from diskmap.cli import main
from diskmap.scan import store


def run(*args: str):
    result = CliRunner().invoke(main, list(args), catch_exceptions=False)
    assert result.exit_code == 0, result.output
    return result.output


def test_scan_lists_largest_first(sample: Path):
    out = run("scan", str(sample), "--depth", "2")
    lines = out.splitlines()
    assert lines[0].startswith(f"Scanned {sample} in ")
    assert "7 files in 5 folders" in lines[0]
    assert "extra hard link counted once" in out
    assert "      deep/" in out  # two levels down
    assert "big.bin" not in out  # three levels down
    assert out.index("docs/") < out.index("media/") < out.index("    empty/")
    assert store.path_for(str(sample)).exists()


def test_scan_no_save_and_logical(sample: Path):
    out = run("scan", str(sample), "--no-save", "--logical", "--reader", "scandir")
    assert "(logical sizes)" in out
    assert not store.path_for(str(sample)).exists()


def test_scan_lists_denied_folders(sample: Path):
    locked = sample / "docs"
    locked.chmod(0)
    try:
        out = run("scan", str(sample), "--denied", "--no-save")
    finally:
        locked.chmod(0o755)
    assert "1 folder couldn't be read (1 readable only by its owner or an administrator)" in out
    assert f"  {locked}  (readable only by its owner or an administrator)" in out


def test_limit_summarises_the_rest(sample: Path):
    out = run("scan", str(sample), "--limit", "1", "--no-save")
    assert "… 3 more items" in out


def test_top_uses_the_saved_scan(sample: Path):
    run("scan", str(sample))
    (sample / "docs" / "deep" / "deeper" / "big.bin").unlink()
    out = run("top", str(sample), "-n", "2")
    assert "big.bin" in out.splitlines()[1]  # still there: the saved scan was used
    out = run("top", str(sample), "-n", "2", "--rescan")
    assert "big.bin" not in out
    assert "café.mov" in out or "café.mov" in out


def test_top_folders(sample: Path):
    out = run("top", str(sample), "-n", "1", "--folders")
    assert out.strip().endswith("docs/deep/deeper")


def test_scan_worker_writes_a_readable_result(sample: Path, tmp_path: Path):
    out = tmp_path / "result.dmscan"
    run("scan-worker", str(sample), "--display-root", "/Shown", "--out", str(out))
    assert out.stat().st_mode & 0o777 == 0o644
    tree = store.load(out)
    assert tree.root.name == "/Shown"
    assert tree.real_root == str(sample)


def test_volumes_and_access():
    assert "/" in run("volumes")
    assert run("access").startswith("Full Disk Access: ")


def test_more_found_than_the_volume_uses(sample: Path, monkeypatch):
    from diskmap.scan import volumes

    vol = volumes.Volume("/x", "Fake", "apfs", "/dev/x", 10**9, 10**8, 1000, 0)
    monkeypatch.setattr(volumes, "scanned_volume", lambda real: vol)
    out = run("scan", str(sample), "--no-save")
    assert "The Fake volume uses 1.0 KB: the scan counts" in out
    assert "share space on the disk" in out
