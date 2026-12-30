# On the phone

The phone app frames photos and video clips the same way as the desktop app, on your iPhone, also without a connection. When you are home, send the set to the computer and carry on there.

## Start

1. Open `hazetheai.github.io/focal-point-aligner` in Safari.
2. Tap **Share**, then **Add to Home Screen**, and open the app from there. Only then does the iPhone keep your photos and focal points for good; in Safari alone it may clear them after a while.
3. Tap **New set from Photos** and pick photos and clips. The app keeps its own copy; your Photos library is never changed.

If nothing is added after you picked photos, one of them may still be in iCloud (**Optimise iPhone Storage**): the iPhone hands over none of them when one cannot be loaded. Open the photos in Photos while you are online, or choose fewer at a time to find the one, then pick them again. Saving them to **Files** and choosing them there works too. Pictures that arrive but cannot be read are named in a message.

Your sets are listed on the first screen. Tap a set to open it. Its **⋯** button renames, copies, archives or deletes it:

- **Copy** makes a second set with its own order, focal points and tags. Both share the same photo and clip files, so a copy takes almost no space.
- **Archive** moves the set to **Archive** at the bottom of the list, out of the way; nothing is deleted. **Unarchive** brings it back.
- **Delete** removes the set from the app. A weave that uses its clips keeps them.

A weave sits under the set it was made from, with the weave badge, and says *Weave of* that set (with *(deleted)* if the set is gone). The **⋯** of a set lists its weaves.

## Help mode

Tap **?** at the top of any screen, then tap anything: a note says what it does and, under *Right now*, what it would do at the moment (the set, the selected picture or pick, the clip on the lane). While help mode is on a tap only explains; tap **?** again or **Done** to leave it.

## Focal

The whole photo, with the frame the picture will use.

- **Tap** the subject: that is the focal point.
- **Drag** anywhere to move it a little: the point moves with your finger, so your finger never covers it.
- **Pinch** to make the frame bigger or smaller.
- **Double-tap** to keep it and go to the next photo.
- Under the photo: tags (they go to Montage with the set), **Centre**, **Clear**, **Duplicate** and **Remove from the set** (the last two with Undo). The strip at the bottom shows every photo; a green square means it has a focal point.
- **Duplicate** puts a copy right after the picture and shows it. The copy starts the same and has a focal point, frame, trim and tags of its own: one photo in two framings, or two parts of one clip. It takes no extra room on the phone. A duplicated clip goes to the Mac once, and the copy arrives as a link to it (needs Aligner 0.8.6 or newer there).

## Clips

A clip shows one frame at a time, the one at the **playhead** (the white line on the bar under the picture). Its square in the strips has a ▶.

- **Drag along the bar** to move the playhead; the picture follows. It snaps to In, Out and keyframes, unless the frames are far enough apart to aim at a single one (zoomed in, or in a short clip).
- **Zoom** for a tiny part of a long clip: pinch the bar, or tap the magnifier buttons, down to single frames. The thin line under the bar shows which part you see. Hold your finger at an end of the bar and it moves on.
- The two **frame** buttons on the right move the playhead by one frame. For three frames: go to the first, tap **In**, step forward twice, tap **Out**.
- The box in the middle shows how long the part between In and Out is. Tap it to fit that part on the bar.
- **In** and **Out** (the two bracket buttons) start and end the clip at the playhead. The part outside is dimmed on the bar and is not saved or played.
- The first time you tap the subject, the clip gets a **keyframe** (a diamond) at In and one at Out, so the whole clip uses that focal point. Move the playhead and tap again (or drag, or pinch) to add a keyframe there: the frame then moves smoothly from one keyframe to the next.
- On a keyframe, the button beside it removes it, and the chip says how the move to the next keyframe runs (**Ease in-out**, **Linear**, **Ease in**, **Ease out**); tap it to change. In and Out stay: they belong to the trim.
- **Play** plays the trimmed clip in a loop, with the frame moving as it will be saved. Pause leaves the playhead where it stopped. The picture in the strip is the frame at the playhead.
- **Clear** (the ✕ under the picture) removes every keyframe of the clip.
- **Stills**: the **⋯** button at the end of the bar. **Replace with stills** turns the whole trim into stills, every 12 frames the first time (afterwards your last choice), in the clip's place, and the clip leaves the set; **Undo** in the message brings it back (after the message has gone, the clip is still in your Photos library). **Stills…** opens a full-screen sheet with the same choices as on the Mac: sections of frames (**From here** / **To here** use the playhead), every 6, 12, 24, 30 or any number of frames or a number of stills, where each group goes (in place, after the clip, start, middle, end, a position, or spread across the set), **Keep the clip** and **Keep the clip's timing**. A line says how many stills and where; **Make stills** shows progress with **Cancel**. It first checks there is room on the phone. Each still keeps the clip's focal point, frame size, flips and tags at its frame. Stills play at the player's pace like any photo; with **Keep the clip's timing** each lasts as long as the gap to the next one in the clip, so they play at the clip's own speed. **Send to Mac** carries them with a thread named after the clip, so Montage plays them as one image thread.

  ![The Stills sheet](img/phone-stills.webp)
- Preview has the same bar, with the same buttons (**Stills** too): dragging, pinching, **Place** and its buttons change the keyframe at the playhead. Flips and Fill / Place belong to the whole clip. The Overlay shows the end of the previous clip and the start of the next one, to line up the cut.

## Preview

The aligned picture as it will be saved.

- **Fill** (the usual): drag to move the picture in the frame, pinch to zoom.
- **Place**: the picture sits on a clear canvas. Drag to move it (it snaps to the middle and the thirds), pinch to resize it. **Fit**, **Fill size**, **1:1** and **Centre** set it in one tap.
- The two flip buttons turn the picture left ↔ right or upside down.
- **Overlay** (the first slider under the picture): lays the previous photo (slide left) or the next one (slide right) over this one, fainter or stronger, so you can line them up. It stays on as you go from photo to photo; the middle is off.
- **Length** (the hourglass slider): how long this photo stays on screen when the set plays, in frames at 60 per second (*12f* = 0.2 s, *120f* = 2 s). Until you move it, the photo follows the pace chosen in Play. Tap the value to put it back on the pace. In Arrange the photo then shows its length in the corner.

## Arrange

Every aligned picture in order.

- Tap a picture to choose it, double-tap to open it in Focal. **Press and hold, then drag** to move it.
- **Sort by colour** puts white, grey and black first, then the rainbow, into a new numbered arrangement. **Original** (the order you picked them in) never changes; your own changes also go into a numbered arrangement. Tap a number to switch.
- **Reverse** turns the order around. **Play** shows the pictures one after another, full screen, upright or sideways as you hold the phone; choose how long each stays (photos with their own length keep it).

The size button at the top (for example `1920×1080`) changes the picture size of the whole set.

## Weave

Weave several clips into one sequence: frames and short runs from each clip, in any order, like picking the best parts of several takes. **Weave** (in Arrange, when the set has clips) makes a new set, *Weave · your set*, and opens it; when the set already has weaves, it lists them (the button says how many) with **New weave** underneath. A weave left with nothing in it is not kept. Your set stays as it is. Hold the phone sideways; upright, the screen asks you to turn it. The arrow at the top left (or **Leave the weave**) leaves without making anything: your picks are kept, and **Weave** in that set brings you back to them. In the list of sets a weave has the weave badge on its picture and says which set it is a weave of (and *draft* until you press Done).

- **Library** (left): the set's clips, and its photos under **Photos**. Tap a clip to open it on the lane at the bottom. The number beside a clip is how many picks come from it. Tap a photo to add it after the chosen pick.
- **Lane**: the clip's frames in a row with the white playhead. Drag to look through the clip; the picture above shows the aligned frame. The magnifier buttons zoom in until each frame has its own tile; zoomed in, the frames move under the playhead. ▶ plays the clip from the playhead.
- With the pencil on, dragging along the lane **chooses frames** (a dashed box); **Take** (right, by your thumb) adds them as a run, which plays as a short clip at the clip's own speed. With nothing chosen, Take adds the frame under the playhead as a still. Tap the lane to drop the choice.
- After a Take the playhead sits on the frame right after it, wherever that was, so the next stretch you paint carries on from there. Grab the white line to move the playhead (with the pencil on too).
- **The row along the bottom** is the weave in the order it plays. A new pick slides under the Take button, so its amber edge is right under your thumb. Tap a pick to choose it. **Press and hold, then drag** to move it; the others move aside. A swipe without holding scrolls the row. Drag the **amber edge** of the chosen pick to make it longer: a still becomes a run, a run takes in more frames, a photo stays on screen longer.
- The two buttons left of the row are switches; tap to change: new picks go **before** or **after** the chosen one, and tiles are all **the same size** or **as long as they play**.
- **Slip and trim**: tap a run or a frame in the row and its box on the lane turns white. Drag the box to play a different part of the clip at the same length (slip); drag its ends to start or stop it earlier or later (trim).
- **Patterns** weave clips by a rule. Tick clips in the library (the box beside each) and press **Pattern**: one frame of each in turn, ten times over, each clip starting at its playhead. The pattern is one pick in the row (striped in its clips' colours), with ordinary picks before and after it, so it can cover a stretch or the whole weave. Tap it and the panel shows its rules:
  - one row per step: tap the clip's name to see it on the lane, − / + for how many frames of it play; **Add** puts the clip on the lane in as another step (up to six);
  - **×10**: how many times the steps repeat;
  - **Carry on** / **One clock**: with Carry on each clip picks up where it stopped last time, so it plays on unbroken between the others. With One clock every clip runs on the same clock, like cutting between cameras, and what a clip shows while another plays is passed over;
  - **End: loop / stop / skip**: what happens when a clip runs out: it loops back to where it started, the pattern stops, or that clip drops out and the others carry on;
  - the line under its name: how long it plays and how many pieces Done makes (300 at most).
  On the lane, stripes show the frames the pattern plays from that clip; drag the white box around them to start the clip elsewhere. **Play** loops the pattern in the preview (the first round may stutter while the frames are read). **Break apart** turns it into ordinary picks you can slip and trim one by one. Done makes each step played into a short run that shares the clip's file, so a pattern takes no extra space; opening the weave again gives you the pattern back, rules and all.
- **The chosen pick** (right): for a run ▶ plays it over and over, for a still or photo the first button plays the weave full screen from there; the magnifier shows where the pick came from on the lane, the bin deletes it (**Undo** in the message brings it back). **Length** is how many frames the pick takes from its clip (a photo's **Hold** is how long it stays). For a run, **Split into … stills** replaces it with stills, **Stills apart** frames from each other; choose whether the stills keep **the player's pace** (hourglass) or **the clip's timing** (film).
- **Full screen** (top right) plays the weave at the set's picture size. Turn the phone and the picture turns with it, so a portrait weave fills the phone held upright.
- **Done** makes the stills and runs and goes back to the set. Original is the order of the weave: a first suggestion. Done again after changes makes only what changed; nothing is made twice. Until then the set's title says *changes not made yet*. Arrange, sort and reverse it as any set; the numbered arrangements keep your changes. **Weave** in that set opens the weave again.

A run and the clip it came from share one file, so runs take no extra room. The weave keeps each clip whole (out of sight), so a run can carry on past its end later. **Send to Mac** carries the clips whole, the stills and photos; on the computer each run arrives as a link to its clip (Aligner 0.8.6 or newer).

## Save and send

The arrow button at the top right:

- **Pictures to Photos**: makes every aligned picture (JPEG, or PNG with a clear background for Place; a clip becomes an aligned MP4 of its trim, Place clips on black or white), then **Share** opens the iPhone's share sheet: choose **Save Images** (with clips: **Save to Photos**). Many pictures go in groups: up to 20, or 200 MB, at a time.
- **Video**: the set as an MP4, each photo for its length (or the pace chosen in Play), each clip for its trim. Place pictures sit on black or white. Then **Share** and choose **Save Video**. The sound of clips is not kept.
- **Collage**: one picture with every photo in order. Choose columns, gaps and background.
- **Send to Mac**: **Pack the set**, then **Send** and choose AirDrop to your Mac. A set over 200 MB is too much for the iPhone to share straight from the app, so **Send** shows it as a file first: tap **More…** there, then AirDrop; **✕** brings you back. In Safari, without the Home Screen app, it goes to Downloads: AirDrop it from the Files app. On the computer, press **Add from phone…** on the start screen: the set is listed there when it is in Downloads (see [Folders & downloads](import-batch.md#from-the-phone-app)). Without the phone app, a day's photos and clips can also come [by cable](import-batch.md#from-the-phone-by-cable). The set opens there with its focal points, order, arrangements and tags; clips keep their trim and keyframes. The clips themselves go as they are, so a set with long clips makes a big zip (at most 4 GB).
