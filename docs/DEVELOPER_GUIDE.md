# DiskMap: developer guide

How DiskMap is built, for someone new to the code. `docs/PLAN.md` says what it's for and what's
still to come.

## Layout

```
src/diskmap/
  cli.py            Click: gui / scan / top / caches / volumes / access, and the hidden scan-worker
  finder.py         Show in Finder, Open, Move to Trash (one of the three changes ever made)
  clonify.py        Replace Copies with Clones: clonefile, copyfile, renamex_np (another of them)
  cleanup.py        cleaning caches: checks each on the disk (git for worktrees), then the Trash
  settings.py       Settings: the ignore list, as JSON in Application Support
  basket.py         the cleanup basket: what's in it, checking it on the disk, then the Trash
  growth.py         what changed since an earlier scan, in one line, for the home page
  updates.py        whether there's a newer release: what to ask GitHub, reading its answer
  units.py          size and count formatting
  layout/
    treemap.py      squarified layout with title strips, detail limit, hit testing (no Qt)
    ignore.py       the ignore list: name patterns and folder paths -> Ignore
    search.py       Search: names matching a query, done a slice at a time; Matches.lit() (no Qt)
    largest.py      largest_files(): the largest files under a folder, with filters (no Qt)
    kinds.py        kinds of file: rules, KindIndex (totals per folder), KindHighlight (no Qt)
    caches.py       find_caches(): the tables of known caches, and where each counts (no Qt)
    changes.py      Comparison: what changed since an earlier scan, a slice at a time (no Qt)
  gui/
    __init__.py     run_gui()
    signals.py      QuitSignals: Ctrl-C, `kill` and a closed terminal quit the app properly
    main_window.py  MainWindow: put together from window/; makes the pages, menus and status bar
    window/         the main window's parts, one class per job, each a WindowBase:
      base.py         WindowBase: the shared state and cross-part methods, for the type checker
      scanning.py     opening, scanning (as the user or root), loading, saving, the jobs' results
      navigation.py   moving around, small items, the bar above the map and its path
      item_actions.py the item menu, Quick Look, Copy Path, Move to Trash, ignoring
      space.py        the Not Scanned card and panel, Free Snapshot Space
      search.py       search, and stepping through matches
      kinds.py        coloring by kind, and lighting up a kind
      compare.py      comparing with an earlier scan
      duplicates.py   finding duplicates, Replace Copies with Clones
      caches.py       cleaning the caches ticked: check, ask, move
      baskets.py      the cleanup basket: adding, taking out, check, ask, move
      updates.py      Check for Updates, and the daily check if it's on
      listing.py      the list panel and what its rows do
    home.py         HomePage: location tiles, Recent Scans, the access banner
    progress.py     ProgressPage: a running scan's counts, folder and Stop button
    unseen_dialog.py  the Not Scanned panel
    preferences.py  the Settings window (ignore list)
    help_viewer.py  Help ▸ DiskMap Help: USER_GUIDE.md with working heading anchors
    map_view.py     MapView: lays out and paints the map; hover, selection, tooltips, clicks
    items.py        Item: what a block stands for; describe() gives its hover card, status text
    hover_card.py   HoverCard: the card beside the mouse, with folder and file icons
    find.py         SearchField and Finder: runs a search in slices on the GUI thread
    action_button.py  ActionButton: a native push button that stands for a QAction; short labels
    elided_label.py ElidedLabel: one line that ends in "…" instead of widening the window
    list_panel.py   ListPanel beside the map: This Folder, Largest, Kinds, Changes, …
    slices.py       Sliced: runs long work a slice at a time on the GUI thread
    quick_look.py   QuickLook: Finder's preview panel, loaded through PyObjC
    colours.py      one hue per top-level folder, shaded by depth; one color per kind of file
    jobs.py         JobRunner (single-slot)
  scan/             pure Python, no Qt
    bulk.py         getattrlistbulk() through ctypes: one call reads many entries
    fallback.py     os.scandir + lstat, for volumes without bulk attributes
    online.py       no_downloads(): reading never downloads what's only in iCloud
    cloud.py        iCloud Drive's folder, its apps' names, the space left in the plan
    listing.py      Listing: what reading one folder produces, from either reader
    walker.py       Scanner: thread pool, queue, hard links, progress, cancel; rescan()
    tree.py         Dir (one per folder, files in arrays) and Tree
    store.py        saved scans: zstd-compressed marshal chunks
    duplicates.py   DuplicateFinder: same length, then same 64 KB ends, then SHA-256 (reads only)
    volumes.py      mounted volumes, per-volume usage, the Data-volume mapping
    container.py    the other volumes in a volume's APFS container (diskutil), swap usage
    access.py       Full Disk Access check, admin scan through osascript
    unseen.py       free / not-scanned sizes, and what explains "not scanned"
packaging/
  app_entry.py      the .app's entry point: GUI, or scan-worker for admin scans
  diskmap.spec      PyInstaller spec
  make_icon.py      draws AppIcon.icns (committed; rerun only to change the design)
  make_cert.sh      the local code-signing identity (`make cert`)
bin/main            runs the app from the checkout, installing what it needs first
nix/                an optional dev shell, loaded by .envrc
spikes/             the benchmark scripts from planning
tests/              helpers.py builds trees and has a plain-lstat reference to compare with
```

## Optional: direnv and Nix

uv and `make` are all you need, and CI uses neither direnv nor Nix. If you use direnv, run
`direnv allow` once, and again whenever `.envrc` changes. From then on, entering the repo:

- **puts `bin/` on your PATH,** so `main` opens the app. `main scan ~/Library` and so on run any
  other `diskmap` command. Without direnv, run it as `bin/main`.
- **puts `.venv/bin` on your PATH,** so `diskmap`, `pytest` and `ruff` work by name.
- **loads the shell in `nix/flake.nix`,** if you have Nix: uv, make and git. It's for Apple chips
  only, since nixpkgs has dropped Intel Macs. `nix develop ./nix` loads it without direnv.

Python still comes from uv, not Nix, because `make app` bundles it into the app.

## How a scan works

```mermaid
flowchart LR
    A[scan_target: / becomes /System/Volumes/Data] --> B[Scanner.run]
    B --> C[read the top folder on this thread]
    C --> D[queue of subfolders]
    D --> E1[worker 1: list_dir]
    D --> E2[worker 2…8: list_dir]
    E1 --> D
    E2 --> D
    D -->|empty and no worker busy| F[Tree.add_totals]
    F --> G[store.save]
```

- **Reading the top folder first** means an unreadable root raises straight away. It also
  switches to the fallback reader before any threads start, on a volume that doesn't support
  `getattrlistbulk`.
- **Each worker** pops a folder, reads it in one go and records its files in the folder's arrays.
  It then creates child `Dir`s and pushes them onto the queue. The worker that reads a folder is
  the only one that writes to it, so the only shared state is the queue and the hard-link set.
- **Hard links:** every file with a link count above 1 has its file ID checked against a shared
  set. Later sightings keep their name but get size 0.
- **Clones** (`tree.Clones`): workers record each copy, with its clone ID and allocated size.
  After the threads finish, `rebalance` gives each group's size to the copy whose path sorts
  first and sets the others to 0. Then the totals are added up.
  - `Tree.remove_file`, `remove_dir` and `replace` drop or merge copies and rebalance the groups
    they touch, updating parents' totals. Trashing the copy that carries the size therefore
    hands it to the next copy.
  - `drop_file` shifts the indexes of later copies in the same folder, as the folder's arrays
    shift.
  - Saved scans (format 3) store the groups after the folders.
- **Unreadable folders** keep their errno in `Dir.error`. `EPERM` means macOS privacy protection
  (Full Disk Access helps), and `EACCES` means Unix permissions (an admin scan helps).
- **Mount points** are recognised from the folder's mount status and not entered. They're listed
  in `Tree.mounts`.

## Data model

A full scan of this Mac is 2.57M files in 340k folders.

- **Folders** are `Dir` objects with `__slots__`.
- **Files** are not objects. Each folder keeps its file names joined with NUL in one string, plus
  `array('q')` arrays of allocated sizes, logical sizes and modified times.
- **Folders without files** share one empty array, which is never mutated.
- **Memory:** about 400 MB at peak for the full scan.

## Saved scans

`store.write` streams a header and then chunks of 4,096 folders. Each chunk is
`marshal`-encoded, length-prefixed and zstd-compressed.

- **Size and speed** for the full scan: 24 MB on disk, 0.5 s to save, 0.7 s to load.
- **Why `marshal` and not `pickle`:** `marshal` never runs code while loading.
- **Why chunks:** encoding the whole tree at once doubled peak memory.
- **Earlier scans** (milestone 9): `store.save` moves the file it replaces to
  `scans/history/<root digest>/<YYYYmmdd-HHMMSS>.dmscan`, then `thin_history` keeps the
  `KEEP_RECENT` newest and the first of each of the last `KEEP_MONTHS` months.
  - **Only a newer scan is moved.** A save with the same `scanned_at` is the same scan changed
    (Move to Trash, Rescan This Folder, filling in locked folders), and just overwrites.
  - **Saving to an explicit path never touches history,** so the admin worker's results don't.
  - Files a newer version can't read are deleted when the history is thinned.

## The map

`layout/treemap.py` turns a folder into nested `Box`es. It's pure Python, so it's tested without
Qt.

- **Squarified layout:** a folder's items are sorted largest first and laid in rows along the
  shorter side. A row gets a new item only while that keeps its blocks closer to square.
- **Title strips:** every folder with room gets a 15 px title strip, and its contents go below it,
  inset 2 px.
- **Two limits keep the block count bounded:**
  - A folder narrower than 4 px either way isn't divided further.
  - Items that would come out under 4×4 px are merged into one hatched "small items" block.
  The whole disk at window size comes to about 4,300 blocks.
- **Colors:** each folder directly inside the one shown gets a hue, largest first: green, teal,
  blue, purple… Everything inside it shares that hue. `MapView._regroup` renumbers the groups
  whenever the shown folder changes, so a zoomed-in folder's subfolders are told apart.
- **Painting:** `MapView` lays out and paints into a pixmap at the screen's pixel ratio. The pixmap
  is redrawn only when the folder, the tree or the size changes. Resizes wait 60 ms for the size to
  settle, and the old drawing shows meanwhile.

**Extra blocks and ignored items.**
- `layout()` takes `extras`: blocks laid out beside the top folder's contents. The main window
  passes Free Space, Not Scanned and the other volumes in the scanned volume's APFS container,
  from `unseen.space()`, and the map only uses them while showing the tree's root.
- The other volumes come from `diskutil apfs list -plist` (`container.other_volumes`, 0.2 s,
  reused for 10 s), which needs no administrator rights and also lists volumes that aren't
  mounted, such as Recovery. On the startup disk they're the sealed system (`SYSTEM`), the VM
  volume with the swap files (`SWAP`), Preboot, Recovery and Update (`VOLUME`). Without them the
  map was about 23 GB short of the disk's size. If diskutil fails, only the system volume is
  shown, measured with `getattrlist` as before.
- `layout()` also takes an `Ignore`. In each folder, children it hides are summed into one
  `IGNORED` block, like the small-items block, so every folder still adds up to its real size.
- An `Ignore` holds the hidden folders by `id()`. It's rebuilt (`MainWindow._apply_view`) whenever
  the tree or its `Dir` objects change: a new scan, Rescan This Folder, or a trash.

**What Not Scanned is made of** (`unseen.explain`):
- the folders with an `error`, grouped by what they're for (`unseen.group_denied`, by path)
- the local snapshots and when they were taken, from `tmutil listlocalsnapshots`'s names
- purgeable space: `NSURLVolumeAvailableCapacityForImportantUsageKey` minus plain free space
- deleted files that apps still have open (`unseen.open_deleted`): `lsof +L1` (link count 0),
  keeping regular files on the volume's device, each inode once, totalled by app. Helpers count
  as their app ("Google Chrome Helper (GPU)" is Google Chrome). It sees only the user's own
  processes. `lsof +L1 MOUNT` doesn't work: with a path, `+L1` is ignored and every open file is
  listed.

Only the open deleted files are measured; the rest ("unmeasured") is in folders no app may read,
in snapshots (their sizes need root), and in APFS's own records. The panel says "can include" for
that reason.

`MainWindow.open_path` loads the saved scan on the `JobRunner` if there is one, and otherwise
scans. If the saved scan can't be read, it scans instead. A `QTimer` polls `Scanner.progress()`
during a scan. A stopped scan leaves the previous map in place and isn't saved.

## Pages

`MainWindow` holds a `QStackedWidget` with three pages:
- **`home`** is what the app opens to.
- **`progress`** shows while a scan or a load runs.
- **`map_page`** holds the breadcrumb bar and the map.

The status bar only shows with the map. The Go, Item and View actions only work there.

- **Starting a scan** remembers the page it started from (`_return_to`). Success shows the map. A
  stop or a failure goes back to that page: the map if there's a tree to show, otherwise home.
- **If a saved scan can't be read,** a fresh scan starts. The progress page stays up throughout
  (`_load_failed`).
- **iCloud Drive** is a scan of `~/Library/Mobile Documents` shown by file length
  (`Scanning._choose_sizes`), since what's only online has no blocks here. `Dir.online` holds the
  names of such files, from the `SF_DATALESS` flag. `Dir.label` holds the app's name for a folder
  like `com~apple~Pages`: show `shown_name`, but use `name` for paths and the ignore list. The
  space left in the plan comes from `brctl quota`; if that ever changes, the tile leaves it out.
- **Recent Scans reads only each file's header** (`store.list_saved`). The header carries the
  shown root and the totals. A location tile says when it was last scanned, by matching
  `scan_target(path)` against those headers.
- **Remove deletes DiskMap's saved scan file** and nothing else.
- **The basket** (`basket.Basket`) holds paths, not `Dir`s, so it survives a rescan;
  `Basket.held(tree)` finds them again and drops what's gone. Moving works like cleaning caches: a
  job checks (`basket.plan`), the window asks, another job moves. `Tree.frees` allows for clones of
  files that stay.
- **What Changed** is worked out by a separate process (`growth-worker`), started by `HomePage`:
  loading two scans of a whole disk would hold the `JobRunner` for seconds, and Python's garbage
  collector mustn't run on a second thread beside Qt (see `jobs.py`). The answer is kept beside the
  saved scan as `.growth.json`, and is ignored once the scan or the earlier one changes. Folders
  unreadable in either scan are left out, or a first scan as administrator would look like growth.
- **Checking for updates** runs `curl`, since the packaged Python has no certificates of its own.
  Only `tag_name` is read from the answer, and the download page's address is fixed in `updates.py`.
  The daily check runs only if `Settings.update_checks` is "on". `run_gui` starts it, not
  `MainWindow`, and `conftest.py` replaces the command, so tests never go online.

## Interaction

- **`MapView` reports, and `MainWindow` decides.** The view emits `hoverChanged`,
  `selectionChanged`, `activated` (double-click) and `contextRequested`, each with an `Item`. The
  window owns navigation, menus and every change to the tree.
- **The hover card replaces Qt's tooltip,** which waits 700 ms after the mouse stops
  (`SH_ToolTip_WakeUpDelay`) and wraps long lines.
  - The first card appears 120 ms after the mouse reaches a block. While it's showing, it updates
    and follows the mouse with no delay.
  - Clicking, a key, leaving the map, a relayout, or the app going to the background hides it.
  - Values never wrap. A path wider than the screen is shortened in the middle.
  - Folder icons are drawn in the folder's map color. File icons come from macOS
    (`QFileIconProvider`), looked up once per extension.
- **Outlines don't redraw the map.** Hover and selection outlines are painted over the cached
  pixmap. Only the old and new outline areas are updated.
- **Selection survives a relayout.** It's remembered by `Item.key()` (kind, folder, index), and
  looked up again in the new layout. If the item is no longer on the map, the selection clears.
- **History** is a list of `Dir`s. Trashing a folder drops it, and anything inside it, from the
  history. Rescan This Folder replaces `Dir` objects, so the window looks the shown folder and the
  history up again by path.
- **Changing the tree only happens on the GUI thread,** because that's the thread drawing it.
  Rescan This Folder reads the folder on the `JobRunner`. Its result is put into the tree in
  `_replace_folder`. Saving then runs as a separate job, and trashing is disabled while any job
  runs.
- **Move to Trash** first asks with the item's name, size and path. It then calls
  `finder.trash()` (`NSFileManager.trashItemAtURL`, so Put Back works) and removes the item with
  `Tree.remove_file` or `Tree.remove_dir`, which update every parent's totals. Finally it saves.
  The scan's own top folder can't be trashed.

## Packaging

- **`make app`** runs PyInstaller, then re-signs the bundle with "DiskMap Local Signing" if
  `make cert` has created it. It unlocks the signing keychain with its saved password first, so
  nothing asks. Otherwise the bundle stays signed ad hoc.
- **The spec bundles `docs/USER_GUIDE.md`.** In the app it's found at `sys._MEIPASS/docs`, a link
  to `Contents/Resources/docs`.
- **`make app ARCH=x86_64`** and **`make dmg ARCH=x86_64`** build for Intel Macs, on an Apple chip
  too, using an Intel Python under Rosetta in `.venv-x86_64`. CI runs the tests on both kinds.
- **Intel needs `statfs$INODE64`.** The plain `statfs` and `getfsstat` fill in an older structure
  there, so every volume came back with no name and no size.
- **Licenses:** `packaging/licenses` goes into the app. The spec leaves out Qt's virtual keyboard,
  which PyInstaller adds by itself, because it's under the GPL rather than the LGPL.
- **`make dmg`** stages the app with an `/Applications` link and runs `diskutil image create from`
  (ULFO). macOS 27 calls `hdiutil create -srcfolder` deprecated; the replacement makes an APFS
  image, 39 MB rather than UDZO's 46 MB.
- **`app_entry.py`** sends `scan-worker` to the CLI. An admin scan in the packaged app runs the
  app's own executable as root with that argument.
- **Check a build** by running `dist/DiskMap.app/Contents/MacOS/DiskMap` directly, so its output
  is visible.

## Things learned the hard way

- **`getattrlistbulk` packs folder attributes only for folders and file attributes only for
  files,** even with `FSOPT_PACK_INVAL_ATTRS`. The layout after the common attributes depends on
  the entry, so `bulk.py` reads the returned-attribute set to choose. Reading it as one fixed
  layout put every file size 4 bytes off.
- **`ATTR_CMN_ERROR` comes straight after the returned-attribute set,** not in bit order.
- **`ATTR_VOL_SPACEUSED` is packed with the other sizes, before `ATTR_VOL_NAME`,** not in bit order.
  Both layouts were worked out from raw buffer dumps.
- **Opening a folder that's only in iCloud downloads it,** and waits. Books are folders, so a scan
  after macOS had moved them to iCloud downloaded 1.3 GB and took 174 s instead of 15 s. Threads
  that read call `online.turn_off_downloads()`, and such a folder then fails with `EDEADLK`
  (`online.ONLINE_ONLY`). The setting is per thread: a new thread that reads needs it too. It's
  not for the whole process, since Quick Look should still download what it shows.
- **On APFS, `statfs` reports the whole container's used space,** shared by every volume (883 GB
  here, against the Data volume's own 858 GB). A scan's total is compared with
  `ATTR_VOL_SPACEUSED` instead.
- **Never scan `/` itself.** Two things go wrong:
  - `/Users`, `/Applications` and the other firmlinks into the Data volume look like ordinary
    folders to both readers, so the scan mixes the sealed system volume with the Data volume.
  - `/.nofollow` and `/.resolve` are special folders that lead back to `/`, so the scan would
    never end.

  `volumes.scan_target` reads `/System/Volumes/Data` instead and shows it as `/`. The walker also
  skips those special folders, in case `/` is ever scanned directly.
- **`marshal.load` on a `ZstdFile` makes many small reads,** which made loading 3× slower than
  `marshal.loads` on a block. Chunks are therefore length-prefixed and read whole.
- **APFS clones share blocks, but every copy reports its full allocated size,** so totals ran
  133 GB over on one external drive, as `du` does.
  - **Asking for clone IDs:** `bulk.py` requests `ATTR_CMNEXT_CLONEID` and
    `ATTR_CMNEXT_CLONE_REFCNT` in the fork-attribute slot, with `FSOPT_ATTR_CMN_EXTENDED`. They're
    packed after the file attributes. A share count above 1 marks a clone.
  - **A clone that's changed gets a new clone ID,** and leaves its group. Grouping by clone ID
    therefore never undercounts.
  - **Cost:** none measurable.
- **`os.scandir` stops scaling at about 4 threads** because of the GIL. The bulk reader does more
  per system call, with less Python work per entry, and keeps scaling to 8.
- **On macOS a `QToolButton` is a plain rectangle,** while a `QPushButton` is the native rounded
  button. Only tool buttons have `setDefaultAction`, so `ActionButton` gives push buttons the same
  tie to an action: its `iconText` (the text without "…", or a short label such as "List"),
  tooltip, enabled and checked state. A button retakes its action's tooltip whenever the action
  changes, so tooltips are set on the actions.
- **`JobRunner` must stay busy until `finished` reaches the GUI thread.** It used to clear the
  flag on the worker thread, just before emitting `finished`, so for a moment it looked idle while
  the job's result was still queued. Anything waiting for idle (tests, and a second job started
  in that gap) saw the old state.
- **An idle Qt event loop never runs Python's signal handlers,** so Ctrl-C did nothing, then raised
  `KeyboardInterrupt` in whichever slot ran next. `QuitSignals` has Python write signals to a
  socket that Qt watches (`signal.set_wakeup_fd`), which needs no timer.
- **Qt's thread pool waits for its job when it's destroyed,** so closing the window during a scan
  left the app running, unseen, until the scan ended. `run_gui()` calls `stop_work()` after the
  event loop: it cancels the job, waits up to 10 seconds, then exits regardless. A job that starts
  something with a `cancel()` of its own must pass it to `ctx.on_cancel()`, or quitting is slow.
- **Python's garbage collector is paused while a job runs.** It runs on whichever thread
  allocates; on the worker thread it could traverse a Qt object the GUI thread was deleting, and
  crash in `SbkObject_tp_traverse`. `JobRunner` turns it back on in `_job_finished`.
- **Keeping the window narrow:** a widget's minimum width becomes the window's, so one long label
  can stop the window shrinking (it was 1,172 points, and grew with deep paths).
  - **The bar** (`_fit_bar`) has an `Ignored` size policy and an explicit minimum: its layout's
    minimum with every button's short label (the action's `shortText` property). It asks the
    layout rather than adding widths up, because macOS's spacing and button padding are larger
    than they look. Short labels are used when the full ones would leave the path less than
    `CRUMB_ROOM`.
  - **The path** (`_render_crumb`) leaves out folders below the top until it fits, keeping the
    top, the parent and the folder; its links keep their indexes into `ancestors()`.
  - **The status line** is an `ElidedLabel`; **the home page** puts its tiles in one column
    below `TWO_COLUMNS`, and its banner text wraps from 200 points.
  - **A `QStackedWidget` is as wide as its widest page,** shown or not: the home page alone kept
    the map's window over 1,000 points.
- **The menu bar's name comes from the bundle, not from Qt.** Run from a checkout, the program is
  Python, so the menu bar said "python" whatever `setApplicationName` was given. `_name_menu_bar`
  sets `CFBundleName` in the running bundle's info, before the `QApplication` is made. The
  process itself is still called "python" outside the packaged app.
- **`QAction.triggered` passes `checked`** (False) to its slot. A slot with a default argument,
  such as `find_next(step=1)`, gets `step=False` and does nothing. Connect through a `lambda`.
- **Searching names:** each folder's file names are one NUL-joined string, so one regular
  expression per folder finds whole names between NULs (`(?:(?<=\0)|^)…(?=\0|$)`), and the file's
  index is the count of NULs before the match. A whole disk takes about 1 s. `Finder` runs it in
  12 ms slices on the GUI thread, so the tree is never read from two threads.
- **Selecting something with no block of its own:** a file merged into a block of small items
  (or a hard link counted as 0 bytes) can still be chosen in the list or by a search.
  `MapView.select_item()` keeps it as the selection without an outline. `selected` returns it,
  so every item action works on it unchanged.
- **The list's folder** is always the map's (`topChanged`), so every row is somewhere on the map
  and pointing at one can light it up. `ListPanel` keeps it as a path, so it finds the folder again
  after the tree is changed or replaced. Choosing a row never zooms; double-clicking does.
- **The spotlight** (`MapView.set_spotlight`) is drawn straight onto the widget each paint, not
  cached: a dimmed rectangle with a hole, and an outline grown to at least 12 points.
  `box_holding()` finds the block that shows a file: its own, or the small-items block or the
  too-small folder it's merged into.
- **Kinds of file** (`layout/kinds.py`): a package or special folder (`.app`, `.photoslibrary`,
  `Caches`, `node_modules`) gives everything in it one kind, the outermost deciding; otherwise
  the extension does. `KindIndex` totals each folder by kind, children first, in one flat
  `array('q')` of 9 numbers per folder: 0.6 s and about 66 MB for the whole disk. It's built only
  when the colors or the Kinds tab need it, in `Sliced` slices, and rebuilt when the tree's size
  or count changes. The old index stays in use meanwhile, so the colors don't flicker.
  - **Keying rows by `Dir`, not `id(d)`,** saved 14 MB: `Dir` hashes by identity, and `id()`
    makes a new int object for every folder.
  - **Lighting up a kind** reuses search's overlay through the `Highlight` protocol
    (`holds`, `lit`, `outlined`). Kinds aren't outlined: thousands of outlines are noise.
- **Comparing scans** (`layout/changes.py`): folders and files are matched by name through the
  whole tree, 0.9 s for the whole disk. Skipping folders whose size, count and modified time were
  unchanged looked tempting, but missed a file moved between two subfolders: the folder holding
  both changes in none of those. Only files that changed by `FILE_MIN` (1 MB) or more are kept one
  by one; smaller changes add up in `small`, per folder. The earlier tree stays loaded while
  comparing (about 530 MB for the whole disk), so the comparison can be redone after Move to
  Trash or a rescan.
- **Duplicates** (`scan/duplicates.py`) run on the job runner, reading with 4 threads. Hard links
  (counted as 0 bytes after the first) and APFS clones of each other share their space, so only
  one of each counts. Full hashes are kept in `hashes.sqlite3` by real path, length and modified
  time. Results are kept by path, so the Duplicates tab finds each copy again in the tree as it is
  now and drops trashed ones. `/bin/cp -c` makes a clone in tests: the GNU `cp` some shells find
  first can't.
- **Replacing copies with clones** (`clonify.py`): for each copy, `why_not` (same volume, plain
  file, one link, the user's, not synced, same length), `same_bytes` right then, `clonefile` of
  the copy kept to a hidden temporary name beside it, `copyfile(COPYFILE_METADATA)` from the copy
  plus its creation date with `setattrlist`, then `renamex_np(RENAME_SWAP)` and removing the
  temporary name, which by then holds the old copy. A failure before the swap removes the clone
  and leaves the copy. The job then rescans the folders involved, so the tree has the clone ids.
- **Move to Trash is off inside packages** (`kinds.package_of`, `PROTECTED_SUFFIXES`): apps,
  frameworks and libraries such as Photos'. The package itself can still be trashed.
- **Caches** (`layout/caches.py`, `cleanup.py`): to add a tool, add a `Rule` to `RULES` (a folder
  in a project) or `HOME` (one at a fixed place), and leave out anything that holds more than a
  cache.
  - **A name isn't enough:** a rule names a file inside or beside the folder too. Cargo's builds
    are known by `.rustc_info.json` with `debug` or `release`, under any name and anywhere. The
    marker alone matched the published docs of a crate.
  - **Installed software is skipped** (`_step`): project rules don't apply below dot folders,
    `Library`, `Applications` or conda environments. An editor extension's `node_modules` looks
    just like a project's, and nothing would bring it back.
  - **Worktrees hold work.** `cleanup.why_not` leaves one alone if it's locked, has uncommitted
    changes, is on a detached commit no branch has, or git can't read it. Git runs with
    `--no-optional-locks` and without `core.fsmonitor`, so checking writes nothing and runs no
    program the repository names. DiskMap never runs `git worktree prune`, which would write to
    the repository and stop Put Back from working.
  - **Three steps:** the `clean-check` job plans, `_on_finished` asks (the runner must be free to
    start the next job), and the `clean` job checks each again and moves it. The tree is changed
    on the GUI thread afterwards.
- **Opening a block of small items** (`MapView.small_only`, `tm.layout(small_only=n)`): the map
  lays out only the top folder's `n` smallest items, which are exactly the ones merged into its
  small-items block, since the merge takes the smallest after sorting. It's a view of the
  folder, not a place: it isn't in the Back history, Back and `zoom_to` the same folder close it,
  and `set_top` resets it.
- **The main window is put together from parts** (`gui/window/`), each a subclass of
  `WindowBase`, so each job's code is in one place. They're still one object: every method is
  `window.something`, as before. `WindowBase` declares, under `TYPE_CHECKING` only, the state
  `MainWindow.__init__` makes and the methods one part calls on another, so mypy checks each part
  on its own. A part's method that calls a method of another part needs that method declared
  there.
- **Search highlighting is its own pixmap** over the map: dim everywhere, then cleared over each
  match and over the title strips of folders holding matches. Searching never redraws the map.
- **`qlmanage -p` crashes on every movie on macOS 27,** with an exception in AVKit
  (`setHighlightedTimeRanges:`). It's a debugging tool, not what Finder uses. DiskMap instead
  loads `QLPreviewPanel` from QuickLookUI with `NSBundle` (no extra PyObjC package) and gives it a
  small data source. It previews the same movies without trouble.
  - **Keeping the keyboard:** the panel is ordered front without becoming key, so Space still
    reaches DiskMap.
  - **It updates a moment later:** after `reloadData` or `orderOut:` it reports the old item and
    `isVisible` for a short while. `QuickLook` therefore records whether it's open itself.
- **A style sheet's `palette(...)` colors are read once, when it's set.** After the Mac switched
  to dark mode, the hover card kept its light background while its text turned white. Use
  `themed.set_sheet()` for a style sheet that names palette colors: it sets the sheet again when
  the palette changes. `tests/test_dark_mode.py` switches the palette to check.
- **After a resize, `MapView.ensure_layout()` returns the old layout for 60 ms.** A test that reads
  the layout straight after showing the window can get one made at an earlier width. Wait until
  `round(map.ensure_layout().w) == map.width()`. Tests that need a block of small items also need
  the small files well under 16 px² each (`Style.min_side` squared), not just under.
- **The Mac style's busy progress bar never stops.** Once a `QProgressBar` with range 0–0 has
  been drawn in the macOS style (Qt 6.12), its animation keeps redrawing at the screen's refresh
  rate, after the bar is hidden, given a range, or deleted. Opening one saved scan left DiskMap
  using 7% of the CPU while idle until it quit. The progress page's bar uses the Fusion style,
  whose animation stops when the bar is hidden; the home page's bars are never busy. A sampled
  stack (`sample <pid> 5`) full of `NSProgressIndicator drawRect` is the sign.

## Testing

- GUI tests run offscreen: `QT_QPA_PLATFORM` is set at the top of `tests/conftest.py`, with a
  1600 x 1000 screen from `tests/offscreen.json` (the default 800 x 800 is narrower than the
  window can be). Until 2026-10-31 that line was missing, though this guide said otherwise: every
  test run opened real windows on the screen, and tests that need focus failed now and then.
  Modal dialogs are patched out, because one would hang the offscreen event loop.
- Tests that look at the progress page patch `Scanner.run` to wait until it's stopped.
- `QMouseEvent.pos()` is deprecated in PySide6; use `event.position()`. The suite passes with
  `-W error::DeprecationWarning`.
- Hover tests wait for the map's first relayout (`_relayout`) to pass. Otherwise it fires
  mid-test, clears the hover and cancels the card.
- `QTest.mouseMove` doesn't reach widgets on the offscreen platform, so hover tests send a real
  `QMouseEvent` with `QApplication.sendEvent`. Clicks and double-clicks work through `QTest`.
- Tests never use the real Trash: `finder.trash` is replaced by a function that deletes the test
  file.
- Pixel checks multiply by the image's device pixel ratio and compare `rgb()` values: a `QColor`
  made with `fromHslF` doesn't compare equal to the same color read back from an image.
- `tests/helpers.oracle()` totals a tree with plain `lstat`, counting the way `du` does. Most
  scanner tests compare against it, for both readers and several thread counts.
- `test_mount_points_are_not_entered` attaches an 8 MB APFS disk image with `hdiutil`.
- The admin scan's AppleScript quoting is tested by undoing both levels of escaping. Tests replace
  `access.run_as_admin` with a plain `subprocess.run`, so the worker, its progress file and Stop
  are all tested. Only the password prompt and root itself aren't.

## Access

See "Seeing everything" in `docs/PLAN.md`.

- **Free Snapshot Space** (`unseen.thin_snapshots`) runs `tmutil thinlocalsnapshots MOUNT
  CAPACITY 4`: urgency 4, asking for as much as the volume holds, so macOS removes snapshots
  oldest first, as when space runs low.
  - **As root if needed:** if tmutil refuses as the user, it runs again through
    `access.run_as_admin` with its own password prompt text.
  - **Measuring what it freed:** APFS frees the space over a few seconds, so free space is polled
    until it has held steady for 2 s, up to 15 s.
  - **Not yet run on a real Mac.** Whether it needs root, and how long the space takes to come
    back, are still to be seen.
  - **Tests:** a guard in `conftest.py` fails any test whose `subprocess.run` would remove
    snapshots, even inside an osascript command.

- **The admin scan** (`access.AdminScan`) runs `python -B -m diskmap scan-worker` as root through
  `osascript … with administrator privileges`. `-B` stops root writing `.pyc` files into the
  checkout.
- **Scan Locked Folders** (`access.AdminFolderScan`) runs the same worker with `--folders
  LIST.json`, which lists `[path on disk, path shown]` for each folder `access.locked()` picks:
  those refused with `EACCES`. `EPERM` folders are left out, since root can't read them either.
  - **One result per folder:** the worker scans them one after another and writes `0.dmscan`,
    `1.dmscan` and so on. Its progress adds up across folders.
  - **Merging:** `Tree.fill_in()` replaces each folder as Rescan Folder does, then merges the
    clone groups once, so a group spread over several folders still has one owner.
  - **Nesting can't happen:** a locked folder is always a leaf, since nothing in it was read.
  - **Hard links can count twice** if they're shared between a locked folder and the rest of the
    scan, as with Rescan Folder.
- **The worker and the app share a private temporary folder,** removed when the scan ends:
  - the result, which the app loads
  - `progress.json`, which the worker rewrites every quarter second and the app reads for the
    progress page
  - `stop`: the app can't stop a root process itself, so Stop creates this file. The worker
    checks for it before it starts (Stop pressed during the password prompt) and every quarter
    second after.
  Root mustn't write by name in that folder: the user's other programs could put a link there, and
  root would follow it. So the worker takes on the user's rights (`access.acting_as`, from
  `--owner`) to create each file, refuses one that exists, then writes to the open file.
- **`make cert`** creates the "DiskMap Local Signing" identity. It uses `/usr/bin/openssl`
  (LibreSSL), because `security import` rejects PKCS#12 files from OpenSSL 3.
- **Signing from the login keychain asks for its password once per library,** about 100 times
  for `--deep` on this app, and that password isn't always the Mac's login password. Pressing Deny
  only brings up the next prompt. So `make cert` puts the key in a keychain of its own,
  `~/Library/Application Support/DiskMap/Signing/signing.keychain-db`, with a generated password
  saved beside it. Two details matter:
  - **The key's partition list must name Apple's tools** (`set-key-partition-list -S
    apple-tool:,apple:,codesign:`). `-T /usr/bin/codesign` alone still prompts.
  - **The keychain needn't be in the search list, and the certificate needn't be trusted.**
    `codesign --keychain` finds it, and the signature's requirement is `certificate leaf =
    H"…"`, which stays the same across rebuilds. So `make cert` asks for no password at all.
