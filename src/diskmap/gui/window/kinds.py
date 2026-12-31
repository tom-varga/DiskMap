"""Coloring by kind of file, and lighting up a kind."""

from __future__ import annotations

from ...layout import kinds
from ...layout.kinds import KindHighlight, KindIndex
from ...scan.tree import Tree
from ...units import fmt_size
from .base import WindowBase


def _tree_key(tree: Tree | None) -> tuple[int, int, int] | None:
    """Return something that changes when ``tree`` is replaced or changed (a file trashed)."""
    return (id(tree), tree.root.size, tree.root.count) if tree is not None else None


class Kinds(WindowBase):
    """The main window's coloring by kind."""

    def _set_colour_by(self, how: str) -> None:
        self.settings.colour_by = how
        self.settings.save()
        if self._then is not None or self._compare_path is not None:
            self.stop_comparing()  # its colors would hide the ones just chosen
        # Keep the menu's choices and the button's toggle in step, whichever was used.
        self.act_colour_folder.setChecked(how == "folder")
        self.act_colour_kind.setChecked(how == "kind")
        self.act_colour_toggle.setChecked(how == "kind")
        self._update_kinds()

    def _kinds_needed(self) -> bool:
        return self.settings.colour_by == "kind" or self.panel.showing_kinds

    def _update_kinds(self) -> None:
        """Work out the kinds for the tree as it is now, if the map or the list needs them.

        Until a new index is ready the old one stays in use, so the colors don't flicker
        after a file is trashed.
        """
        tree = self.tree
        current = self.kinds
        fresh = (
            current is not None
            and current.tree is tree
            and current.logical == self.map.logical
            and self._kinds_key == _tree_key(tree)
        )
        if tree is None:
            self._kinds_work.cancel()
            self.kinds = None
        elif not fresh and self._kinds_needed():
            index = KindIndex(tree, self.map.logical)
            key = _tree_key(tree)

            def done() -> None:
                self.kinds, self._kinds_key = index, key
                self._show_kinds()
                chosen = self.panel.kinds.chosen()
                if chosen is not None:
                    self._kind_chosen(chosen)  # light it up from the new totals

            self._kinds_work.start(lambda: index.step(2000), done)
        self._show_kinds()

    def _show_kinds(self) -> None:
        by_kind = self.settings.colour_by == "kind"
        self.map.set_kinds(self.kinds if by_kind else None)
        self.panel.set_kind_index(self.kinds)

    def _kind_chosen(self, kind: int) -> None:
        """Light up a kind of file on the map, or stop (``kind`` -1)."""
        if kind < 0 or self.kinds is None:
            if self.map.matches is not None and not self.finder.query:
                self.map.set_matches(None)
                self._set_search_status("")
            return
        self.search.clear()  # one highlighting at a time
        self.map.set_matches(KindHighlight(self.kinds, kind))
        top = self.map.top or self.kinds.tree.root
        share = self.kinds.totals(top)
        where = top.path() if top.parent else self.root_name
        self._set_search_status(
            f"{kinds.NAMES[kind]}: {fmt_size(share.sizes[kind])} of {fmt_size(share.total)} "
            f"in {where}, lit up"
        )
