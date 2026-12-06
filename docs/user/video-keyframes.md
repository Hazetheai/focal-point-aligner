# Videos

Videos work like photos, with a few extras. They can be `.mp4`, `.mov`, `.m4v`, `.webm` or `.hap`.

## The timeline (Original)

Under the picture there is a timeline.

![A video with three keyframes on the timeline](img/video.webp)

1. **In**: where the exported part starts. Drag it to trim the start.
2. A **keyframe** (diamond): a moment where you set the focal point.
3. The **playhead**: the frame you see and work on. Click the timeline or drag it.
4. **Out**: where the exported part ends.
5. Reminder: **Shift+click** the timeline adds a keyframe.

Only the part between In and Out is exported.

## Moving the focal point over time

A video can follow a moving subject with **keyframes**: points in time where you set the focal point.

- **Shift+click** the timeline to add a keyframe at that moment, then click the focal point for it.
- Clicking a picture position while on a keyframe updates it.
- Click a diamond to choose how it moves to the next one (steady, or speeding up / slowing down) or to delete it.
- Drag a diamond to move it in time.
- **Del** removes all keyframes of the clip.

In **Place** framing, keyframes also remember where the picture sits, so a clip can glide across the frame.

## Playing it back

On **Preview**, **Play** (or **Space**) plays the trimmed part with the movement. **Keyframes** in the action bar jumps between them.

## Export

Videos need **ffmpeg** installed on the computer (see [Something not working?](troubleshooting.md)). Fill videos export as `.mp4`; Place videos as `.mov` in HAP Alpha with a transparent background, which plays directly in TouchDesigner.
