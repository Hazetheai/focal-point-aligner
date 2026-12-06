# Workflow

## Start: working directory and sets

1. **Choose working directory**: where exports and focal data go.
2. **Add folders** from anywhere (or **Add from URLs**). Each folder is a set; originals are never changed.
3. Open a set, or **Work through** the sets that are not exported yet.

Change the canvas size in the Aligner's **Size** menu (it is remembered per set). See [Working directory & import](import-batch.md).

## Original

- Left click / drag sets a pending focal; wheel grows or shrinks the crop box.
- **Enter** or double-click saves and advances.
- **X** or **Shift+middle-click** discards.
- **D** duplicates the current item and inserts it after the current index (in a set from elsewhere this is a link in the working directory).
- **K** (Place only): **Trim** — drag a box on the photo to keep only that part; double-click clears it.
- Videos: scrubber under the stage sets work / in / out; **Shift+click** the track adds a keyframe.
- **Tags** row under the stage: **T** jumps to the tag field, type a tag and press **Enter** (commas add several; suggestions come from this folder and the Montage library). **×** on a chip removes it. Dashed chips are folder tags (they apply to every file in the folder and are edited in `montage.json` itself). **Esc** leaves the field, then **Enter** saves the focal as usual.

## Preview

Aligned crop of the **same** image as Original.

- **Fill**: drag to pan the focal; middle-drag or wheel to zoom.
- **Place**: drag to move the picture on the canvas (it snaps to edges, center and thirds; hold **Alt** to move freely); wheel or middle-drag scales it around the focal. **Fit**, **Fill size**, **1:1** and **Center** set the size in one click.
- **Flip X** / **Flip Y**, Overlay neighbors, **Compare** (C), **Commit** (Enter when dirty).
- Videos: **Play** / **Space** loops the trim with interpolated keyframes.

## Arrange

- Original / Aligned thumbs, Reverse, slots **0–6**, Zoom.
- AutoArrange: Color / Depth / Lead / Faces on the action bar.
- Drag thumbnails to reorder (multi-select with Cmd/Ctrl or Shift).
- **Discarded** (trash count on the action bar) lists discarded files; the restore button brings one back at the end, with its focal and framing.
- **Tags** popover on the action bar (or **T**): lists the tags of the selected thumbnails. A plain chip is on all of them; a dashed chip shows `n/N` and its **+** gives it to all. **×** removes a tag from all selected. Type in **Add to all** to tag the whole selection.

## Framing: Fill or Place

The **Framing** menu on the action bar (or **F**) switches the current item:

- **Fill** (default): the picture covers the whole canvas with the focal in the middle; zoom stays inside the picture. Like *Fill* in Final Cut Pro or Figma, or CSS `object-fit: cover`.
- **Place**: the picture keeps its shape and can sit anywhere on the canvas at any size; whatever it does not cover is transparent (checkerboard on screen). The focal is the anchor: it is where the picture is positioned and what it scales around. Switching from Fill keeps the current look, then you move and scale it on Preview.
- **Trim** (K, on Original) masks a Place picture to a box, like *Crop* on a Figma image.
- **Default for this set** in the same menu sets the framing of every item that has not chosen its own.

## Tags (Montage)

Tags are saved in the set's `montage.json` (in a working directory: `.fpa/sets/<set>/montage.json`, next to `focal_points.json`), the file Montage reads to build its library; they travel on to Resolve from there. Tags are lowercase, spaces become `_`, and `( ) & | !` are not allowed. If `montage.json` cannot be read (damaged, or online-only in Dropbox) the tag field shows why and nothing is saved, so its tags are never overwritten; make the file available offline or fix it, then reopen the folder. **Fix extensions** and **Duplicate** carry a file's tags to its new name.

## Export

**E** or the Export button writes into `<working dir>/<set>_aligned/`:

| | Fill | Place (transparent canvas) |
|---|---|---|
| Photo | `{idx:04d}.jpg` | `{idx:04d}.png` |
| Video | `{idx:04d}.mp4` (H.264) | `{idx:04d}.mov` (HAP Alpha) |

The dialog shows how many of each it will write. Focal data stays in the working directory.

**Esc** (or Done) returns to the set list; while working through sets it opens the next one.
