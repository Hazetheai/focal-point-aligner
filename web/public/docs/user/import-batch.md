# Import & batch

## Import

Paste URLs, pick a `.txt` list, or a folder of lists. Downloads land under the destination you choose, then the app continues as Batch.

**List naming** uses a pattern with `{name}` (default `image_urls--{name}` → e.g. `image_urls--cats.txt` → folder from `{name}`).

**Folder name** template (default `{name}`) supports:

| Token | Meaning |
|-------|---------|
| `{name}` | Name captured from the list filename |
| `{n}` / `{nn}` | 1-based job index (`1`, `01`, …) |
| `{stem}` | Full list filename without `.txt` |

Each download gets the extension its contents call for (a JPEG served from a `.webp` URL is saved as `.jpg`).

## Batch

- Browse a root folder; the queue lists media-bearing subfolders.
- A folder is **done** when `<sub>_aligned` already contains media; auto-advance skips those.
- **Merge** prefixes sources into one folder; optional delete-after-success.
- **Move aligned** gathers `<sub>_aligned` folders into a sibling `<root>_aligned`.

## Fix extensions

Older downloads can have an extension that does not match the file (a JPEG named `.webp`). **Fix extensions** (Single: the input folder; Batch: the root and each subfolder, not `*_aligned`) lists the files it would rename and asks first. Each renamed file keeps its focal point, crop and place in `focal_points.json`. If the name is taken, `_2`, `_3`, … is added.

From a terminal: `./focalpoint fix-extensions <folder> [--tree] [--dry-run]`.
