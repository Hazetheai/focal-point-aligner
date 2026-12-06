# Working directory & import

## Working directory

Everything you make goes into one **working directory**: exports, focal points, tags and caches. Your original folders are only read, never changed.

- **Choose working directory** (top bar) or pick one from **Recent**.
- Each **set** is a folder of photos or videos:
  - folders **inside** the working directory (for example URL downloads) are sets automatically;
  - **Add folders** adds folders from anywhere. They stay where they are and are only referenced (link icon). Tick **Subfolders as sets** to add each subfolder of a chosen folder as its own set. A folder without loose files but with media subfolders always adds its subfolders.
  - On the desktop app you can also drop folders onto the window.
- Each set exports to `<working dir>/<set>_aligned/`. Its focal data lives in `<working dir>/.fpa/sets/<set>/`.
- When a folder already has a `focal_points.json` or `montage.json` from earlier work, it is **copied** in the first time, so earlier focals carry over and the original stays as it was.
- Status per set: **New**, **In progress** (some focals), **Exported** (`<set>_aligned` has files).
- **Work through** opens each set that is not exported yet, one after another (**Esc** / Done moves on).
- The remove button forgets an external folder. Its exports and focal data stay in the working directory.

In a set from elsewhere, **Discard** hides a file (Arrange → Discarded brings it back with its focal) and **Duplicate** adds a link in the working directory; the original folder never changes.

## Add from URLs

Paste URLs, pick a `.txt` list, or a folder of lists. Each list downloads into a new folder in the working directory, which shows up as a set.

**Naming** (collapsed): the list pattern uses `{name}` (default `image_urls--{name}` → e.g. `image_urls--cats.txt` → folder from `{name}`). The folder template (default `{name}`) supports:

| Token | Meaning |
|-------|---------|
| `{name}` | Name captured from the list filename |
| `{n}` / `{nn}` | 1-based job index (`1`, `01`, …) |
| `{stem}` | Full list filename without `.txt` |

Each download gets the extension its contents call for (a JPEG served from a `.webp` URL is saved as `.jpg`).

## Tools

- **Merge sets…** copies the chosen sets into a new set in the working directory (file names get a `<set>_` prefix). With **Use exports** a set's `_aligned` files are used when it has any. Nothing is deleted.
- **Fix extensions…** renames files whose extension does not match their contents (a JPEG named `.webp`), in sets inside the working directory only. It lists the renames first. Each file keeps its focal, crop, framing and tags; a taken name gets `_2`, `_3`, …

From a terminal: `./focalpoint fix-extensions <folder> [--tree] [--dry-run]`.
