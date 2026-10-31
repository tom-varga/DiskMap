# DiskMap

See where disk space goes, as a zoomable map of nested blocks sized by how much space each folder
and file uses.

**Status:** the app works end to end: a home page with your disks and recent scans, fast scans
with progress, and a map you can hover, zoom and act on (Quick Look, Show in Finder, Move to
Trash), Free Space and Not Scanned blocks that explain what couldn't be seen, and an ignore
list. Still to do: packaging polish and the docs; see [the plan](docs/PLAN.md).

- **Fast:** a whole Macintosh HD (2.9 million entries) scans in about 12 seconds, reading folders
  with macOS's bulk directory call from 8 threads.
- **Honest totals:** space actually used on disk, hard links counted once, other volumes never
  entered. It says how much it couldn't see and why.
- **Can see more:** with Full Disk Access, or with an admin scan as root.
- **Never changes your files.**

📖 [Plan](docs/PLAN.md) · 🛠 [Developer Guide](docs/DEVELOPER_GUIDE.md)

## Requirements

- macOS on Apple Silicon
- Python 3.14 and [uv](https://docs.astral.sh/uv/)

## Setup and use

```bash
uv sync
diskmap gui                       # the app, on its home page (or: diskmap gui ~/Library)
diskmap scan                      # the startup disk, largest items first
diskmap scan ~/Library --depth 2  # any folder, two levels deep
diskmap scan / --denied           # also list the folders that couldn't be read
diskmap scan / --admin            # scan as root (asks for your password)
diskmap top -n 30                 # largest files, from the saved scan
diskmap top --folders             # folders holding the most in their own files
diskmap volumes                   # mounted volumes, used and free
diskmap access                    # does this process have Full Disk Access?
```

`dmap` is a short alias for `diskmap`.

## Development

```bash
make help    # all targets
make ci      # lint + format check + mypy + tests
make app     # build dist/DiskMap.app
make cert    # once per Mac: the signing identity that keeps Full Disk Access across rebuilds
```
