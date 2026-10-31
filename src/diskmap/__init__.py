"""See where disk space goes, as a zoomable map of nested blocks."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version

try:
    __version__ = _pkg_version("diskmap")
except PackageNotFoundError:
    # No installed/editable dist-info to read from - e.g. running straight
    # out of a checkout without `uv sync`.
    __version__ = "0.0.0+unknown"
