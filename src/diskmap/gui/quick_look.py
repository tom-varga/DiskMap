"""Quick Look: macOS's preview panel, the one Finder opens with Space.

DiskMap used to run ``qlmanage -p``, but that's a debugging tool, and on macOS 27 it crashes on
every movie (an exception in AVKit's ``setHighlightedTimeRanges:``). The panel itself, run in
this process through PyObjC, previews the same files without trouble.

The panel is shown with ``orderFront:`` rather than made key, so DiskMap keeps the keyboard: Space
closes the panel or moves it to another file, and the hover card keeps following the mouse.
"""

from __future__ import annotations

from functools import cache
from typing import Any

_QUICK_LOOK_UI = "/System/Library/Frameworks/Quartz.framework/Frameworks/QuickLookUI.framework"


@cache
def _classes() -> tuple[Any, Any]:
    """Load QuickLookUI and define the panel's data source, once per process."""
    import objc
    from Foundation import NSURL, NSBundle, NSObject

    if not NSBundle.bundleWithPath_(_QUICK_LOOK_UI).load():
        raise OSError("macOS's Quick Look framework couldn't be loaded")

    class DiskMapPreviewSource(NSObject):
        """Hands the panel the one file to show (NSURL is a QLPreviewItem)."""

        path = ""

        @objc.typedSelector(b"q@:@")
        def numberOfPreviewItemsInPreviewPanel_(self, panel: Any) -> int:
            return 1

        @objc.typedSelector(b"@@:@q")
        def previewPanel_previewItemAtIndex_(self, panel: Any, index: int) -> Any:
            return NSURL.fileURLWithPath_(self.path)

    return objc.lookUpClass("QLPreviewPanel"), DiskMapPreviewSource


class QuickLook:
    """The Quick Look panel, showing one file or folder at a time."""

    def __init__(self) -> None:
        self._source: Any = None
        # The panel switches items and closes a moment after it's asked to, so whether it's open
        # is kept here rather than read back from it.
        self._open = False

    @property
    def path(self) -> str | None:
        """Return what the panel shows, or None when it's closed."""
        return self._source.path if self.is_open() else None

    def is_open(self) -> bool:
        """Return True while the panel is on screen (the user may close it themselves)."""
        if not self._open:
            return False
        if not _classes()[0].sharedPreviewPanel().isVisible():
            self._open = False  # closed with its own close button or Esc
        return self._open

    def show(self, path: str) -> None:
        """Preview ``path``, opening the panel or switching it to this item."""
        panel_class, source_class = _classes()
        if self._source is None:
            self._source = source_class.alloc().init()
        self._source.path = path
        panel = panel_class.sharedPreviewPanel()
        panel.setDataSource_(self._source)
        panel.reloadData()
        panel.orderFront_(None)
        self._open = True

    def close(self) -> None:
        """Close the panel, if it's open."""
        if self.is_open():
            _classes()[0].sharedPreviewPanel().orderOut_(None)
        self._open = False
