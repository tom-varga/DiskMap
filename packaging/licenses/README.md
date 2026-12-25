# Licenses of what's inside DiskMap.app

DiskMap itself is under the MIT license (`LICENSE`). The app also contains:

| Component | License | Text |
|---|---|---|
| Qt 6, PySide6 and Shiboken6 | LGPL version 3 | `LGPL-3.0.txt`, with `GPL-3.0.txt`, which it builds on |
| Python, and the libraries it includes | PSF License and others | `Python.txt` |
| PyObjC | MIT | `PyObjC.txt` |
| Click | BSD 3-Clause | `Click.txt` |
| PyInstaller's launcher | GPL version 2 or later, with an exception that allows any use in built apps | <https://pyinstaller.org/en/stable/license.html> |

Python's libraries include OpenSSL (Apache 2.0), SQLite (public domain), Zstandard (BSD), libffi
(MIT), XZ (0BSD), bzip2 (BSD-style), zlib (zlib), libmpdec (BSD) and Expat (MIT).

**Qt** is used unmodified, as separate libraries in `Contents/Frameworks/PySide6/Qt/lib`, which
you may replace with your own builds of the same version (then sign the app again with
`codesign --force --deep --sign - DiskMap.app`). Its source code is at
<https://download.qt.io/official_releases/qt/>, PySide6's is at
<https://code.qt.io/cgit/pyside/pyside-setup.git/>, and the licenses of the code Qt itself
includes are listed at <https://doc.qt.io/qt-6/licenses-used-in-qt.html>.
