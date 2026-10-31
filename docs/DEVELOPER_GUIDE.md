# DiskMap: developer guide

How DiskMap is built, for someone new to the code. `docs/PLAN.md` says what it's for and what's
still to come.

## Layout

```
src/diskmap/
  cli.py            Click: scan / top / volumes / access, and the hidden scan-worker
  units.py          size and count formatting
  scan/             pure Python, no Qt
    bulk.py         getattrlistbulk() through ctypes: one call reads many entries
    fallback.py     os.scandir + lstat, for volumes without bulk attributes
    listing.py      Listing: what reading one folder produces, from either reader
    walker.py       Scanner: thread pool, queue, hard links, progress, cancel; rescan()
    tree.py         Dir (one per folder, files in arrays) and Tree
    store.py        saved scans: zstd-compressed marshal chunks
    volumes.py      mounted volumes, per-volume usage, the Data-volume mapping
    access.py       Full Disk Access check, admin scan through osascript
packaging/
  make_cert.sh      the local code-signing identity (`make cert`)
spikes/             the benchmark scripts from planning
tests/              helpers.py builds trees and has a plain-lstat reference to compare with
```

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

## Things learned the hard way

- **`getattrlistbulk` packs folder attributes only for folders and file attributes only for
  files,** even with `FSOPT_PACK_INVAL_ATTRS`. The layout after the common attributes depends on
  the entry, so `bulk.py` reads the returned-attribute set to choose. Reading it as one fixed
  layout put every file size 4 bytes off.
- **`ATTR_CMN_ERROR` comes straight after the returned-attribute set,** not in bit order.
- **`ATTR_VOL_SPACEUSED` is packed with the other sizes, before `ATTR_VOL_NAME`,** not in bit order.
  Both layouts were worked out from raw buffer dumps.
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
- **`os.scandir` stops scaling at about 4 threads** because of the GIL. The bulk reader does more
  per system call, with less Python work per entry, and keeps scaling to 8.

## Testing

- `tests/helpers.oracle()` totals a tree with plain `lstat`, counting the way `du` does. Most
  scanner tests compare against it, for both readers and several thread counts.
- `test_mount_points_are_not_entered` attaches an 8 MB APFS disk image with `hdiutil`.
- The admin scan's AppleScript quoting is tested by undoing both levels of escaping. The root step
  itself can't run in tests.

## Access

See "Seeing everything" in `docs/PLAN.md`.

- **The admin scan** runs `python -B -m diskmap scan-worker` as root through
  `osascript … with administrator privileges`. `-B` stops root writing `.pyc` files into the
  checkout. The worker saves to a private temporary folder and makes the file readable. The caller
  loads it.
- **`make cert`** creates the "DiskMap Local Signing" identity. It uses `/usr/bin/openssl`
  (LibreSSL), because `security import` rejects PKCS#12 files from OpenSSL 3.
