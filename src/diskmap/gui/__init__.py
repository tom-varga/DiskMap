"""PySide6 desktop GUI.

All PySide6 imports are deferred into run_gui() so importing this package (and therefore the CLI)
stays cheap.
"""

from __future__ import annotations

import logging
import sys

from .. import __version__

log = logging.getLogger("diskmap.gui")

APP_NAME = "DiskMap"
APP_VERSION = __version__


def run_gui(argv: list[str] | None = None, path: str | None = None) -> int:
    """Start the Qt application, showing the map of ``path``, or the home page without one.

    Returns:
        The event loop's exit code. If a QApplication already exists (as under pytest-qt), the
        loop isn't started and 0 is returned.
    """
    from ..scan.store import make_private

    make_private()
    _configure_logging()

    from PySide6.QtWidgets import QApplication

    existing = QApplication.instance()
    owns_app = existing is None
    if owns_app:
        _name_menu_bar()
    app = QApplication(argv if argv is not None else sys.argv) if existing is None else existing
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)

    from .main_window import MainWindow

    window = MainWindow()
    window.show()
    if path:
        window.open_path(path)
    else:
        window.go_home()
    return int(app.exec()) if owns_app else 0


def _name_menu_bar() -> None:
    """Show the app's name in the menu bar, rather than "python", when run from a checkout.

    macOS takes the name from the running program's bundle, which is Python's unless this is the
    packaged app, and Qt takes "About", "Hide" and "Quit" from there too. It's read when the
    QApplication is made, so this has to come first.
    """
    try:
        from Foundation import NSBundle

        NSBundle.mainBundle().infoDictionary()["CFBundleName"] = APP_NAME
    except Exception:
        log.warning("could not set the name in the menu bar", exc_info=True)


def _configure_logging(root: logging.Logger | None = None) -> None:
    """Log to the console and to a rotating file in Application Support."""
    root = root if root is not None else logging.getLogger()
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    fmt = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter(fmt, datefmt="%H:%M:%S"))
    root.addHandler(console)
    try:
        from logging.handlers import RotatingFileHandler

        from ..scan.store import support_dir

        log_dir = support_dir()
        log_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(log_dir / "diskmap.log", maxBytes=2_000_000, backupCount=3)
        handler.setFormatter(logging.Formatter(fmt, datefmt="%Y-%m-%d %H:%M:%S"))
        root.addHandler(handler)
    except OSError:
        log.warning("could not open the log file; logging to the console only", exc_info=True)
