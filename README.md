# DiskMap

See where disk space goes, as a zoomable map of nested blocks sized by how much space each folder
and file uses.

![A map of a disk: nested blocks sized by the space they use, colored by kind of file](docs/images/map.png)

**Status:** complete: v1 and Phase 2 are built (see [the plan](docs/PLAN.md)). Besides the map
and fast scans, it lists a folder's contents, the largest files and search results beside the
map, colors by kind of file, compares with earlier scans, finds duplicates, cleans up
caches (`target`, `node_modules`, coding agents' worktrees), and explains the space it couldn't see.

- **Fast:** a whole Macintosh HD (2.9 million entries) scans in about 12 seconds, reading folders
  with macOS's bulk directory call from 8 threads.
- **Honest totals:** space actually used on disk, hard links and APFS clones counted once, other
  volumes never entered. It says how much it couldn't see and why.
- **Can see more:** with Full Disk Access, or with an admin scan as root.
- **Never changes your files on its own:** only Move to Trash, removing local Time Machine
  snapshots, and replacing duplicate copies with clones, each when you ask and after it asks.

![The same map with the list of the largest files beside it](docs/images/largest.png)

*A made-up disk: `make demo` opens it.*

👋 **[About and installing](docs/ABOUT.md)** · 📖 **[User Guide](docs/USER_GUIDE.md)** ·
🛠 [Developer Guide](docs/DEVELOPER_GUIDE.md) · 📐 [Plan](docs/PLAN.md)

## Install

Download the `.dmg` for your Mac from the
[Releases page](https://github.com/tom-varga/DiskMap/releases): **Apple-Silicon** for an Apple chip
(M1 or later), **Intel** for an Intel Mac. Both need macOS 14.4 or later. The app isn't notarized by
Apple, so the first launch takes one extra step: see
[About and installing](docs/ABOUT.md#installing).

## Run from source

- macOS 14.4 or later, on an Apple chip or Intel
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
diskmap caches ~                  # build folders and caches to clean (--trash asks, then cleans)
diskmap volumes                   # mounted volumes, used and free
diskmap history ~/Library         # earlier scans kept of a folder, with how it changed
diskmap access                    # does this process have Full Disk Access?
```

`dmap` is a short alias for `diskmap`.

## Development

```bash
make help    # all targets
make ci      # lint + format check + mypy + tests
make app     # build dist/DiskMap.app
make dmg     # package it as a .dmg in dist/ (ARCH=x86_64 for Intel Macs)
make cert    # once per Mac: the signing identity that keeps Full Disk Access across rebuilds
```

`bin/main` installs what's needed and opens the app. There's also an
[optional direnv and Nix setup](docs/DEVELOPER_GUIDE.md#optional-direnv-and-nix).

## License

[MIT](LICENSE). The app includes Qt and PySide6, under the LGPL, and other open-source software:
see [the licenses](packaging/licenses/README.md).
