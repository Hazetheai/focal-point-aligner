# Videos

Videos work like photos, with a few extras. They can be `.mp4`, `.mov`, `.m4v`, `.webm` or `.hap`.

## The timeline (Original)

Under the picture there is a timeline.

![A video with three keyframes on the timeline](img/video.webp)

1. **In**: where the exported part starts. Drag it to trim the start.
2. A **keyframe** (diamond): a moment where you set the focal point.
3. The **playhead**: the frame you see and work on. Click the timeline to move it.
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

**Play** plays the part between In and Out over and over, at the clip's own speed: on **Original** (the button under the timeline) you see the whole clip with the frame moving over it, on **Preview** (or **Space** there) the result. **Pause** leaves the playhead where the clip stopped. There is no sound. **Keyframes** in the action bar jumps between them.

## Stills from a clip

A clip can become separate pictures: one every few frames of its trim. Handy for a walk filmed on the phone that you want as a series of photos, with other pictures between them. Two buttons on **Original**, shown for clips:

- **Replace with stills** (one click): the whole trim becomes stills, every 12 frames the first time (afterwards, the last choice you made). They take the clip's place and the clip is set aside. The message at the bottom has **Undo**, which removes the stills and brings the clip back.
- **Stills from this clip**: a panel to choose.

![The Stills panel with two sections](img/stills.webp)

- **Sections**: one to start with, from In to Out. **+ Section** adds another. **From** and **To** are frame numbers: type them, or use **From here** / **To here** for the playhead's frame. Sections may overlap.
- **Which stills**: **every** 6, 12, 24, 30 or any number of frames, or a number of **stills** spread evenly from From to To.
- **Where**: **In place** (where the clip is), **After the clip**, **Start**, **Middle** or **End** of the set, **Position** (any place in the set), or **Spread across the set** (evenly from the first place to the last, with the set's other pictures between them). Start, Middle, End and Position count in the set as it was before.
- **Keep the clip**: on at first. Off sets the clip aside; it can be brought back from **Discarded** in Arrange. With In place and the clip kept, the clip stays right after its stills.
- The line under it says what will happen, for example `2 sections · 41 stills · positions 1–21 and 30–49`.
- **Make stills**: a bar shows the progress, **Cancel** stops it (nothing is added). Afterwards the stills are in the set and the first one is selected; the message offers **Undo**.

Each still is a full-size JPEG and starts with what the clip has at that frame: focal point, zoom and Place position (following the keyframes), flips, Fill or Place, trim and tags. They play at the player's pace (6f, 12f, ½ s…) like any picture. Tick **Keep the clip's timing** to give each still the length of the gap to the next one in the clip instead, so they play at the clip's own speed (every 6 frames of a 30 fps clip = 0.2 s each; every 120 frames = 4 s each). All stills of one clip share a **thread** named after the clip, so Montage plays them as one image thread.

Stills are named after the clip and the frame (`walk__f00123.jpg`). In a working directory they are kept in the set's own folder (`.fpa/sets/<set>/media/`), so your folder is not changed; in a plain folder they go beside the clip. At most 300 stills at a time.

## Export

Videos need **ffmpeg** installed on the computer (see [Something not working?](troubleshooting.md)). Fill videos export as `.mp4`; Place videos as `.mov` in HAP Alpha with a transparent background, which plays directly in TouchDesigner.
