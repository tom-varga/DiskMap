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
