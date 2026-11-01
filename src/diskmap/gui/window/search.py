"""Searching names, and stepping through the matches."""

from __future__ import annotations

from ...layout.search import Matches
from ...scan.tree import join
from ...units import fmt_count, fmt_size
from ..find import EVERYWHERE, HERE
from .base import WindowBase


class Searching(WindowBase):
    """The main window's search."""

    def focus_search(self) -> None:
        """Go ▸ Find: put the cursor in the search field."""
        if self.on_map:
            self.search.setFocus()
            self.search.selectAll()

    def _search_again(self) -> None:
        """Search the tree as it is now: it was replaced, changed, or is counted differently."""
        self.finder.set_tree(self.tree, self.map.logical)

    def _search_started(self, query: str) -> None:
        self.panel.clear_kind()
        self._hit_pos = -1
        self._set_search_status(f"Searching for “{query}”…")
        self._update_actions()

    def _search_scope_changed(self, mode: str) -> None:
        """Look in was changed: remember it, and search again there."""
        self.settings.search_scope = mode
        self.settings.save()
        self.finder.set_mode(mode)

    def search_now(self) -> None:
        """Return in the search field: show the results in the list, the first one chosen.

        The map points the first one out without zooming, and the arrow keys move through the
        rest; Find Next (⌘G) is what zooms to each match in turn.
        """
        matches = self.finder.finish_now()
        if matches is None or not matches.hits:
            return
        if not self.act_show_list.isChecked():
            self.act_show_list.trigger()
        self.panel.tabs.setCurrentWidget(self.panel.searching)
        rows = self.panel.searching.matches
        first = rows.topLevelItem(0)
        if first is not None:
            rows.setCurrentItem(first)
            rows.setFocus()

    def _search_where(self) -> str:
        """Say where the search looked: "everywhere", or "in" or "directly in" a folder."""
        path = self.finder.scope_path
        if self.finder.mode == EVERYWHERE or path is None:
            return "everywhere"
        shown = self.root_name if self.tree is not None and path == self.tree.root.path() else path
        return f"directly in {shown}" if self.finder.mode == HERE else f"in {shown}"

    def _search_finished(self, matches: Matches | None) -> None:
        self._hit_pos = -1
        self.map.set_matches(matches)
        self.panel.set_search(matches, self._search_where())
        if matches is None:
            self._set_search_status("")
            self._update_actions()
            return
        if self.panel.isVisible():
            self.panel.tabs.setCurrentWidget(self.panel.searching)
        if not matches.count:
            self._set_search_status(
                f"Nothing {self._search_where()} is named like “{matches.query}”."
            )
        else:
            self._set_search_status(
                f"{fmt_count(matches.count, 'match', 'matches')} for “{matches.query}” "
                f"{self._search_where()} ({fmt_count(matches.folders, 'folder')}, "
                f"{fmt_size(matches.size)})  ·  Return lists them, ⌘G zooms to each"
            )
        self._update_actions()

    def _set_search_status(self, text: str) -> None:
        self._search_status = text
        self._show_item(None)

    def find_next(self, step: int = 1) -> None:
        """Show the next match (or the previous one, for ``step`` -1), largest first."""
        matches = self.finder.finish_now()
        if matches is None or not matches.hits or self.tree is None:
            return
        self._hit_pos = (self._hit_pos + step) % len(matches.hits)
        hit = matches.hits[self._hit_pos]
        self.reveal(hit.dir, hit.index)
        which = f"{self._hit_pos + 1:,} of {matches.count:,}"
        if matches.count > len(matches.hits):
            which += f" (the {len(matches.hits):,} largest can be shown)"
        path = hit.dir.path() if hit.is_folder else join(hit.dir.path(), [hit.name()])
        # After selecting, which shows the selected item: this line says which match it is.
        self.info.setText(f"Match {which}: {path}  ·  {fmt_size(hit.size)}")
