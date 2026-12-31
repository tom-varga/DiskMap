# DiskMap User Guide

DiskMap shows where your disk space goes. It draws a disk or folder as a map of nested blocks. The
bigger a block, the more space it uses. You can zoom into any folder, see what everything is, and
move what you don't need to the Trash.

**DiskMap never changes your files on its own.** It can do three things, each only when you ask
and after it asks you:
- **Move to Trash.** You can put anything back from the Trash in Finder.
- **Remove Time Machine's local snapshots** to free space (see
  [Freeing space macOS holds](#freeing-space-macos-holds)).
- **Replace duplicate copies with clones,** which frees their space while every file stays where
  it is, with the same contents (see [Finding duplicates](#finding-duplicates)).

## Contents

- [The home page](#the-home-page)
- [Reading the map](#reading-the-map)
- [Moving around](#moving-around)
- [Searching](#searching)
- [The list beside the map](#the-list-beside-the-map)
- [What changed since an earlier scan](#what-changed-since-an-earlier-scan)
- [Finding duplicates](#finding-duplicates)
- [Doing something with an item](#doing-something-with-an-item)
- [The cleanup basket](#the-cleanup-basket)
- [iCloud Drive](#icloud-drive)
- [What the sizes mean](#what-the-sizes-mean)
- [Seeing everything](#seeing-everything)
- [The ignore list](#the-ignore-list)
- [Checking for updates](#checking-for-updates)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [The command line](#the-command-line)
- [Where things are kept](#where-things-are-kept)
- [Troubleshooting / FAQ](#troubleshooting--faq)

## The home page

DiskMap opens to its home page. Choose **Go ▸ Home** (⇧⌘H) or the **Home** button above the map to
come back to it.

- **Locations** lists every disk that's connected, with a bar showing how full it is, plus your
  home folder. Each one says when you last scanned it. Click one to see its map:
  - If it has been scanned before, the saved scan opens straight away.
  - If not, it's scanned first.
- **iCloud Drive** is listed too, if you use it (see [iCloud Drive](#icloud-drive)).
- **Recent Scans** lists the scans DiskMap has kept, newest first.
  - **Open** shows the saved scan.
  - **Rescan** scans it again.
  - **Remove** forgets the saved scan, and the earlier scans kept with it (it asks first if there
    are any). Nothing on the disk is touched.
- **What Changed** says how much each disk or folder grew or shrank, and the folder most of the
  change is in, such as "12 GB more than 23 Dec 2026, mostly in Movies". It compares the newest scan
  with the last one from about a day or more before it. Click **Show** to see the change on the map
  (see [What changed since an earlier scan](#what-changed-since-an-earlier-scan)). It's worked out
  in the background, so it can take a few seconds to appear after a scan, and there's nothing to
  say until something has been scanned twice.
- **New Scan…** (⌘N) lets you pick any folder to scan.
- **The banner at the top** says whether DiskMap can see everything (see
  [Seeing everything](#seeing-everything)).

**Scanning** shows a page with what's been found so far: files, folders, size, time taken, and the
folder being read. Scanning a whole disk also shows a bar that fills up as it goes. A whole
Macintosh HD takes about 12–30 seconds. **Stop** (⌘.) goes back to where you started and keeps
nothing.

## Reading the map

- **Every block is a folder or a file,** sized by how much space it uses.
- **A folder** is a colored box with its name and size in a strip across the top. What's inside
  it is laid out below the strip.
- **A file** is a pale tile with a folded corner. Its name and size show when there's room.
- **Colors** come from the folders directly inside the one you're looking at. Everything inside
  the largest is green, the next teal, then blue, purple and so on. Zoom into a folder and its own
  subfolders get a color each. To color by kind of file instead, see below.
- **Hatched blocks** stand for many items too small to draw on their own. The block says how many
  and how much space they use together. **Double-click one** to see just those items, each with
  a block of its own; the path above the map says "… › 12 small items", and **‹** (Back) or
  clicking the folder in the path shows all of the folder again. If the hatched block is too
  small to click, **Go ▸ Show Small Items** opens it. The **This Folder** tab of the list beside the
  map also lists everything in the folder, however small (see
  [The list beside the map](#the-list-beside-the-map)).

### Coloring by kind of file

Click **Color by Kind** at the top right, or choose **View ▸ Color By ▸ Kind of File**, to color
every file by what it is, so you can see at a glance that a folder is mostly video, or mostly
caches. Folders turn grey, so the files stand out. Click the button again, or choose **View ▸
Color By ▸ Folder**, to go back to the usual colors. DiskMap remembers which you chose.

| Color | Kind |
|---|---|
| Vermilion | Video |
| Yellow | Photos and Images |
| Pink | Music and Audio |
| Blue | Documents (PDFs, Office and iWork files, text, e-books, mail) |
| Brown | Archives and Disk Images (zip, dmg, iso, Docker's disk) |
| Sky blue | Apps (and installers) |
| Green | Developer (code libraries, `.git`, `node_modules`, Xcode's DerivedData) |
| Slate | Caches (anything in a `Caches` or `.cache` folder) |
| Grey | Other |

- **A file's kind** comes from its extension, except inside an app, a library or a special
  folder: everything in an `.app` is Apps, everything in a Photos library is Photos and Images,
  and everything in a `Caches` folder is Caches.
- **A folder too small to show its contents,** or a block of small items, takes the color of the
  kind it holds most of.

The **Kinds** tab of the list beside the map (⌘L) shows how much of each kind the folder on the map
holds, largest first. Click a kind to light it up on the map: its files stay bright and everything
else dims. Click it again, or start a search, to stop.

When the map shows a whole disk, it has extra blocks beside the disk's contents:

| Block | What it is |
|---|---|
| **Free Space** (black) | Space the disk has free. |
| **Not Scanned** (grey) | Space the disk says is in use but the scan couldn't see. Point at it for what it's made of: deleted files that apps still have open, unreadable folders, Time Machine snapshots and purgeable space. Double-click it for more (see [Seeing everything](#seeing-everything)). |
| **macOS System** (slate) | The startup disk's sealed system volume, which holds macOS itself. |
| **Swap** (plum) | Memory macOS has moved to disk because apps wanted more than the Mac has. Point at it to see how much is in use. It shrinks after memory-hungry apps quit, and restarting the Mac clears it. |
| **Preboot**, **Recovery** (grey slate) | What the Mac needs to start up, and macOS Recovery. macOS manages them. Any other volume sharing the disk's space appears with its own name. |

Together these blocks add up to the whole disk, as Disk Utility shows it.

The **status bar** at the bottom says when the scan was made, how many files it found, how much
wasn't seen, and how many folders couldn't be read.

## Moving around

- **Point at a block** to outline it. Its path and size show in the status bar, and a card appears
  beside the mouse almost at once. It shows a folder icon in the folder's map color (or the
  file's icon), its size, how many files it holds, when it was modified, and its full path. The
  card follows the mouse from block to block.
- **Click** to select a block (blue outline). **Escape** clears the selection.
- **Double-click a folder's title strip** to zoom into that folder. Double-click a file to zoom
  into the folder holding it.
- **The path above the map** shows where you are. Click any folder in it to go back there. In a
  narrow window it leaves out folders in the middle ("Macintosh HD › … › Movies › TV"); point at
  it to see the whole path. The buttons above the map also take shorter labels, such as "Admin
  Rescan", so the window can be made as narrow as about 820 points.
- **‹ ›** (⌘[ and ⌘]) go back and forward, like a web browser.
- **⌘↑** goes to the enclosing folder, **⌘↓** zooms into the selected folder, and **⇧⌘↑** shows
  the whole scan again.

## Searching

Type in the **search field** at the top right of the map, or press **⌘F** to go there. Matches
are outlined in yellow, and the rest of the map is dimmed. The folders leading to them keep their
names readable. The status bar says how many there are, in how many folders, and how much space
they take.

- **What matches:** part of a name, ignoring capitals, so `invoice` finds `Invoice 2024.pdf`. With
  `*` (anything) or `?` (any one character) the whole name has to match, so `*.dmg` finds disk
  images and `IMG_????.HEIC` finds iPhone photos.
- **A folder whose name matches** counts as one match, and everything in it lights up.
- **Return** lists the matches in the **Search** tab beside the map (opening it if needed), with
  the largest chosen and pointed out on the map; the map doesn't move. Use the arrow keys to go
  through them.
- **⌘G** (Go ▸ Find Next) shows the matches one at a time on the map instead, largest first. If a
  match is too small to see, the map zooms into the folder holding it, and **‹** goes back as
  usual. **⇧⌘G** goes back a match.
- **Matches too small for a block of their own** light up the block of small items they're in,
  or the folder that's too small to show its contents.
- **Escape** in the search field clears it. The search runs again by itself after Move to Trash
  or a rescan.
- **As a list:** with the list beside the map open (⌘L), the **Search** tab lists the matches,
  largest first, and comes to the front when you search. Its rows work like the other tabs':
  point at one to see it on the map, click to select it, press delete to move it to the Trash.
- **Where to look:** the Search tab's **Look in** menu chooses **In the folder shown** (and
  everything inside it; the usual choice, and the whole scan when you're at its top), **Only
  directly in the folder shown**, or **Everywhere**. DiskMap remembers which you chose.
  With the last, `*.md` while looking at `~/Projects` finds just the few `.md` files there,
  not thousands in the folders inside it. The folder is the one shown when you typed the search;
  stepping through the matches doesn't change it.

## The list beside the map

Click the **List** button at the top right, or choose **View ▸ Show List** (⌘L), to open a panel
beside the map; the button stays pressed while it's open, and clicking it again closes it. Drag
the panel's edge to make it wider or narrower; DiskMap remembers whether it's open and how wide.

**This Folder** lists everything directly in the folder the map shows, like a Finder window:
subfolders and files, with Size, Modified and Kind, largest first (click a heading to sort by
name, say). It's the easy way to find small files beside big folders, such as a few `.md` files
next to folders of gigabytes, which are too small to have a block on the map. Pointing at a row,
choosing it, Space, delete and the right-click menu work as in Largest (below); double-clicking a
folder opens it.

**Largest** lists the 500 largest files in the folder the map shows, largest first. It finds what
the map hides: hundreds of big files scattered over many folders, each too small to stand out.

- **Filters:** a minimum size (100 MB at first), and **Not modified for** 1, 2 or 5 years, for
  finding what you've forgotten about. The line at the bottom says how many files pass, and how
  much they take, even when there are more than 500.
- **Columns:** Name, Size, Modified, and the folder it's in. Click a heading to sort by it, and
  drag the line between two headings to make a column wider.
- **Pointing at a row** points the file out on the map: the rest of the map dims a little, and
  the file's block gets an orange outline. A file too small for a block of its own lights up the
  block it's merged into. The status bar shows its full path.
- **Choosing a row** selects the file, and keeps it pointed out until you select something else on
  the map. **Space** previews it, **delete** moves it to the Trash (after asking), and
  right-clicking a row gives the same menu as on the map.
- **Double-clicking a row** zooms the map into the file's folder.
- **The list always shows the folder the map shows:** zoom in, go back or click the path above the
  map, and the list follows.
- Items on the ignore list are left out, as on the map.

## What changed since an earlier scan

When a new scan replaces an old one, DiskMap keeps the old one (see
[Where things are kept](#where-things-are-kept)), so you can see what's changed since: what grew,
what shrank, what's new and what's gone.

- **Start:** choose an earlier scan in **File ▸ Compare With**, or in the **Changes** tab of the
  list beside the map (⌘L). The first time, there's nothing to compare with until you've rescanned.
- **The map** is colored by change while you compare: **red** for what grew, **blue** for what
  shrank, **orange** for what's new, and pale grey for what didn't change. The bigger the change,
  the stronger the color. Folders that grew or shrank are tinted too, so you can follow a change
  down from the top. A folder that couldn't be read in one of the scans is grey.
- **The hover card** adds a **Change** line, such as "+3.2 GB since 24 Oct 2026 14:02 (was 2.1
  GB)".
- **The Changes tab** says how much more or less the folder on the map uses, and lists the biggest
  changes in it: files that changed by 1 MB or more, and folders and files that are new or gone.
  Things that are gone are only in this list, since they have no block on the map. Pointing at a
  row, clicking it and double-clicking it work as in the Largest tab.
- **Stop:** click **Stop Comparing** in the yellow bar above the map, which is there as long as
  you're comparing. It's in the **File** menu too, and the Changes tab has **Don't compare**. Choosing
  other colors, such as with **Color by Kind**, stops it too.

A folder that could be read in only one of the two scans can't be compared, so it's left out of the
totals. That's common when one of them was made as an administrator, since it reads more.

## Finding duplicates

Choose **Item ▸ Find Duplicates in "…"** (also in the right-click menu) to look for files with
exactly the same contents in the selected folder, or the one the map shows. Only files of 1 MB or
more are looked at; smaller ones rarely add up to much.

- **How it checks:** files of the same length are compared by their first and last 64 KB, and
  only those still alike are read in full. The progress page shows how far it's got, and **Stop**
  ends it, keeping what it found so far.
- **What doesn't count:** a hard link and an APFS clone already share their space with the
  original, so removing one would free nothing.
- **The Duplicates tab** of the list shows each group of identical files, the group with the
  most space to gain first. A group's **Size** is what removing all but one copy would free.
  Pointing at a copy shows it on the map; click it to select it, then press **delete** to move it
  to the Trash (DiskMap asks first), or Quick Look it, and so on. A copy inside an app or a library is grey and can't be moved to the Trash
  from here.
- **Checking again is quick:** DiskMap remembers each file's fingerprint, and reads only files
  that changed since.

### Replacing copies with clones

On a Mac's own disk (APFS), a **clone** is a file of its own that shares its contents' space with
the file it was copied from. Replacing duplicate copies with clones of one of them frees their
space, while every copy stays where it is, with the same name, contents and details (dates,
permissions, Finder tags). If you change one later, only the changed part takes new space, and
the others stay as they were.

- **Right-click a group's heading** and choose **Replace Copies with Clones…**. DiskMap keeps one
  copy (one inside an app, if there is one, since that can't be replaced) and replaces the rest.
  To choose the one kept, right-click a copy and choose **Keep This Copy, Replace the Others with
  Clones…**.
- **It asks first,** saying how much it frees and which copies it will leave as they are.
- **Each copy is checked byte for byte** just before it's replaced, then swapped for the clone in
  one step, so a copy is never missing, even for a moment.
- **Left as they are:** copies inside an app or a library, in synced folders (iCloud Drive,
  Dropbox and the like, which could upload them again), on another disk, with other hard links,
  or belonging to another user, and any that changed since the search.

The map and the Duplicates list update straight away: the clones are counted once, and a group
with nothing left to gain leaves the list.

DiskMap reads files to compare them; it changes nothing unless you choose Move to Trash or Replace
Copies with Clones.

## Cleaning up caches

Developer tools leave behind a lot that they can make again: Rust's `target`, `node_modules`,
Python's virtual environments, downloaded packages, and the worktrees coding agents such as Claude
Code work in. Choose **View ▸ Caches to Clean Up**, or the **Caches** tab of the list (⌘L), to see
them all in the folder the map shows, grouped by tool.

- **Tick** what to clean. A group's box ticks everything in it. **Last Changed** helps find what
  you've stopped using. Nothing is ticked to begin with.
- **Move … to Trash…** checks each folder on the disk again, then asks, listing any it will leave
  as they are and why. As always, emptying the Trash is what frees the space.
- **Only known tools' folders are listed,** of 1 MB or more, and only with a sign that they are
  what they seem: a `target` with nothing of Cargo's, Maven's or sbt's isn't. Packages that belong
  to installed software, such as an editor's extensions, aren't listed.
- **Stop builds first.** Cleaning a folder a build is using makes the build fail. The next build
  takes longer, since it starts from nothing.

**Worktrees** (in `.claude/worktrees`, `.codex/worktrees` and `.cursor/worktrees`) can hold work, so
git is asked about each. One is left alone if:
- it has changes that aren't committed
- it has commits that are on no branch
- it's locked, as Claude Code does while a session uses it
- git can't read it, or isn't installed

The caches inside a worktree are listed too, so you can clean its `target`, usually nearly all of
it, and keep the worktree. When a whole worktree goes, its branch and commits stay in the
repository, but files git ignores, such as `.env`, go with it. Git keeps listing the worktree until
you run `git worktree prune` in the repository; do that once you're sure you won't put it back.

## Doing something with an item

Select a block, then use the **Item** menu or right-click it:

| Command | What it does |
|---|---|
| **Zoom In** | Shows that folder on its own. |
| **Quick Look** (Space) | Previews the file or folder under the mouse (or, if there's none, the selected one) in the same Quick Look panel Finder uses, and selects it. Press Space again to close it, or point at another item and press Space to preview that one instead. |
| **Open** (⌘O) | Opens a file in its usual app, or a folder in Finder. |
| **Show in Finder** (⇧⌘R) | Opens a Finder window with the item selected. |
| **Copy Path** (⌥⌘C) | Copies the item's full path. |
| **Rescan This Folder** (⌥⌘R) | Scans just that folder again, after you've changed something in it outside DiskMap. |
| **Ignore This Folder** | Adds the folder to the ignore list (see [The ignore list](#the-ignore-list)). |
| **Ignore Everything Named "…"** | Ignores everything with that name, anywhere. |
| **Move to Trash…** (⌘⌫) | Moves the item to the Trash, after asking. The map and the saved scan update straight away. It's off for anything inside an app or a library (such as a Photos library), since removing one file from inside could damage it; the menu says which. Moving the whole app or library to the Trash still works. |
| **Add to Basket** (⌘B) | Collects the item, to move to the Trash later with others (see [The cleanup basket](#the-cleanup-basket)). |
| **Find Duplicates in "…"** | Looks for identical files in the selected folder, or the one the map shows (see [Finding duplicates](#finding-duplicates)). |

The disk or folder you scanned can't be moved to the Trash from its own map.

**Moving to the Trash doesn't free the space yet.** The space comes back when you empty the Trash.

## The cleanup basket

Collect things as you look around, then move them to the Trash together, instead of deciding about
each one on the spot. Nothing in the basket is changed until you say so.

- **Add:** select something on the map or in a list, and choose **Item ▸ Add to Basket** (⌘B), or
  right-click it. Adding a folder covers everything in it. Things inside an app or a library can't
  be added, as with Move to Trash.
- **Look:** a button at the bottom of the window shows how many items there are, and how much they
  take. Click it, or choose **View ▸ Cleanup Basket** (⇧⌘B), to see them in the **Basket** tab.
- **Take out:** choose **Take Out of Basket** (⌘B again), or press **delete** in the Basket tab. The
  item stays on the disk.
- **Move … to Trash…** checks everything on the disk again, then asks once, naming the largest items
  and how much space they free. A file that has changed since the scan is left alone, and DiskMap
  says so: rescan its folder first if you still want it gone.

Each disk or folder you scan has its own basket. Baskets are empty again when DiskMap quits.

## iCloud Drive

macOS can keep a file in iCloud only, and download it when you open it. It then uses no space on
this Mac, so the map of your disk doesn't show it. The **iCloud Drive** tile on the home page opens
a map of everything in iCloud Drive, whether or not it's downloaded.

- **Sizes are the files' full sizes,** not the space they use here. A folder's tooltip also says how
  much of it is on this Mac.
- **A paler file with a dashed edge and a small cloud** is online only.
- **Folders are named after their apps.** **Your files** is what you see in Finder's iCloud Drive.
- **Nothing is downloaded** by looking at the map. When a whole folder is online only, macOS doesn't
  say how big it is, so it isn't on the map. The status bar counts these folders.
- **It isn't all of your iCloud space.** Photos, device backups and messages use it too, but DiskMap
  can't see them. System Settings ▸ your name ▸ iCloud shows the whole plan. The tile shows only how
  much is free in it.
- **Moving something to the Trash here removes it from your other devices too.** DiskMap says so when
  it asks.

## What the sizes mean

- **Sizes are the space actually used on the disk,** not the length of each file. They differ for:
  - very small files, which still take a whole block on the disk
  - "sparse" files, such as virtual machine disks, which can claim to be huge while using little
  - files kept in iCloud that aren't downloaded, which use nothing on this Mac. DiskMap never
    downloads them. A whole folder that's only in iCloud shows as empty, and is listed with the
    folders that couldn't be read.

  To see the lengths instead, choose **View ▸ Show File Lengths Instead of Space Used**.
- **Sizes are in powers of 1000,** as Finder shows them: 1 GB is 1,000,000,000 bytes.
- **Hard links** (one file with several names) are counted once.
- **Other disks are never included.** Scanning Macintosh HD doesn't count an external drive that's
  plugged in. Scan that drive on its own.
- **Copies that share space are counted once.** Duplicating a file in Finder, or exporting with
  an app that makes "clones", creates copies that share their space on the disk until one of
  them changes. DiskMap counts that space once:
  - The copy whose path comes first alphabetically shows the size.
  - The other copies show 0 bytes. Their tooltip says how many copies there are and where the
    space is counted.
  - Moving one copy to the Trash frees nothing while another copy remains. If you trash the copy
    that showed the size, the next copy takes it over.
  - A copy that has been changed counts in full, even if most of it is still shared, so totals
    can run slightly high.

## Seeing everything

macOS keeps some folders from apps unless you allow it. Anything DiskMap can't read ends up in
**Not Scanned**. There are two ways to see more.

**1. Full Disk Access** lets DiskMap read the folders macOS protects for privacy: Mail, Messages,
Safari, other apps' data and so on.
1. Click **Turn On Full Disk Access…** on the home page, or open **System Settings ▸ Privacy &
   Security ▸ Full Disk Access**.
2. Turn on **DiskMap**. If it isn't in the list, click **+** and choose DiskMap in Applications.
3. Quit DiskMap and open it again, then rescan.

The status bar under the map says whether Full Disk Access is on.

**2. As an administrator,** DiskMap can also read the folders that only an administrator can
open, such as other users' home folders and parts of the system. macOS asks for an administrator's
password each time. There are two ways:
- **Scan Locked Folders as Administrator** reads just the folders this scan couldn't open, and
  adds them to the map. It's quicker, and the map stays where you were. The button above the map
  shows how many there are, and appears only when there are some. It's also in the File menu and
  in the Not Scanned panel.
- **Rescan as Administrator** scans everything again, as an administrator. Use it when the scan is
  old, since the fill-in leaves everything else as it was.

The progress page shows the counts once the password is entered, and **Stop** leaves the map as it
was.

Folders blocked by privacy protection stay locked even to an administrator. Only Full Disk Access
opens those.

**The Not Scanned panel.** Double-click **Not Scanned**, or choose **View ▸ What Wasn't Scanned…**,
to see:
- deleted files that apps still have open, and which apps hold them. Their space comes back when
  those apps quit. Only your own apps are counted.
- every folder that couldn't be read, and why, grouped by what they're for (Apple Intelligence
  models, Spotlight's index, apps' private caches, macOS's own databases)
- the local Time Machine snapshots, and when they were taken
- how much space macOS could free on its own ("purgeable" space, from snapshots and caches)
- how much no app can measure

Some space always stays unseen, even as an administrator. Folders macOS keeps from every app,
snapshots and the space the file system uses for itself can't be listed or measured.

### Freeing space macOS holds

When the disk is nearly full, much of what's left in **Not Scanned** is often space macOS is
holding for itself. The Not Scanned panel has two buttons under **Free up space**:

- **Free Snapshot Space…** removes the disk's local Time Machine snapshots. Time Machine takes one
  every hour and keeps them for about a day, so you can get back files changed or deleted since.
  Each holds the space of those files, which no scan can see. Removing them is what macOS does
  itself when space runs low; DiskMap just does it now. DiskMap asks first, and macOS may ask for
  an administrator's password. Afterwards, Free Space grows and Not Scanned shrinks.
  - You lose those hourly restore points on this disk.
  - Backups on your Time Machine backup disks aren't touched.
- **Open Storage Settings…** opens System Settings ▸ General ▸ Storage. There, macOS's own tools
  can free other purgeable space: iCloud files kept on this Mac too, downloads Apple's apps can
  fetch again, and so on.

Purgeable space is safe to free, since macOS frees it on its own whenever something needs room.
You only need to free it early for something that checks for free space before starting, such as
some installers.

## The ignore list

Ignore things you don't want in the way, such as `node_modules` folders or a backup you know about.
Ignored items in a folder are merged into one hatched **"ignored items"** block, so every total
still matches the disk.

- **Add to the list:**
  - Item ▸ **Ignore This Folder** ignores one folder.
  - Item ▸ **Ignore Everything Named "…"** ignores everything with that name.
- **Edit the list** in **Settings…** (⌘,):
  - A **name** ignores everything called that, anywhere. Wildcards work: `node_modules`,
    `*.photoslibrary`, `Cache*`.
  - A **folder path** starting with `/` or `~` ignores just that folder, such as `~/Backups`.
- **View ▸ Leave Out Ignored Items** switches the list off and on, without forgetting it.

The ignore list only changes the map. Scans still read everything.

## Checking for updates

Choose **DiskMap ▸ Check for Updates…** to find out whether there's a newer version. If there is,
DiskMap says how to install it and offers to open its download page. It doesn't install anything
itself: quit DiskMap, and put the new one in Applications in place of the old one. Your saved scans
and settings are kept. macOS blocks the new one the first time, as it did the first one: see
[Installing](ABOUT.md#installing).

DiskMap can also check once a day, and say on the home page when there's a new version. The home page
asks whether you want that the first time. Change your mind with **Check for updates once a day** in
**Settings…** (⌘,).

**What's sent:** checking asks GitHub, where DiskMap is published, for the latest version number.
GitHub sees your internet address, as it does when you visit its website. Nothing about you, your Mac
or your files is sent. DiskMap doesn't go online for anything else.

## Keyboard shortcuts

| Keys | Command |
|---|---|
| ⌘N | New Scan… |
| ⇧⌘S | Scan Startup Disk |
| ⌘R | Rescan |
| ⌘. | Stop Scan |
| ⇧⌘H | Home |
| ⌘[ / ⌘] | Back / Forward |
| ⌘↑ | Enclosing Folder |
| ⌘↓ | Zoom In |
| ⇧⌘↑ | Show Whole Scan |
| ⌘L | Show List |
| ⌘F | Find (the search field) |
| ⌘G / ⇧⌘G | Find Next / Find Previous |
| Space | Quick Look |
| ⌘O | Open |
| ⇧⌘R | Show in Finder |
| ⌥⌘C | Copy Path |
| ⌥⌘R | Rescan This Folder |
| ⌘B | Add to Basket, or Take Out of Basket |
| ⇧⌘B | Cleanup Basket |
| ⌘⌫ | Move to Trash… (in the Largest and Duplicates lists, **delete** alone) |
| Escape | Clear the selection |
| ⌘, | Settings… |

## The command line

From the project folder, `diskmap` (or `dmap`) does the same scans in Terminal:

```bash
diskmap scan                      # the startup disk, largest items first
diskmap scan ~/Library --depth 2  # a folder, two levels deep
diskmap scan / --denied           # also list the folders that couldn't be read
diskmap scan / --admin            # scan as an administrator (asks for the password)
diskmap top -n 30                 # the 30 largest files, from the saved scan
diskmap top --folders             # folders holding the most in their own files
diskmap caches ~                  # build folders and caches that can be cleaned
diskmap caches ~ --only rust --trash  # move Rust's to the Trash, after asking
diskmap volumes                   # connected disks, used and free
diskmap history                   # the saved scan of the startup disk, and the earlier ones kept
diskmap access                    # does Terminal have Full Disk Access?
diskmap gui                       # open the app
```

Scans from the command line are saved too, so they appear in the app's Recent Scans. In Terminal,
Full Disk Access is the Terminal app's, not DiskMap's.

## Where things are kept

Everything DiskMap keeps is in `~/Library/Application Support/DiskMap/`:

- `scans/` holds one saved scan per disk or folder. A whole Macintosh HD is about 25–30 MB.
- `scans/history/` holds earlier scans, for comparing with later ones. When a new scan replaces an
  old one, the old one is kept here: the 5 most recent, plus the first of each month for 6 months.
  For the startup disk that's about 350 MB at most. To stop keeping them, and delete the ones kept,
  turn off **Keep earlier scans** in **Settings…** (⌘,). `diskmap history` lists them.
- `hashes.sqlite3` remembers the fingerprints of files compared when finding duplicates, so
  checking again is quick. Deleting it only makes the next check slower.
- `settings.json` holds your settings, and where the window was when you last closed it.
  DiskMap reopens it there.
- `diskmap.log` is a log for troubleshooting.

Deleting that folder resets DiskMap. It doesn't affect anything you scanned.

## Troubleshooting / FAQ

**Why does DiskMap's total differ from Finder's "Used"?** Finder's figure includes everything on
the disk: snapshots, purgeable space, the system volume, and anything DiskMap couldn't read.
DiskMap shows its total and the difference (Not Scanned) separately, and explains the difference
in the Not Scanned panel.

**I turned on Full Disk Access but the banner still says Standard.** Quit DiskMap completely (⌘Q)
and open it again: macOS only applies the change to a fresh start. If you've rebuilt DiskMap since
turning it on, macOS may treat the new copy as a different app. Turn it off and on again.

**Rescan as Administrator didn't do anything.** If you cancel the password prompt, the scan doesn't
start, and the map stays as it was.

**A folder I deleted in Finder is still on the map.** The map is a saved scan. Use **Rescan This
Folder** (⌥⌘R) on its parent, or **Rescan** (⌘R) for the whole scan.

**The map looks empty or all one color.** You may be zoomed into a folder with one big item in
it. Use **⇧⌘↑** to see the whole scan.
