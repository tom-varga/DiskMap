from __future__ import annotations

import math
import random
from array import array

import pytest

from diskmap.layout import treemap as tm
from diskmap.scan.tree import Dir, Tree


def make_dir(name: str, files: dict[str, int], parent: Dir | None = None) -> Dir:
    d = Dir(name, parent)
    if parent is not None:
        parent.dirs.append(d)
    if files:
        d.names = "\0".join(files)
        d.sizes = array("q", files.values())
        d.logical = array("q", [s // 2 for s in files.values()])
        d.mtimes = array("q", [0] * len(files))
    return d


@pytest.fixture
def tree() -> Tree:
    root = make_dir("/", {"top.bin": 50_000})
    users = make_dir("Users", {}, root)
    me = make_dir("me", {f"photo{i}.jpg": 10_000 + i * 1000 for i in range(20)}, users)
    make_dir("tiny", {f"t{i}": 20 for i in range(500)}, me)
    apps = make_dir("Applications", {"Big.app": 400_000, "Small.app": 30_000}, root)
    make_dir("Empty", {}, apps)
    t = Tree(root=root, real_root="/", scanned_at=0)
    t.add_totals()
    return t


def overlaps(a: tm.Box, b: tm.Box, eps: float = 1e-6) -> bool:
    return (
        a.x + eps < b.x + b.w
        and b.x + eps < a.x + a.w
        and a.y + eps < b.y + b.h
        and b.y + eps < a.y + a.h
    )


def inside(child: tm.Box, parent: tm.Box, eps: float = 1e-6) -> bool:
    return (
        child.x >= parent.x - eps
        and child.y >= parent.y - eps
        and child.x + child.w <= parent.x + parent.w + eps
        and child.y + child.h <= parent.y + parent.h + eps
    )


@pytest.mark.parametrize("seed", range(5))
def test_squarify_areas_and_bounds(seed: int):
    rng = random.Random(seed)
    sizes = sorted((rng.random() ** 3 for _ in range(rng.randint(1, 60))), reverse=True)
    w, h = rng.uniform(50, 900), rng.uniform(50, 900)
    total = sum(sizes)
    areas = [s * w * h / total for s in sizes]
    rects = tm.squarify(areas, 10, 20, w, h)
    assert len(rects) == len(areas)
    for (x, y, rw, rh), a in zip(rects, areas, strict=True):
        assert rw * rh == pytest.approx(a, rel=1e-6, abs=1e-6)
        assert x >= 10 - 1e-6 and y >= 20 - 1e-6
        assert x + rw <= 10 + w + 1e-6 and y + rh <= 20 + h + 1e-6
    assert sum(rw * rh for _, _, rw, rh in rects) == pytest.approx(w * h)


def test_squarify_keeps_equal_items_square():
    rects = tm.squarify([25.0] * 16, 0, 0, 20, 20)
    assert all(math.isclose(rw, 5) and math.isclose(rh, 5) for _, _, rw, rh in rects)


def test_blocks_are_proportional_and_nested(tree: Tree):
    box = tm.layout(tree.root, 0, 0, 800, 600)
    for b in box.walk():
        for c in b.children:
            assert inside(c, b)
        for i, c in enumerate(b.children):
            for other in b.children[i + 1 :]:
                assert not overlaps(c, other)
        if b.kind == tm.FOLDER and b.children:
            content = (b.w - 4) * (b.h - 15 - 2)
            for c in b.children:
                assert c.w * c.h == pytest.approx(content * c.size / b.size, rel=1e-6)


def test_folders_show_their_names_and_files(tree: Tree):
    box = tm.layout(tree.root, 0, 0, 800, 600)
    names = {b.name for b in box.walk() if b.kind == tm.FILE}
    assert {"top.bin", "Big.app", "photo19.jpg"} <= names
    folders = {b.name: b for b in box.walk() if b.kind == tm.FOLDER}
    assert folders["Users"].titled
    assert "Empty" not in folders  # nothing in it to show


def test_tiny_items_are_merged(tree: Tree):
    box = tm.layout(tree.root, 0, 0, 800, 600)
    tiny = next(b for b in box.walk() if b.kind == tm.FOLDER and b.name == "tiny")
    assert [c.kind for c in tiny.children] == [tm.SMALL]
    assert tiny.children[0].index == 500
    assert tiny.children[0].size == 10_000


def test_detail_limit_stops_division(tree: Tree):
    box = tm.layout(tree.root, 0, 0, 30, 30)
    assert box.titled
    for b in box.walk():
        if b.kind == tm.FOLDER and b.children:
            assert b.w >= 2 * 2 + 4 and b.h >= 15 + 2 + 4
    assert tm.count(tm.layout(tree.root, 0, 0, 5, 5)) == 1


def test_colour_groups_follow_top_level_folders(tree: Tree):
    groups = tm.top_level_groups(tree.root)
    apps, users = tree.find("/Applications"), tree.find("/Users")
    assert groups[apps] == 0  # the largest
    assert groups[users] == 1
    box = tm.layout(tree.root, 0, 0, 800, 600, groups=groups)
    by_name = {b.name: b for b in box.walk()}
    assert by_name["me"].group == by_name["photo19.jpg"].group == 1
    assert by_name["Big.app"].group == 0
    assert by_name["top.bin"].group == -1  # directly in the root
    # Zoomed in, a folder keeps its top-level colour.
    me = tree.find("/Users/me")
    zoomed = tm.layout(me, 0, 0, 800, 600, groups=groups)
    assert zoomed.group == 1
    assert {b.group for b in zoomed.walk()} == {1}


def test_logical_sizes(tree: Tree):
    box = tm.layout(tree.root, 0, 0, 800, 600, logical=True)
    assert box.size == tree.root.logical_size
    big = next(b for b in box.walk() if b.name == "Big.app")
    assert big.size == 200_000


def test_hit_returns_the_path_down(tree: Tree):
    box = tm.layout(tree.root, 0, 0, 800, 600)
    photo = next(b for b in box.walk() if b.name == "photo19.jpg")
    found = tm.hit(box, photo.x + photo.w / 2, photo.y + photo.h / 2)
    assert [b.name for b in found] == ["/", "Users", "me", "photo19.jpg"]
    assert tm.hit(box, -1, 5) == []


def test_zero_sized_tree():
    root = make_dir("/", {"empty.txt": 0})
    Tree(root=root, real_root="/", scanned_at=0).add_totals()
    box = tm.layout(root, 0, 0, 800, 600)
    assert box.children == []
