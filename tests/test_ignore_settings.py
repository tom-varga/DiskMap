from __future__ import annotations

from pathlib import Path

from diskmap.layout import ignore
from diskmap.layout import treemap as tm
from diskmap.scan import walker
from diskmap.settings import Settings, settings_path


def test_name_patterns_and_paths(sample: Path):
    tree = walker.scan(str(sample))
    ig = ignore.build(["*.mov", "deep", str(sample / "media"), "", "/no/such/folder"], tree)
    docs = tree.find(str(sample / "docs"))
    assert ig.hides_dir(tree.find(str(sample / "docs" / "deep")))
    assert ig.hides_dir(tree.find(str(sample / "media")))
    assert not ig.hides_dir(docs)
    assert ig.hides_name("café.mov") and ig.hides_name("x.mov")
    assert not ig.hides_name("notes.txt")
    assert ignore.build([], tree) == ignore.NOTHING
    assert not ignore.NOTHING


def test_the_whole_scan_is_never_ignored(sample: Path):
    tree = walker.scan(str(sample))
    assert not ignore.build([str(sample)], tree)


def test_home_folder_entries(sample: Path, monkeypatch):
    monkeypatch.setenv("HOME", str(sample.parent))
    tree = walker.scan(str(sample))
    assert ignore.build(["~/sample/docs"], tree).hides_dir(tree.find(str(sample / "docs")))


def test_ignored_items_merge_into_one_block(sample: Path):
    tree = walker.scan(str(sample))
    ig = ignore.build(["docs", "*.bin"], tree)
    box = tm.layout(tree.root, 0, 0, 800, 600, ignore=ig)
    top_kinds = {b.kind for b in box.children}
    blocks = [b for b in box.walk() if b.kind == tm.IGNORED]
    root_ignored = next(b for b in box.children if b.kind == tm.IGNORED)
    assert tm.IGNORED in top_kinds
    assert root_ignored.index == 2  # docs and a.bin
    assert (
        root_ignored.size
        == tree.find(str(sample / "docs")).size
        + tree.root.sizes[tree.root.file_names().index("a.bin")]
    )
    assert "notes.txt" not in {b.name for b in box.walk()}
    assert box.size == tree.root.size  # the totals still match the disk
    assert len(blocks) == 1


def test_extras_sit_beside_the_contents(sample: Path):
    tree = walker.scan(str(sample))
    extras = [
        tm.Extra(tm.FREE, "Free Space", tree.root.size),
        tm.Extra(tm.UNSEEN, "Not Scanned", 0),
    ]
    box = tm.layout(tree.root, 0, 0, 800, 600, extras=extras)
    assert box.size == 2 * tree.root.size
    free = next(b for b in box.children if b.kind == tm.FREE)
    assert free.name == "Free Space"
    content = (800 - 4) * (600 - 15 - 2)
    assert free.w * free.h == content / 2
    assert not any(b.kind == tm.UNSEEN for b in box.walk())  # zero-sized: left out
    assert [b.kind for b in box.walk()].count(tm.FREE) == 1  # only beside the top's contents


def test_settings_round_trip(support_dir: Path):
    s = Settings.load()
    assert s.ignore == [] and s.hide_ignored
    assert s.add_ignore("node_modules")
    assert not s.add_ignore("node_modules")
    assert not s.add_ignore("  ")
    s.hide_ignored = False
    s.save()
    back = Settings.load()
    assert back.ignore == ["node_modules"] and not back.hide_ignored
    assert settings_path().parent == support_dir


def test_unreadable_settings_fall_back_to_defaults(support_dir: Path):
    support_dir.mkdir(parents=True)
    settings_path().write_text("{not json")
    assert Settings.load() == Settings()
    settings_path().write_text('{"ignore": "oops", "hide_ignored": 3}')
    assert Settings.load() == Settings()
