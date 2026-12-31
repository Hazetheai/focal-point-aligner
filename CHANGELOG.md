# Changelog

What changed for the person who uses the Focal Point Aligner, newest first.

## 0.8.10 (2026-12-31)

- **Arrange: after a drag, a thumbnail no longer shows another picture**, which made it look as if one was there twice. The
  page asked for a picture by its place, and the engine could still have the order from before the drag. Now it asks by name.
  The same goes for the pictures in Original and Preview, and for clips. Only the picture on screen was wrong: the files and
  their focal points moved as they should.
- **Several quick drags end in the order you made.** When the engine was slower than you, a later drag could be applied to an
  order you no longer saw. The order shown and saved was then a different one from yours, so check a set you arranged very
  quickly. A picture you discarded or clicked right after a drag could also be the wrong one; a discarded one is still in the
  list of discarded pictures.
- A drag while a sort (Color, Depth, Lead, Faces) is running no longer mixes up its result.

## 0.8.9 (2026-12-31)

- **A ready-made app for the Mac.** Like the Windows zip, it needs no Python, Node, Rust or Homebrew on the other computer.
  Unzip it and drag the app into Applications. For Macs with Apple silicon (M1 or newer) and macOS 15 or newer. It isn't
  registered with Apple, so the first time you have to allow it in System Settings; the `README.txt` beside it says how.
  Clips still need ffmpeg.
- That app keeps its settings and sorting models in your Library folder, not beside its code, so you can replace it with a
  newer one and keep them. An app you built yourself works as before. The two don't share settings: choose your working
  directory once in the new one, and your sets are there.
- **On the Mac, nothing is reported to Microsoft.** ONNX Runtime, the part behind Depth sorting, sends data about its use to
  Microsoft in its newest Mac version, unless it is told not to. The app switches that off now, also in one you built
  yourself. The part in the Windows download doesn't have that sender.
- iPhone photos in the HEIC format need a reader that isn't in the download because of its licence. **Check setup** shows the
  line that gets it.

## 0.8.8 (2026-12-30)

- **Discarding a second picture of the same name no longer deletes the first.** With a folder opened directly (by the command
  line or a script, not as a set of a working directory), a picture you discard goes to `discarded` in that folder. When one
  of that name was there already, it was replaced. Now the earlier one gets a number (`photo_2.jpg`), and both stay in the
  list of discarded pictures, each with its own focal point and tags. It gets the number when you open the folder with the new
  picture in it, so it can come back beside the new one. The new one starts with the earlier one's focal point and tags, as
  before; what you change there is its own. The same for damaged files, which the app moves to `discarded/invalid`.
- **Merge sets… says what it leaves out.** Runs, duplicates and stills are kept in the app's own folder, not with your
  originals, so a merge only has them when they are in the set's exports. The bottom line now says how many are left out,
  and which (the first five of each set).

## 0.8.7 (2026-12-30)

- Phone app: **Duplicate** in Focal, next to Remove. The copy goes right after the picture, in every order, with a focal point,
  frame, trim and tags of its own. It takes no extra room: a duplicated clip is sent to the computer once, and the copy
  arrives as a link to it (the computer needs Aligner 0.8.6 or newer).
- Phone app: photos and stills added to a weave you left without **Done** are no longer dropped, and deleted, by the next Done.
- Phone app: a picture removed from an unfinished weave no longer goes missing when **Done** makes it again within a few
  seconds, and tapping the empty place of a removed one no longer stops the Weave screen.

## 0.8.6 (2026-12-30)

- **A weave from the phone arrives whole.** Add from phone brings in its stills, photos and runs, in the weave's order, with
  tags and arrangements. A run is a link to the clip it was picked from, so it takes no extra room (on a disk without
  links, such as a USB stick, the clip is copied for each run while there is room). The whole clips are set aside, under
  **Discarded** in Arrange. Weaves you added before get their runs the next time you open them.
- **Windows: the ready-made zip needs no Python, Node or Rust** on the other computer. Before, it only worked where Python was
  installed in the same place. It has made-up pictures to try. The reader for HEIC photos isn't in it because of its
  licence: **Add HEIC photos.bat** in the folder gets it.
- **ffmpeg missing?** The start screen and the export window say so, and Help says where to get it. ffmpeg isn't part of the app.
- **Clips play at their own speed** on the computer. Before, the app looked up every frame in the clip again, which gave 2 to 9
  frames a second with clips from a phone. **Original has Play too** now, under the timeline: the whole clip, with the
  frame moving over it. (On Original, Space still goes to the next picture.)
- **Popovers stay inside the window.** Composition guides, Image details and the ones at the ends of a clip's timeline could be
  cut off, most of all in a small window. The buttons of the next row no longer cover an open one.
- Phone app: **Stills are in Preview too,** behind the **⋯** at the end of the bar, as in Focal.
- Links to web pages in Help open in your browser, not in the app's window.
- The app is under the MIT licence. New: a readme for people who use the app, and a list of the parts made by others.

## 0.8.5 (2026-12-30)

- Phone app: **a large set goes to the Mac as one file again,** instead of in parts. Over 200 MB, Send shows the set as a file on
  a screen of its own: tap **More…**, then AirDrop, and ✕ to come back. Tried on an iPhone with made-up files of 1 GB: they
  arrived whole. The computer still reads sets that were sent in parts.
- Phone app: **packing a set is faster,** about four times when the iPhone runs the app without its fast compiler (1 GB took
  a minute and a half there), and the bar now counts the megabytes.

## 0.8.4 (2026-12-30)

- Phone app: **Send to Mac works for large sets.** With a set of about 1 GB, Send turned the screen white, then black:
  the iPhone's browser engine takes everything that is shared into memory at once, and iOS closed the app. A set over
  200 MB now goes in parts of 200 MB, one after the other, and each can be sent again.
  Update the computer too: it joins the parts by itself, in **Add from phone…**, and says which one is missing.
- Phone app: **the progress bar stays in view** while pictures, a video, a collage or a set are made, wherever Save and send
  is scrolled to. It is also larger, and it shows while the share sheet is being opened.
- Phone app: pictures and clips to Photos also go at most 200 MB at a time (a single larger clip still goes whole), and a share that failed because the phone
  could not read the files now says so. Before, it looked as if nothing had happened.

## 0.8.3 (2026-12-30)

- Phone app: picking photos from the photo library could bring nothing, with no word about it. The likely cause (not
  confirmed on an iPhone yet) is a photo that is still in iCloud: when a single one cannot be loaded, the iPhone hands over
  none of them. The app cannot change that, but now says that nothing was added and what to do. Photos and clips that
  arrive but cannot be read are all named, with what to do.
- Phone app: **clips play evenly.** The iPhone's browser engine could not draw large frames as fast as the clip runs, so
  playing fell behind: 4K at 60 frames a second ran at about a quarter of its speed when tried on a Mac. Frames are now
  drawn a faster way and in step with the screen. Very short selections loop without a pause, and Pause no longer
  shows an old frame for a moment.
- Phone app: **choosing a tiny part of a long clip is easy.** The bar under a clip zooms, by pinching or with the
  magnifier buttons, down to single frames, and moves along with the playhead. Two buttons move the playhead by one
  frame. The length between In and Out is always shown; tap it to fit that part on the bar.
- Phone app: **Undo** after removing a picture or replacing a clip with stills stays for its whole time. Before, another
  message (such as "Added 3 items") ended it early, and the picture's file was deleted.
- **A second copy of the app** (another folder or version) no longer works with the engine of the one already open, and so
  with its settings. Each copy now has its own engine, and on Windows the shortcut no longer stops the other copy's.
- **A web page open in your browser** could still show the picture open in the app, and learn its size. Now it cannot.
- **Mac: clips work when the app is opened from Finder or the Dock.** There it did not find an ffmpeg installed with Homebrew
  ("ffmpeg not found on PATH"), nor did **Check setup**.
- **Colours of clips:** exported clips were still slightly too dark (up to 5 of 255), and Preview showed them about 2 too
  dark. Both now match the original. Not yet for the iPhone's HDR clips: their colours are not converted, so they still look
  different. Exported MP4s now also say how to read their colours (BT.709; in small SD sizes with the BT.601 matrix, as
  before); until now players had to guess.

## 0.8.2 (2026-12-28)

Fixes from a review of the whole app. **If you use it on two computers, update both together:** 0.8.1 still drops the
focal points of files that have not arrived through Dropbox yet.

- **Only the app's own windows can use its engine.** Before, a web page open in your browser could send it requests
  while the app was running, even start **Work in place**.
- **Work in place** no longer stops halfway because of one locked file or one duplicate without a focal point. If it is
  stopped (the app quits, the computer switches off), it finishes the next time you open the set. If it cannot, the
  message says what to do.
- **Export** no longer leaves half a clip behind when the app quits, crashes or the disk fills up. The files of an earlier
  export stay as they were until all new ones are ready, and a set counts as exported only when every file is there.
  An old file that cannot be replaced or removed because another program has it open is named.
  On Windows, a finished export into Dropbox no longer ends in an error because Dropbox was looking into its hidden
  folder, and **Work in place** no longer leaves an empty one behind.
- **Closing the app** saves the focal point or length you changed just before. It closes within a few seconds even when
  its engine hangs.
- Focal points are no longer lost when a set is opened before Dropbox has fetched all its pictures, when one value in the
  file is damaged, for names with umlauts used on a Mac and a PC, or when two windows change the working directory.
- **A Mac and a PC on one Dropbox folder:** pictures, clips and folders with an umlaut or accent in their name ("Küche")
  now keep everything set on the other computer: tags, the "exported" mark and the set itself were not found there, and
  a stopped **Work in place** could not be finished. A picture that got tags on both computers has them all again.
- Merging folders of the same name no longer replaces files of the same name.
- Originals could be lost in three rare cases: **Fix extensions** with two pictures such as `A.png` and `a.webp`, and
  `./focalpoint export --output` or `merge --delete-sources` with the originals' folder written in other capitals or
  through a link.
- Changes made just before leaving a set, exporting, turning the frame or reloading are saved. Fast **Enter**, **X** and **D**
  act on the picture you see.
- Windows: discarding a picture while the page was still loading it could fail halfway. The picture stayed in the list and
  was gone the next time you opened the set.
- Clips: no black frames at the end; moving a clip in the order takes its trim and keyframes along; moving the playhead
  keeps the change just made.
- **Colours:** iPhone (Display P3) and Adobe RGB photos keep their colours, and HD clips no longer shift. New exports of HD
  clips therefore look slightly different from older ones; the new ones match the original.
- Previews and thumbnails always belong to the picture they are shown for.
- `./focalpoint export --output` only replaces its own earlier exports in that folder.
- Phone app: when the storage is full it says so and keeps your changes in memory; an update that arrives only in part no longer
  leaves the app blank offline; **Undo** keeps what you did since; **Send to Mac** opens at the picture you were on.
- **Open in Montage** no longer says that your Place pictures play as Fill and need an export first: Montage plays them as
  you framed them.
- The buttons under the picture no longer overlap in narrow windows, and long messages on the start screen show in full.

## 0.8.1 (2026-12-27)

- Preview shows a clip with the crop it is exported with. When you opened a clip on Original and went to Preview, it
  could show the first frame with the crop of another keyframe; saving there wrote that crop into the clip.
- Preview: pausing a clip after choosing one of its **Keyframes** showed the frame it stopped on with that keyframe's
  crop. Now pausing lets the keyframe go; if you had changed it without saving, the clip goes back to it and keeps your
  change.
- Guide, README and Help checked against the app, with new pictures: Node.js 20.19 or 22.12 is needed, pictures without
  a focal point are not exported (their numbers are skipped), how to open the app on macOS 15, the phone app's address,
  and what Reverse does.

## 0.8.0 (2026-12-27)

- **Add from phone…** now takes a day's capture by USB cable. Import the iPhone into one folder (Image Capture on the
  Mac), choose that folder once, and each time the window lists what is new in it, by day. A day's photos and clips
  become a set in the order they were taken; HEIC photos become JPEG; voice recordings go to a folder for Live. The
  import folder is only read, and what you added is not offered again.
- **Add from phone…** also lists new sets from the phone app that are in Downloads, so there is no zip to look for.
  **Choose a .zip…** still takes one from anywhere.
- Check setup has a line for iPhone photos (HEIC). The first `npm run dev` after this update installs the reader and
  needs the internet once.
- Phone: **Weave** picks frames and short runs from several clips and lays them out in one row, in the order they
  play, like comping takes. Hold to move a pick, drag its edge to make it longer, split a run into stills at the
  player's pace or the clip's own timing. **Done** makes a new set with the weave as its first order; your set stays
  as it is. Full screen plays the weave at the set's size, upright or sideways.
- Phone Weave: painting on a clip now only chooses frames; **Take** (now on the right, by your thumb) adds them, and
  the new pick slides under Take so you can drag its edge straight away. After a Take the playhead sits just past it,
  so the next selection carries on from there. The preview is bigger, the pick panel tidier, and **Split into 4
  stills** says what it does.
- Phone Weave: leave it any time (the arrow at the top left, also when the phone is upright); the picks wait for you.
  Weave sets carry a badge and say which set they came from. The two buttons by the row are now one-tap switches. Tap
  a pick in the row to slip it to another part of its clip, or trim its ends, right on the lane.
- Phone Weave: **patterns**. Tick clips and press **Pattern** to weave them by a rule (say one frame of this clip, two
  of that, twenty times over), as one pick among the others. Each clip carries on where it stopped, or all run on one
  clock; choose what happens when a clip runs out. Stripes on the lane show what it plays, and dragging them moves
  where a clip starts. Done makes the pieces; the weave keeps the rules, so you can change them later.
- Phone: each set's **⋯** button renames, copies, archives or deletes it. A copy shares its files, so it takes almost
  no space. Weaves sit under the set they come from and keep saying which set that is, also after it is renamed or
  deleted.
- Phone: **help mode**. Tap **?**, then anything on the screen, to learn what it does and what it would do right now.
- Phone Weave: **Weave** on Arrange is easier to find, and opens the set's weaves instead of making a new one every
  time (the cause of the duplicate weaves). A weave left empty is not kept. A pattern's tile shows frames from across
  it.
- Phone: pictures that sometimes stayed blank (in Arrange and in the weave) now load: one that failed is tried again
  instead of staying empty. A slipped or trimmed run gets a new thumbnail. The app draws at most at twice the screen's
  pixels and makes small pictures two at a time, which uses less battery.
- Phone: **Play** in Arrange turns with the phone, so portrait pictures fill the screen held upright.
- Stills play at the player's pace (6f, 12f, ½ s…) like any picture. Before, each still kept the length of its step in
  the clip, so stills taken every 120 frames stayed about 4 seconds whatever pace you chose. Tick **Keep the clip's
  timing** in Stills from this clip when you want the clip's own speed.
- Phone: dragging the playhead of a clip quickly could leave a blank screen. Fixed. If something else ever goes wrong,
  the phone app now shows the error and a Reload button instead of a blank page.
- Phone: **Save, collage or send to Mac** opens again. Since Weave was added it stopped the app every time.
- Windows: focal points are no longer lost when another program (Dropbox, a virus scanner) or the Aligner itself has the
  set's file open for a moment while you save or open the set.

## 0.7.0 (2026-12-19)

- Stills from a clip, on the Mac and on the phone: turn a clip's trim into separate pictures, one every few frames
  (6, 12, 24, 30 or any number) or a number spread evenly. **Replace with stills** does the whole trim in one go, in
  the clip's place; **Stills from this clip** lets you pick several stretches of frames and put each group in place,
  after the clip, at the start, middle or end, at any position, or spread across the set. Keep the clip or set it
  aside; Undo brings everything back.
- Each still keeps the clip's focal point, zoom, position, flips, framing and tags at its frame, and lasts as long as
  the step, so the stills play at the clip's pace. Montage plays the stills of one clip as one image thread.

## 0.6.4 (2026-12-11)

- The Aligner never writes over a file another tool made in a newer format. Such a set opens as "Read-only", and Help says
  what to do.
- Montage tags written as one line of text are read too.

## 0.6.3 (2026-12-11)

- Windows has the same features as the Mac: Explorer pickers that take several folders at once, the Recycle Bin, and
  Dropbox files that are still online-only are recognised.
- File names with accents and other special characters work on Windows.
- AutoArrange Color gives the same order on the Mac, on Windows and in the phone app.

## 0.6.2 (2026-12-11)

- When another tool changes a set's focal points while the set is open, both changes are kept.
- A set that changed at its source says "Source changed", and an old export says whether its order or its content differs.
- Paths are saved so that a set opens on the Mac and on Windows.
- Check setup shows the other tools, and lets you choose the Montage folder.

## 0.6.1 (2026-12-11)

- Fixed: AutoArrange Depth sorted far to near instead of near to far.
- Fixed: saving a set removed information another tool had added to it.
- Data videos from DepthSeg no longer show up as clips.

## 0.6.0 (2026-12-08)

- **Work in place:** export can replace a set's own files, numbered in order. The originals go to the Trash.

After 0.6.0, and part of 0.6.1:

- Tags beside the media and an Open in Montage button.
- A phone app for preparing photos and clips without a connection, and Add from phone.
- Neighbouring pictures beside, or above and below, the one you are working on.

## 0.5.1 (2026-12-06)

- Help in plain language with pictures, a tour, Check setup, and three help levels.

## 0.5.0 (2026-12-06)

- A working directory: your originals are never written to.
- **Place:** put a picture anywhere on a transparent canvas, as well as filling the frame.

## 0.4.0 (2026-12-06)

- Fixed: the wrong frame in videos with a changing frame rate.
- A new look, and a tool that corrects wrong file extensions.

## 0.3.0 and 0.3.1 (September and October 2026)

- Arrange slots for several orders of the same set.
- A Windows app, and Help inside the app.

## 0.2.0 (2026-09-22)

- Videos, with keyframes.
- Light and dark theme, and naming patterns for imports.

## 0.1.0 (September 2026)

- The first version: click a focal point on each photo and export them all aligned at one size.
