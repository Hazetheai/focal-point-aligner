# Workflow

## Opener

1. Choose **Single**, **Batch**, or **Import**.
2. Set target size (ratio chips + resolution presets, or manual width × height).
3. Pick folders / URLs, then **Start**.

Header **Help** and **theme** icons sit top right. The status line at the bottom shows progress and errors.

## Original

- Left click / drag sets a pending focal; wheel grows or shrinks the crop box.
- **Enter** or double-click saves and advances.
- **X** or **Shift+middle-click** discards.
- **D** duplicates the current file on disk and inserts it after the current index.
- Videos: scrubber under the stage sets work / in / out; **Shift+click** the track adds a keyframe.
- **Tags** row under the stage: **T** jumps to the tag field, type a tag and press **Enter** (commas add several; suggestions come from this folder and the Montage library). **×** on a chip removes it. Dashed chips are folder tags (they apply to every file in the folder and are edited in `montage.json` itself). **Esc** leaves the field, then **Enter** saves the focal as usual.

## Preview

Aligned crop of the **same** image as Original.

- Drag to pan the focal; middle-drag or wheel to zoom.
- **Flip X** / **Flip Y**, Overlay neighbors, **Compare** (C), **Commit** (Enter when dirty).
- Videos: **Play** / **Space** loops the trim with interpolated keyframes.

## Arrange

- Original / Aligned thumbs, Reverse, slots **0–6**, Zoom.
- AutoArrange: Color / Depth / Lead / Faces on the action bar.
- Drag thumbnails to reorder (multi-select with Cmd/Ctrl or Shift).
- **Tags** popover on the action bar (or **T**): lists the tags of the selected thumbnails. A plain chip is on all of them; a dashed chip shows `n/N` and its **+** gives it to all. **×** removes a tag from all selected. Type in **Add to all** to tag the whole selection.

## Tags (Montage)

Tags are saved in `montage.json` in the media folder (next to `focal_points.json`), the file Montage reads to build its library; they travel on to Resolve from there. Tags are lowercase, spaces become `_`, and `( ) & | !` are not allowed. If `montage.json` cannot be read (damaged, or online-only in Dropbox) the tag field shows why and nothing is saved, so its tags are never overwritten; make the file available offline or fix it, then reopen the folder. **Fix extensions** and **Duplicate** carry a file's tags to its new name.

## Export

**E** or the Export button writes `{idx:04d}.jpg` for images and `{idx:04d}.mp4` for videos. Focals stay in `<input>/focal_points.json`.

**Esc** returns to the Opener (in batch mode, opens the next pending folder).
