# DiskMap: notes for Claude

A macOS app that shows disk usage as a zoomable map of nested blocks.
`docs/PLAN.md` is the plan and its status; `docs/DEVELOPER_GUIDE.md` has "Things learned the hard
way", which saves real time.

- **Never modify the user's files.** The app may make only three changes, each after a
  confirmation:
  - Move to Trash, through `finder.trash()`. Tests replace it so they never touch the real Trash.
    Cleaning caches (`cleanup.py`) goes through it too, after checking each folder on the disk.
  - Free Snapshot Space, through `unseen.thin_snapshots()` (`tmutil thinlocalsnapshots`). It
    removes local Time Machine snapshots, never files. A `conftest.py` guard fails any test that
    would run it for real.
  - Replace Copies with Clones, through `clonify.replace_copies()` (decided 2026-10-31). Each
    duplicate is checked byte for byte, then swapped for an APFS clone of the copy kept, with its
    details; contents never change. Tests only run it on their own temporary files.

  Scans are saved in `~/Library/Application Support/DiskMap/` (`$DISKMAP_SUPPORT_DIR` overrides
  it; the tests set it).
- `scan/` and `layout/` must stay Qt-free. The GUI and the CLI share them.
- Scanning `/` reads `/System/Volumes/Data` and shows it as `/` (`volumes.scan_target`). Use
  `Tree.real_path()` for anything that touches the disk, and `Dir.path()` for what's shown.
- Struct layouts for `getattrlistbulk`/`getattrlist` were checked against raw buffers, not taken
  from the man page. Re-check against `lstat` if you change the requested attributes.
- Run `make ci` before calling anything done. GUI tests run offscreen.
- Don't run `make cert` or `diskmap scan --admin` yourself: one creates a keychain and a signing key
  in the user's Library, and the other needs the user's password. Ask the user to run them.
