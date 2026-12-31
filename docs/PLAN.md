# DiskMap: implementation plan

A macOS desktop app that shows where disk space goes, as a zoomable map of nested blocks sized by
how much space each folder and file uses.

Built with Python, PySide6 and uv.

## Status (2026-11-01)

**v1 and Phase 2 are built: milestones 1–14.** `make ci` passes (254 tests), on this Mac and in
GitHub Actions (the repository is `tom-varga/DiskMap`). `make dmg` builds `DiskMap.dmg`.

- **Milestone 3's checks are done:** `make cert` made the signing identity, so Full Disk Access
  survives rebuilds, and admin scans (full, and of just the locked folders) have been run.
- **Phase 2** (milestones 9–14): earlier scans kept and compared, search, the list beside the map
  (This Folder, Search, Largest, Kinds, Changes, Duplicates), coloring by kind, and duplicates.
- **Added along the way:**
  - **Viewing files:** Finder's Quick Look panel on Space, and the hover card that explains Not
    Scanned.
  - **Freeing space:** Free Snapshot Space, and Replace Copies with Clones.
  - **Small items:** opening a block of small items.
  - **The window:** native buttons, and a window that can be made about 820 points narrow.
  - **Under the hood:** the main window split into parts (`gui/window/`), and GUI tests that
    really run off-screen.
- **Cleaning up caches** (2026-12-27): a Caches tab and `diskmap caches` list what developer tools
  can make again (Cargo's `target`, `node_modules`, agents' worktrees and more) and move what's
  chosen to the Trash. Git is asked about each worktree first.
- **Changes DiskMap may make** are listed in `CLAUDE.md`: Move to Trash, removing local snapshots,
  and replacing duplicate copies with clones, each only after a confirmation.

### Acceptance test (2026-10-31)

| Check | Goal | Result |
|---|---|---|
| Full scan of Macintosh HD | under 30 s | **11.9 s**: 2.58M files, 345k folders, 699.0 GB |
| Memory | under 600 MB | CLI scan and save: 470 MB. App with the map open: 547 MB. |
| Map after a scan | under 0.5 s | Opening the saved scan takes 0.83 s; the first draw takes 52 ms. |
| Hover | instant | 6 µs to find the block and build its tooltip |
| Totals against `du -sk` | equal | Equal for `~/Library`, `/Applications`, `/opt`, `~/Movies`, `~/Projects` and `External/Everything` |
| External drive on its own | works | `/Volumes/External`: 68k files in 0.5 s |
| Not Scanned shrinks with Full Disk Access, then with an admin scan | — | **Yes** (2026-10-31): 856 unreadable folders without either, 249 with Full Disk Access, 70 after an admin scan, all protected by macOS from everyone. What's left unseen is mostly local Time Machine snapshots. |
| First scan after a restart | — | **Not measured:** every timing above had folder data cached |

**Found by the acceptance test, and fixed: APFS clones were counted once per copy.**
- The scan of External added up to 688.9 GB on a volume using 555.8 GB, because files that
  share blocks (such as clones an app exported) were each counted in full, as `du` counts
  them.
- **Now each clone group is counted once.** The bulk reader asks for `ATTR_CMNEXT_CLONEID` and
  `ATTR_CMNEXT_CLONE_REFCNT`. The copy whose path sorts first carries the group's size, and the
  others show 0 bytes. Trashing a copy hands the size to the next one, and rescans and saved
  scans keep the groups.
- **External:** 515.2 GB found (173.6 GB of clones counted once), so 40.6 GB isn't seen. The
  drive has no snapshots. Of the 4 folders the scan can't read, its Trash (`.Trashes`) is the
  likeliest place for that space.
- **Macintosh HD:** 656.6 GB found, after 42.4 GB of clones in 61,554 copies were counted once.
- **Speed:** asking for clone IDs costs nothing measurable (14.3 s with, 14.4 s without, on a
  busier machine than the timings above).
- **Changed copies:** a copy changed after cloning gets a clone ID of its own and counts in full,
  so totals can run slightly high, never low.

### What's built

- **The full scan of Macintosh HD:**
  - 2.57M files in 340k folders, 697.3 GB, in 11.9 s
  - about 400 MB of memory at peak, under the 600 MB goal, so files didn't need folding
  - saved in 0.5 s as a 24 MB file, and loaded again in 0.7 s
- **Accuracy:** the total for `~/Library` matches `du -sk` exactly (198.64 GB).
- **Not seen:** 160.6 GB of the Data volume's 857.9 GB. 856 folders couldn't be read:
  - 679 were blocked by privacy protection (`EPERM`), which Full Disk Access fixes
  - 177 are readable only by their owner (`EACCES`), which an admin scan fixes
- **The map (milestone 4):**
  - Laying out the whole disk at window size takes 11 ms (about 4,300 blocks).
  - Drawing it at Retina resolution takes about 30 ms, or 290 ms the first time, while font
    caches fill.
  - `diskmap gui` and `DiskMap.app` open the saved scan of the startup disk, or scan it first.
    The status bar says what wasn't seen and whether the app has Full Disk Access.
- **Moving around the map (milestone 5):**
  - Hovering outlines a block and shows its details in a tooltip and in the status bar. Each
    lookup takes 6 µs on the full disk, and the map isn't redrawn.
  - Click selects. Double-clicking a title strip zooms into that folder, and double-clicking a file
    zooms into the folder holding it.
  - Every folder in the breadcrumb is a link back to it, and Back, Forward, Enclosing Folder and
    Show Whole Scan are in the Go menu.
  - The Item menu and the right-click menu offer Quick Look (Space), Open, Show in Finder, Copy
    Path, Rescan This Folder and Move to Trash (⌘⌫). Trashing asks first, updates the map and the
    saved scan, and leaves the item in the Trash so Put Back works.
  - Scan Folder… is now **New Scan…** (⌘N), because ⌘O opens the selected item.
- **The home page (milestone 6):**
  - DiskMap opens to it, or to the map when `diskmap gui PATH` names a folder. Go › Home (⇧⌘H)
    and the Home button return to it.
  - **Locations** shows every mounted disk with a used/free bar, plus your home folder. Each says
    when it was last scanned. Clicking one opens its saved scan, or scans it.
  - **Recent Scans** lists saved scans, newest first, with their size and date, and has Open,
    Rescan and Remove buttons. Remove forgets the saved scan only.
  - **The access banner** says whether DiskMap has Full Disk Access, and offers to turn it on. Once
    it's on, the banner points to Rescan as Administrator for the rest.
  - **A progress page** replaces the map during a scan. It shows the counts, the size so far, the
    elapsed time and the folder being read, with a Stop button. Whole-volume scans get a bar that
    fills up against the volume's used space. Stopping returns to wherever the scan started.
  - **Saved-scan format 2** adds the shown root and the totals to the header, so the list reads
    only headers. Format-1 files are left out of the list and scanned again when opened.
- **Extra blocks and the ignore list (milestone 7):**
  - A whole-volume map gets three more blocks beside its contents: **Free Space** (black),
    **Not Scanned** (grey), and **macOS System** (slate), which is the sealed system volume and
    appears for the startup disk only.
  - **Not Scanned** is the volume's own used space minus what the scan found. Double-click it, or
    use View › What Wasn't Scanned…, for a panel that names what it can measure:
    - the folders that couldn't be read, and why
    - local Time Machine snapshots (24 here)
    - purgeable space (about 118 GB here)
    It also offers Full Disk Access and Rescan as Administrator.
  - **The ignore list** takes name patterns (`node_modules`, `*.photoslibrary`) and folder paths
    (`/…` or `~/…`). Ignored items in a folder merge into one hatched "ignored" block, so the
    totals still add up.
    - Add to it from the Item menu (Ignore This Folder, Ignore Everything Named "…"), or edit it
      in **Settings…** (⌘,).
    - View › Leave Out Ignored Items switches it off without forgetting the list.
    - It's kept in `settings.json` in Application Support.
- **Packaging and docs (milestone 8):**
  - **Help ▸ DiskMap Help** shows `docs/USER_GUIDE.md` in a window beside the map. The guide is
    bundled in the app, and every Contents link has a heading to jump to.
  - **About DiskMap** is in the app menu.
  - **`make dmg`** builds `DiskMap.dmg`.
- **Milestone 3 so far:**
  - **Full Disk Access detection works.** From a terminal it reports the terminal app's permission.
  - **`make app` builds a 101 MB `DiskMap.app`.** It signs the app with the `make cert` identity
    when there is one.
  - **`make cert` is written.** The first version put the key in the login keychain, and signing
    then asked for the login keychain's password once per library. It now uses a keychain of its
    own, with no prompts; that was tested on a throwaway keychain. It isn't yet confirmed on this
    Mac that Full Disk Access survives a rebuild.
  - **The admin scan works up to the root step.** It goes through `osascript`, and the frozen
    app's `scan-worker` path is tested too. It still needs one run with your password, to see how
    many of the 856 folders it opens.
- **Not measured yet:** a first scan after a restart.

The CLI is in the README. How the scanner and the map work, and what was learned along the way, is in
`docs/DEVELOPER_GUIDE.md`.

## What the app needs

- **The map:**
  - Folders are nested boxes, each with a title bar.
  - Files are tiles that show their name and size when there's room.
  - Each top-level folder has its own color: Users green, Applications teal, Library blue, System
    purple.
- **Free Space and Not Scanned blocks** beside the volume's contents. Not Scanned is the space the
  app couldn't see.
- **Hover** shows the name, size, modified date and full path.
- **Click to zoom** into a folder. A breadcrumb bar (`Home › Macintosh HD › Users › me › Movies
  (67.6 GB)`) leads back out.
- **The home screen:**
  - lists the mounted disks with free-space bars
  - lists recent scans with their dates
  - has a New Scan button that opens any folder
- **An ignore list.**

DiskMap is not sandboxed, so every disk and folder can be opened directly, with no file
dialog.

## Decisions already made

| Topic | Decision |
|---|---|
| App type | Python desktop app (PySide6), not sandboxed, not on the App Store. Unsigned except for a local signing certificate (see "Seeing everything"). |
| Your files | **Never modified.** The only change the app can make to files is **Move to Trash**, after a confirmation. Nothing is deleted outright. Separately, **Free Snapshot Space** can remove local Time Machine snapshots, also after a confirmation (decided 2026-10-31: running low on space is a main reason to open DiskMap). |
| What "size" means | Space actually allocated on disk, not the file's logical length. Sparse files such as Docker's VM disk then show what they really use. A preference switches to logical size. |
| Hard links | Counted once, at the first path found. |
| Volume boundaries | A scan never crosses into another mounted volume. `/Volumes/External` is scanned on its own. |
| Macintosh HD | The scan reads the Data volume (`/System/Volumes/Data`) and shows its paths as `/Users/…`, `/Applications/…` and so on. macOS links these into `/`, and scanning both would count everything twice. The sealed system volume is one block with its size from the volume itself. |
| Space the scan can't see | Shown as a **Not scanned** block = volume used − total scanned. Clicking it lists the folders that were denied and the known causes: local snapshots, purgeable space, swap. |
| Scanning | `getattrlistbulk()` called through ctypes from a pool of 8 threads. One system call returns a batch of entries with their types and sizes. |
| Saved scans | Each scan is saved, compressed with zstd (in the standard library since Python 3.14), so reopening a recent scan is instant. |
| Name and icon | Our own. |

## Measured so far

Run on this Mac (M4 Pro, 14 cores, Python 3.14.7 with the GIL) with `spikes/scanbench.py` and
`spikes/bulkbench.py`. Every run returned identical totals, which confirms the bulk parser.

**`~/Library`, `/Applications`, `/opt` and `/usr`** (1.48M files, 173k folders, 291 GB):

| Method | 1 thread | 4 threads | 8 threads |
|---|---|---|---|
| `os.scandir` + `lstat` | 30 s | 11.8 s | 18 s |
| `getattrlistbulk` | 22 s | 7.9 s | **6.6 s** |

- `os.scandir` gets slower beyond 4 threads, because the threads compete for Python's GIL.
- `getattrlistbulk` keeps scaling to about 8 threads (250k entries/s) and then levels off. 12
  threads were no faster than 8.

**The whole Data volume:**
- 2.57M files and 340k folders in **11.9 s** with 8 threads.
- 697 GB was found, against 857.9 GB that APFS reports as consumed. About 160 GB was not visible
  to a scan without Full Disk Access or root, and 855 folders were denied.
- These times are with the directory data mostly cached in memory. The first scan after a restart
  will be slower. Measure it in milestone 2.

## Tech stack

- **Python 3.14, uv, direnv,** with the same pyproject, ruff, mypy, pytest, pre-commit, Makefile and
  hatch-vcs versioning.
- **PySide6:** a custom `QWidget` paints the map with `QPainter`. The home screen and dialogs are
  ordinary widgets.
- **ctypes** for `getattrlistbulk`. No compiled extension is needed.
- **PyObjC (Foundation, AppKit)** for Move to Trash (`NSFileManager.trashItemAtURL`), Reveal in
  Finder, volume names and icons.
- **Click CLI** `diskmap` (short alias `dmap`), with `gui`, `scan` and `top` commands. As in
  other projects, the core is Qt-free so the CLI and tests can use it.

## Scanner

### How it works
- Each worker thread takes a folder from a shared queue, opens it, and calls `getattrlistbulk`
  repeatedly into its own 256 KB buffer.
- Attributes requested for each entry:
  - name and type
  - file ID, for hard links
  - modified time
  - link count and allocated size (files)
  - mount status (folders), to stop at mount points
- Subfolders go back on the queue. The scan ends when the queue is empty and no worker is busy.
- **Errors:** a folder that can't be opened is recorded as denied with its path and error, and the
  scan goes on. These records feed the Not scanned panel.
- **Fallback:** a few file systems (some network shares, FAT/exFAT) may not support every attribute.
  Then the scanner falls back to `os.scandir` + `lstat` for that volume.
- **Progress** is reported about 10 times a second: entries found, bytes found, current folder.
- **Cancel** stops the workers at the next folder.

### Data model
A full scan here is about 2.9M entries. One Python object per file would use several GB, so:
- **Folders** are objects with `__slots__`: name, parent, children, total size, file count,
  modified time. That's about 340k objects here.
- **Files** are stored per folder in compact arrays:
  - names joined into one string with an offset array
  - sizes in an `array('q')`
  - modified times in an `array('i')`
- Folder totals are added up once, after the scan.
- **Goal:** under 600 MB of memory for this Mac's full scan. Measure it in milestone 2. If it's far
  over, files too small to ever be drawn get folded into one "small files" entry per folder.

### Rescanning part of the tree
- After Move to Trash, or from **Rescan This Folder** in the menu, only that subtree is scanned again.
- The new totals are then carried up to the root.

### Saved scans
- Saved in `~/Library/Application Support/DiskMap/scans/` as zstd-compressed binary files, one per
  scan root. Earlier scans are kept in `scans/history/` (milestone 9).
- Recents shows the scan date, so you can see how old a saved scan is.

## Seeing everything

The app has three access levels. The home screen shows the current one in a banner, with a
button to go up a level.

| Level | What it sees | How to get it |
|---|---|---|
| **Standard** | Your own files and those of most apps. | Nothing to do. |
| **Full Disk Access** | Also Mail, Messages, Safari, other apps' containers, Time Machine data and other privacy-protected folders. | Turned on once in System Settings › Privacy & Security › Full Disk Access. The button opens that pane directly. |
| **Admin scan** | Also folders only root can read: `/private/var/db`, other users' home folders, and others. | A per-scan option. macOS asks for your password each time. |

- **Detecting Full Disk Access:** the app tries to list a protected folder such as `~/Library/Safari`.
  It shows the result, without guessing.
- **Keeping Full Disk Access across rebuilds:**
  - macOS ties the permission to the app's code signature.
  - PyInstaller signs each build ad hoc, which gives every rebuild a new identity, so the
    permission would be lost after every `make app`.
  - The fix: `make cert` creates a self-signed code-signing certificate once, in a keychain of its
    own. `make app` then signs with it, so every build has the same identity.
  - While developing (`uv run diskmap gui`), the permission comes from the terminal or VS Code
    instead.
- **Admin scan:**
  - The GUI runs `diskmap scan-worker ROOT --out FILE` as root through
    `osascript … with administrator privileges`, which shows the standard macOS password prompt.
  - The worker only reads and writes its results file, which the GUI then loads. It never deletes
    anything.
  - **Scan Locked Folders as Administrator** reads only the folders the scan couldn't open
    (`EACCES`), with `scan-worker --folders`, and merges them into the scan shown. It's quicker
    than a full admin rescan and keeps the map's place.
  - Move to Trash isn't offered for items that only root can access.
- **What no level can show:** APFS local snapshots, purgeable space and swap are not files. They stay
  in the Not scanned block, which names them with sizes where macOS reports them (for example from
  `tmutil listlocalsnapshots`).

## User interface

### Home screen
- **Locations:** every mounted volume with its icon, name and a used/free bar. Clicking one scans it.
- **Recents:** saved scans with the date and size. Clicking one opens it instantly. Each has **Rescan**
  and **Remove** actions.
- **New Scan…** (⌘N) opens a folder picker for scanning any folder.
- **The access banner** (see above).

### Scanning
- A progress view shows the counts, the size so far, the current folder and a Cancel button.
- The map appears when the scan finishes. At the measured speed, a full scan of this Mac takes about
  12–30 s, so drawing a live map during the scan isn't worth the complexity in v1.

### The map
- **Layout:**
  - Squarified treemap, which keeps blocks close to square.
  - Every folder gets a title strip with its name and size, and its contents are laid out inside it.
- **Detail limit:**
  - The layout stops going deeper once a block is under about 4 px.
  - Below that limit, a folder is drawn as one shaded block.
  - Only what can actually be seen is drawn, however many files the folder holds.
- **Colors:**
  - Each top-level folder of the scan root gets a hue, kept the same when you zoom in.
  - Deeper levels are slightly lighter or darker.
  - Free space is black and Not scanned is grey.
- **File tiles** show the name and size when the block is big enough.
- **Hover** shows a tooltip after a short delay, with:
  - the name and size
  - the item count (folders)
  - the modified date
  - the full path
- **Moving around:**

| Action | Effect |
|---|---|
| Click | Select. The status bar shows the path and size. |
| Double-click a folder, or ⌘↓ | Zoom into it |
| ⌘↑ or click the breadcrumb | Zoom out |
| ⌘[ / ⌘] | Back / forward |
| Space | Quick Look the selected item |

- **Right-click menu:**
  - Reveal in Finder
  - Open
  - Quick Look
  - Copy Path
  - Rescan This Folder
  - Ignore This Folder
  - Move to Trash… (confirms with the item's name and size)
- **Redrawing:** the layout is calculated once for each zoom level and window size. A resize lays it
  out again. Hover only looks up which block is under the mouse and doesn't redraw the map.

### Ignore list
- Patterns or paths to leave out of the map, for example `node_modules` or a backup folder.
- Ignored items are added up into one "Ignored" block, so the totals still match the disk.
- Kept in the app preferences.

## Code layout

```
src/diskmap/
  __init__.py
  cli.py              Click: gui / scan / top / scan-worker
  settings.py         app preferences (JSON in Application Support)
  scan/               pure Python, no Qt
    bulk.py           getattrlistbulk through ctypes, entry parsing
    fallback.py       os.scandir + lstat, for volumes without bulk attributes
    walker.py         thread pool, queue, mount boundaries, hard links, cancel, progress
    tree.py           folder objects, compact file arrays, totals, subtree replacement
    store.py          save and load scans (zstd)
    volumes.py        mounted volumes, used/free, Data-volume path mapping, snapshots
    access.py         Full Disk Access check, admin scan launch
  layout/
    treemap.py        squarified layout with title strips, detail limit (pure, testable)
  gui/
    __init__.py       run_gui()
    main_window.py    menus, toolbar, breadcrumb, status bar
    home.py           locations, recents, access banner
    progress.py       scan progress
    map_view.py       painting, hover lookup, zoom, selection, shortcuts
    colours.py
    context_menu.py   Finder, Quick Look, trash, rescan, ignore
    jobs.py           JobRunner for scans
packaging/            app_entry.py, diskmap.spec, make_icon.py, AppIcon.icns
spikes/               benchmark scripts from planning
tests/
docs/                 PLAN.md, USER_GUIDE.md, DEVELOPER_GUIDE.md
```

## Testing

- **Scanner** (built temporary folders, no Qt):
  - totals match an `os.walk` + `lstat` reference
  - hard links counted once
  - symlinks never followed
  - sparse files use allocated size
  - a folder with no read permission is recorded as denied and doesn't stop the scan
  - names with Unicode, spaces, newlines and invalid UTF-8
  - folders with tens of thousands of entries, which need several `getattrlistbulk` calls
  - cancel
  - rescanning a subtree updates every parent's totals
  - saving and loading gives the same tree
- **Layout:**
  - each block's area is proportional to its size
  - blocks never overlap and stay inside their parent
  - the detail limit holds
  - zero-size items are handled
- **GUI** (pytest-qt, offscreen):
  - zooming and the breadcrumb
  - the hover tooltip text
  - context menu actions, with Trash mocked
  - the home screen lists volumes
- **CI** on `macos-latest`, because the scanner uses a macOS system call.
- **Acceptance test on this Mac:**
  - A full scan of Macintosh HD takes under 30 s.
  - The map draws in under 0.5 s after the scan, and hover feels instant.
  - Memory stays under the goal above.
  - Totals for a few folders match `du -sk`.
  - The Not scanned block shrinks with Full Disk Access, and again with an admin scan.
  - A scan of `/Volumes/External` works on its own.

## Milestones

**v1**

1. **Scaffold:**
   - `git init`, uv, pyproject, Makefile, pre-commit, CI (macOS)
   - CLAUDE.md and README, following the playbook
2. **Scanner core:**
   - bulk scanner, walker, tree, mount boundaries, hard links, fallback
   - `diskmap scan` and `diskmap top` (largest files and folders)
   - tests
   - Measure memory and first-scan time after a restart. Settle the data model here.
3. **Access spike (do this early, it's the least certain part):**
   - Full Disk Access detection
   - `make cert` and signing, then confirm the permission survives a rebuild
   - admin scan through `osascript`
   - Find out whether the root process also gets Full Disk Access (see "Risks").
4. **Treemap:** the layout module and its tests, then a map widget that draws a saved scan.
5. **Interaction:**
   - hover, zoom, breadcrumb, back and forward
   - context menu: Finder, Quick Look, Move to Trash, Rescan This Folder
6. **Home screen and scanning:**
   - volumes, recents, saved scans
   - the progress view
   - the access banner
7. **The extra blocks:** Free space, Not scanned with its explanation panel, the ignore list,
   preferences.
8. **Packaging and docs:**
   - `.app`, `.dmg` and icon
   - User Guide and Developer Guide
   - the acceptance test

**Phase 2** (chosen 2026-10-31: features 1, 2, 3, 6 and 7 of the list discussed then)

The order matters. Comparing scans needs earlier scans, and DiskMap overwrites each saved scan
today, so keeping them comes first: by the time the comparison exists, there's something to compare.
The list panel built for the largest files is reused for changes and duplicates.

Timings on Macintosh HD (2.57M files, 340k folders), measured 2026-10-31:
- loading a saved scan: 0.9 s, about 530 MB of memory
- the 1,000 largest files: 0.19 s
- matching every file name against a pattern: 0.43 s
- files of 1 MB or more that share their exact size with another: 15,385, found in 0.08 s

9. **Keep earlier scans** (prerequisite for 13). **Built 2026-10-31.**
   - When a new scan of the same root is saved, the old file moves to
     `scans/history/<root digest>/<scanned_at>.dmscan` instead of being overwritten. Changes made
     to the same scan (Move to Trash, Rescan This Folder, filling in locked folders) still
     overwrite it.
   - **Retention:** the 5 most recent, plus the first scan of each of the last 6 months. About
     11 files, about 350 MB for the startup disk at today's 31 MB per scan. A setting turns it
     off, deleting the ones kept.
   - `diskmap history PATH` lists them, with how the total changed.
   - The home page's saved scans list stays as it is: one per root, the newest.
10. **Search** (feature 7). **Built 2026-10-31.**
    - A search field at the right of the bar above the map (⌘F). Case-insensitive; matches part of
      a name, or a wildcard pattern (`*.dmg`, `IMG_*`).
    - **Highlighting:** blocks that match are outlined, and the rest are dimmed. A folder whose
      name matches counts as a match, and so does everything in it.
    - **Status bar:** "57 matches in 23 folders, 4.1 GB".
    - **Moving between matches:** ⌘G goes to the next match, zooming to its folder and selecting
      it. ⇧⌘G goes back. Esc clears the search. (Changed 2026-11-01: Return now lists the matches
      in the Search tab instead of zooming, and searches look in the folder shown by default.)
    - It runs in the background as you type, after a 250 ms pause, since a whole disk takes about
      0.4 s.
11. **The list panel, with the largest files** (feature 2). **Built 2026-10-31.**
    - A panel beside the map (View ▸ Show List, ⌘L), in a resizable split. Its tabs grow over the
      next milestones: **Largest**, **Kinds**, **Changes**, **Duplicates**.
    - **Largest:** the 500 largest files in the folder shown, so it follows zoom.
      - Columns: Name, Size, Modified, Folder.
      - Filters: at least a size (default 100 MB); not modified for 1, 2 or 5 years; a kind
        (after 12).
    - **With the map:** selecting a row selects its block, zooming to its folder if the block is
      too small to see. Space, the context menu and Move to Trash work in the list as on the map,
      and the list updates after a trash.
12. **Color by kind** (feature 3). **Built 2026-10-31.**
    - View ▸ Color By ▸ **Folder** (today's colors, the default) or **Kind of File**.
    - **Kinds,** from the extension, or from the package a file is in:
      - Video
      - Photos and Images
      - Music and Audio
      - Documents
      - Archives and Disk Images
      - Apps: `.app` bundles and installers
      - Developer: `.git`, `node_modules`, Xcode's DerivedData, build output
      - Caches: anything inside a `Caches` folder
      - Other
    - **Packages count as one kind:** everything in a package (`.app`, `.photoslibrary`,
      `.fcpbundle`) takes its kind, so a Photos library is all photos.
    - **What's colored:** folder title strips go neutral. Files are colored by kind, and a block
      of small items by the kind with the most bytes.
    - **Kinds tab:** the total of each kind in the folder shown. Clicking a kind highlights its
      files, using search's highlighting.
    - Totals per kind are worked out once per scan in the background, about 1 s.
    - The palette must stay distinct for color-blind viewers, and work in both light and dark.
13. **What changed since an earlier scan** (feature 1). **Built 2026-10-31.** Folders that grew
    or shrank are tinted too; "not comparable" folders are grey; every folder is compared (see
    the Developer Guide for why not to skip unchanged-looking ones).
    - File ▸ Compare With ▸ lists the earlier scans of this root with their dates. The earlier
      scan loads in the background, taking about 1 s and 530 MB more memory.
    - **Matching** is by path. Each folder gets its change in size. Files of 1 MB or more get one
      too; smaller changes count only in their folder's total.
    - **Changes view:** blocks keep their current sizes but are colored by change:
      - grown: red, darker for more
      - shrunk: blue
      - new: orange
      - unchanged: faded
    - **Hover card:** adds "Was 2.1 GB on 24 Oct (+3.2 GB)".
    - **Changes tab:**
      - A summary at the top: "Since 24 Oct 14:02: 12.4 GB more used".
      - The biggest changes, by amount, with Path, Change, Now and Then. Removed items appear only
        here, since they have no block.
    - **Access levels:** folders unreadable in either scan are marked "not comparable" rather than
      new or removed. Comparing an admin scan with a normal one would otherwise call every locked
      folder new.
14. **Duplicates** (feature 6). **Built 2026-10-31.** Move to Trash is off inside packages
    everywhere, not only for duplicates.
    - Item ▸ Find Duplicates in This Folder… (or the whole scan).
    - **Candidates:** files of at least 1 MB (a setting) that share their exact length with
      another. Files already sharing space don't count, since copying them again frees nothing:
      hard links to the same file, and copies in the same APFS clone group.
    - **Checking, cheapest first:** the first and last 64 KB of each candidate, then a full
      SHA-256 in 4 MB chunks, only where those match. Four threads read,
      with the progress page counting bytes checked and Stop available.
    - **Remembering hashes:** they're kept in Application Support by path, size and modified time,
      so checking again only reads files that changed.
    - **Duplicates tab:** groups sorted by the space their extra copies take (size × (copies − 1)).
      Each group opens to its copies, with Quick Look, Show in Finder and Move to Trash for each.
    - **Copies inside a package** (Photos library, app bundle) are marked "remove it in its app",
      and Move to Trash is off for them, since trashing a file inside a library can damage it.
    - **Turning copies into APFS clones** (same files, space shared): decided 2026-10-31 and
      built as Replace Copies with Clones, a third documented exception to "never modify files".
      Replaced copies are removed outright, after a byte-for-byte check, not moved to the Trash.

**Later**

- Animated zoom.
- A live map that fills in during the scan.
- Counting changed copies of clones by their private space (`ATTR_CMNEXT_PRIVATESIZE`), so a copy
  that's mostly shared isn't counted in full.
- Suggestions for known space hogs, and a low-space warning in the menu bar (ideas from
  2026-10-31, not chosen yet).
- ~~A collect-then-trash basket~~, ~~marking iCloud-only files~~ and ~~a summary of what grew~~:
  done in December 2026.
- ~~APFS clone awareness~~: done after v1 (see "Found by the acceptance test").

## Risks and things to check

- **Full Disk Access for the admin scan.** Running as root does not get past macOS privacy
  protection on its own. Whether a process started through `osascript … with administrator
  privileges` gets the app's Full Disk Access needs testing in milestone 3. If it doesn't, the
  options are:
  - give the bundled worker its own Full Disk Access entry
  - accept that an admin scan only adds the root-only folders
  - use a proper privileged helper (`SMAppService`), which needs a paid Developer ID and is outside
    v1
- **Memory with millions of files.** This is the main reason for the compact file arrays. Measure in
  milestone 2 before building the GUI on top.
- **Drawing speed in Python.** A map can have tens of thousands of visible blocks. The detail limit
  keeps this bounded. If painting is still slow, render into a `QImage` on a worker thread and then
  copy it to the screen.
- **Clones and snapshots make the numbers disagree.** APFS clones share disk blocks, so adding up the
  files can exceed what the volume reports as used. Not scanned is never shown below zero, and the
  panel explains why. Snapshots and purgeable space are the reverse case.
- **First-scan speed.** The measured times had directory data cached. A cold scan after a restart
  will be slower.
- **Unsigned app.** It runs on this Mac. Running it on other Macs without warnings needs a paid
  Developer ID and notarisation.

## Open questions

- **Name:** keep "DiskMap", or choose another?
- **Move to Trash in v1:** it's in the plan because cleaning up is usually the next step after
  finding what's big. It's easy to defer.
- **Default colors:** by top-level folder, or by file type? Planned: folder by default,
  with kind as a choice in the View menu (milestone 12).
- **Phase 2 choices to confirm:** how many earlier scans to keep (milestone 9), the default size
  limits for the list and duplicates, the kinds and their colors, and whether duplicates may ever
  be turned into clones.
