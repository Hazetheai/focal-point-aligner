# Video & keyframes

Supported video extensions: `.mp4`, `.mov`, `.m4v`, `.webm`, `.hap` (plus the usual still formats).

Frame numbers count decoded frames from the start of the clip (frame *n* is the *n*-th picture), also for phone clips with a variable frame rate. The stored `fps` is the clip's average rate.

## Scrubber (Original)

- Drag the playhead for the **work** frame (thumbs / Preview use this).
- Drag **In** / **Out** handles to trim (export uses in…out inclusive).
- **Shift+click** the track between In and Out to add a **keyframe** at the current focal + crop scale.
- Click a diamond marker to set ease (linear / ease-in / ease-out / ease-in-out) or Delete.
- Drag markers to retime (they cannot cross neighbors).
- Moving the focal while on a video writes/updates the keyframe at the playhead.
- **Del** clears all keyframes (and the focal) for that clip.

## Preview play

**Play** / **Space** loops the trimmed span with the same ease curves used on export. The Keyframes popover shows `selected/total` and jumps by ordinal.

## Place on video

In **Place** framing each keyframe also stores where the picture sits on the canvas, eased like the focal and scale, so a clip can move across the canvas. Framing and Trim are the same for the whole clip (like flips).

## Export

Fill videos export as `{idx:04d}.mp4` via ffmpeg (`libx264` / `yuv420p`). Place videos export as `{idx:04d}.mov` in **HAP Alpha** (transparent canvas, plays natively in TouchDesigner); its width and height are rounded up to a multiple of 4. Install ffmpeg and keep it on your `PATH`. Missing ffmpeg shows a per-item export error.
