# DiskMap

**DiskMap** shows where the space on your Mac's disks goes, as a map of nested blocks: each folder
and file is a block sized by how much space it takes. Big things stand out at once, so you can
see what to clean up when a disk is filling up.

## What it does

- Scans a whole disk, or any folder, in seconds. A full Mac disk of nearly three million files
  takes about 12 seconds. Scans are saved, so they reopen straight away.
- Draws the map. Point at a block to see its name, size and full path; double-click to zoom into
  a folder; the path above the map takes you back out. Color the blocks by folder, or by kind of
  file (video, photos, music, apps, caches and so on).
- Lists what you need beside the map: everything in a folder, however small; the largest files,
  filtered by size and age; how much of each kind of file there is; and search results.
- Shows what changed since an earlier scan: what grew, what shrank, what's new and what's gone.
- Finds duplicate files, and can replace extra copies with clones that share their space, so they
  stop taking room while every file stays where it was.
- Finds caches and build folders that developer tools leave behind, and can move the ones you
  choose to the Trash.
- Shows what's in iCloud Drive on a map of its own, including files that aren't downloaded to this
  Mac. Scans never download them.
- Collects what you want gone in a basket, to move to the Trash together, and says what grew since
  an earlier scan.
- Says how much of a disk it couldn't see, and why: folders macOS keeps private, Time Machine's
  local snapshots, and space macOS can free by itself.

## How it helps when a disk is filling up

1. Open DiskMap and click the disk. The largest blocks are where the space is.
2. Open the list beside the map (⌘L) to see the largest files, even ones scattered over many
   folders, or search for names like `*.dmg`.
3. If a lot of space is "Not Scanned", point at that block to see why. Often it's Time Machine's
   local snapshots, which DiskMap can free.
4. Rescan from time to time, and compare with the earlier scan to see what's been growing.
5. Find duplicates, and move what you don't need to the Trash.

## What it changes

DiskMap never changes your files on its own. It does only three things, each when you ask and
after it asks you: Move to Trash (you can put things back from the Trash in Finder), removing
Time Machine's local snapshots, and replacing duplicate copies with clones. Nothing inside an app
or a library such as Photos can be moved to the Trash from DiskMap.

## Installing

DiskMap is a Mac app. It needs **macOS 14.4 (Sonoma) or later**. Download it from the
[Releases page](https://github.com/tom-varga/DiskMap/releases). There's a version for each kind of
Mac, and Apple menu → About This Mac shows which you have:

- **Chip: Apple M1** or later: `DiskMap-Apple-Silicon.dmg`
- **Processor: Intel**: `DiskMap-Intel.dmg`

1. Open the `.dmg` and drag **DiskMap** onto the **Applications** folder.
2. Open DiskMap from Applications. macOS will say it was not opened, because Apple hasn't checked
   it: that needs a paid Apple developer account. Click **Done**, not **Move to Trash**.

   <img src="images/not-opened.png" width="268" alt="The message from macOS: “DiskMap.app” Not Opened, with the buttons Move to Trash and Done">

3. Open **System Settings → Privacy & Security**, scroll down to the message about DiskMap and
   click **Open Anyway**, then confirm. The button is only there for about an hour after step 2, so
   if you don't see it, do step 2 again. After this, DiskMap opens like any other app, until you
   download a new version.
4. To let DiskMap see everything, such as Mail, Messages and other apps' data, turn it on in
   **System Settings → Privacy & Security → Full Disk Access** (click **+** and choose DiskMap if
   it isn't listed). Then quit DiskMap and open it again. Without this it still works, but more of
   each disk shows as Not Scanned.

If step 3 doesn't work, drag the app to Applications and run this once in Terminal:

```bash
xattr -dr com.apple.quarantine /Applications/DiskMap.app
```

The [User Guide](USER_GUIDE.md) explains the map, the list beside it and every command.
