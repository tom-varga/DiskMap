"""App preferences, kept as JSON in Application Support."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .scan.store import support_dir

log = logging.getLogger("diskmap.settings")


def settings_path() -> Path:
    """Return where preferences are saved."""
    return support_dir() / "settings.json"


@dataclass
class Settings:
    """Everything the user can set."""

    #: The ignore list (see diskmap.layout.ignore).
    ignore: list[str] = field(default_factory=list)
    #: Leave ignored items out of the map. Off shows them, without forgetting the list.
    hide_ignored: bool = True
    #: The main window's size and place when it last closed: Qt's saveGeometry(), in base64.
    window_geometry: str = ""
    #: Keep earlier scans of each root when a new one replaces it, for comparing later.
    keep_earlier_scans: bool = True
    #: Color the map by "folder" (each top-level folder its own color) or by "kind" of file.
    colour_by: str = "folder"
    #: Show the list panel beside the map, and how wide it was last (0: not yet set).
    show_list: bool = False
    list_width: int = 0
    #: Where a search looks: "everywhere", "below" (the folder shown and in it), or "here" (only
    #: directly in the folder shown).
    search_scope: str = "below"
    #: Check for a newer version once a day: "on", "off", or "ask" until the user has chosen.
    update_checks: str = "ask"
    #: When GitHub last answered (0: never), and the newer version it told of, or "".
    update_checked_at: float = 0.0
    update_found: str = ""

    @classmethod
    def load(cls) -> Settings:
        """Read the saved preferences, or the defaults if there are none or they're unreadable."""
        path = settings_path()
        try:
            data = json.loads(path.read_text())
        except FileNotFoundError:
            return cls()
        except (OSError, ValueError) as e:
            log.warning("ignoring unreadable %s: %s", path, e)
            return cls()
        s = cls()
        if isinstance(data, dict):
            ignore = data.get("ignore")
            if isinstance(ignore, list):
                s.ignore = [str(e) for e in ignore if str(e).strip()]
            hide = data.get("hide_ignored")
            if isinstance(hide, bool):
                s.hide_ignored = hide
            geometry = data.get("window_geometry")
            if isinstance(geometry, str):
                s.window_geometry = geometry
            keep = data.get("keep_earlier_scans")
            if isinstance(keep, bool):
                s.keep_earlier_scans = keep
            show_list = data.get("show_list")
            if isinstance(show_list, bool):
                s.show_list = show_list
            colour_by = data.get("colour_by")
            if colour_by in ("folder", "kind"):
                s.colour_by = colour_by
            scope = data.get("search_scope")
            if scope in ("everywhere", "below", "here"):
                s.search_scope = scope
            checks = data.get("update_checks")
            if checks in ("on", "off"):
                s.update_checks = checks
            checked_at = data.get("update_checked_at")
            if isinstance(checked_at, int | float) and not isinstance(checked_at, bool):
                s.update_checked_at = float(checked_at)
            found = data.get("update_found")
            if isinstance(found, str):
                s.update_found = found
            width = data.get("list_width")
            if isinstance(width, int) and not isinstance(width, bool):
                s.list_width = width
        return s

    def save(self) -> None:
        """Write the preferences."""
        path = settings_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2) + "\n")
        tmp.replace(path)

    def add_ignore(self, entry: str) -> bool:
        """Add ``entry`` to the ignore list; return False if it was already there."""
        entry = entry.strip()
        if not entry or entry in self.ignore:
            return False
        self.ignore.append(entry)
        return True
