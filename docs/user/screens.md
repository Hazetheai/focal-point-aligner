# The screens

The numbers on each picture match the list under it. Click a picture to see it bigger.

## Sets (the start screen)

The list of everything you are working on.

![The start screen with three sets](img/opener.webp)

1. **Working directory**: where your exports and progress are saved. The folder button picks another one; the clock button gets you back to recent ones.
2. **Separate copies / Work in place**: where exports go. *Separate copies* never changes your folders. *Work in place* replaces the files in each folder instead (see [Work in place](#work-in-place) below).
3. **Add folders**: pick folders of photos or videos from anywhere. Each becomes a set. With *Separate copies* your originals are only read, never changed.
4. **Add from URLs**: download pictures from web links into a new set.
5. **A set**: one row per folder, with how many pictures it has (**Media**) and how many have a focal point (**Focal**). Click the row to open it.
6. **Status**: *New*, *In progress* or *Exported* (*Archived* when you work in place).
7. **Work through**: opens each unfinished set in turn, so you can do a big job without coming back here.
8. **Help**: this guide, the tour and the help level.

## Original

Where you **choose the focal point**: the spot in each picture that should line up.

![The Original tab with a focal point set](img/original.webp)

1. **Tabs**: Original, Preview and Arrange all show the same picture.
2. **The picture**: click the spot that matters. The white box shows what ends up in the frame; the dim part is cut away. Scroll to make the box bigger or smaller. **Enter** saves and goes to the next picture, **Space** skips one.
3. **Progress squares**: one per picture. Green has a focal point, amber is the one you are on. Click one to jump there; the numbers before them are pages of ten.
4. **Size**: the size of every exported picture, for example 16:9 or square.
5. **Framing**: *Fill* or *Place* (see [Fill or Place](framing.md)).
6. **Tags**: keywords for this file (press **T** to type one). They are saved in a small `montage.json` file in the picture's own folder, where [Montage](#play-and-montage) finds them too; that file is the only thing the app ever adds to your folders.
7. **Shortcuts**: the keys that work in this tab. Click one or press its key.
8. **Export**: writes the finished files.
9. **Done**: back to your sets. Your work is saved as you go.

The small pictures left and right are the previous and next ones; click them to go there.

### Neighbours

**Neighbours** in the bar (or the **N** key) chooses where the previous and next pictures sit: **beside** (left and right), **above & below**, or **off**. Use above & below when the pictures will be cut to move up or down. Drag the bars between the panes to make them bigger or smaller; drag one to the edge to close that pane, double-click it to reset. The picture always keeps its shape, and the focal point stays where you clicked.

## Preview

The **finished result** of the same picture, exactly as it will be exported.

![The Preview tab](img/preview.webp)

1. **Compare** (C) switches between what is saved and your new change; the tick next to it (**Commit**, Enter) saves the change.
2. **Flip** buttons turn the picture upside down or mirror it left to right.
3. **Zoom** out and in (the mouse wheel does the same).
4. **Overlay**: fades in the previous or next picture on top, to check that they line up.
5. **The result**: drag it to fine-tune where the focal point sits.

**Length** (the hourglass slider at the right, pictures only): how long this picture stays on screen when the sequence plays, in frames at 60 per second (*12f* = 0.2 s, *120f* = 2 s). Until you move it, the picture follows the pace chosen in **Play the sequence** (it reads *Pace ½ s*, dimmed). Click the value to put it back on the pace. In Arrange a picture with its own length shows it in the corner (for example *120f*). The length is saved with the set and goes along to Montage in `focal_points.json`.

**Neighbours** (N) works here too, with the *finished* previous and next frames placed right against this one, beside or above & below, at the same size. You see how the cut will move from one picture to the next. Drag the edge of the frame to give the neighbours more or less room; click a neighbour to go to it. Preview remembers its own choice (it starts off).

## Arrange

The **order** of the set. Exported files are numbered in this order.

![The Arrange tab with aligned thumbnails](img/arrange.webp)

1. **Original / Aligned view**: show the pictures as they are, or as they will be exported (here every balloon sits in the same place).
2. **Reverse** the order of the slot you are on, *OG* too. The button stays lit; press it again to put the order back.
3. **Slots**: *OG* is the original order; 1 to 6 remember other orders you made. Keys **0**–**6** switch between them.
4. **Sort for me**: by colour, by depth (near to far), by likeness to the selected picture, or by where faces are.
5. **A thumbnail**: drag to move it. Hold Cmd/Ctrl or Shift to pick several and move them together.
6. A small **▶** marks a video.

The trash button in the bar lists discarded pictures and brings them back.

### Play and Montage

Two buttons at the right of the Arrange toolbar show the order as a sequence:

- **Play the sequence** (film strip): flips through the aligned pictures full screen, in this order, again and again. Choose how long each one shows, from *6f* (a fast cut: 6 frames at 60 per second) to *2 s*; a picture with its own **Length** (set in Preview) keeps it. **Space** pauses, **← →** step one picture, **Esc** closes and stays on the picture shown. A picture without a focal point shows centred.
- **Open in Montage** (only when Montage is on this computer): opens Montage's *Cut it yourself* page in the browser, already filled in with this set and the slot you are on, ready to pick music. Montage is started if it is not running. It plays your exported files when they match this order; otherwise it crops the originals at your focal points itself (export first if you use *Place*). For a folder added from outside the working directory, Montage finds your order only once the set has been exported. The same button is in the export window once an export is finished.

## Export

**Export** (E) shows where the files go and how many of each kind, then writes them into `<working directory>/<set>_aligned`, numbered 0000, 0001, … in the Arrange order. Pictures without a focal point are left out, and their numbers are skipped.

The new files take the place of an earlier export when all of them are ready. If the export is stopped before that (the app quits, the disk is full), the earlier one stays as it was: export again. A set counts as *exported* only when every file is there. Exporting again needs room for the new files beside the old ones.

![The export window](img/export.webp)

*Landscape* and *Portrait* swap the output size's width and height for this export.

The switch at the top of the window chooses where this export goes. It starts at the choice made on the start screen, and you can change it here for this one export.

## Work in place

For tidying a folder you want to keep, like an archive. Choose **Work in place** on the start screen (the switch turns red). From then on, **Export** replaces the files in each set's own folder instead of making copies:

![Work in place on the start screen](img/opener-in-place.webp)

- every picture with a focal point is replaced by its aligned version, at the output size;
- every file is renamed with its place in your order in front of its name: `0000_beach.jpg`, `0001_harbour.jpg`, … so the order stays and you can still tell them apart;
- pictures without a focal point keep their pixels and are only renamed;
- the replaced originals and the pictures you discarded go to the **Trash** (Recycle Bin on Windows), so you can still get them back from there.

The export window says all of this before anything happens, in red, and shows the first new names:

![The export window when working in place](img/export-in-place.webp)

Afterwards the set shows *Archived*. When you open it again, the pictures are the aligned versions, so they start without focal points. Export it again and the files are renumbered in the new order (`0003_beach.jpg` becomes `0000_beach.jpg`; the numbers never pile up). Tags move with the files.

**If it is stopped halfway** (the app quits, the computer switches off), open the set again. If originals had already gone to the Trash, the app finishes the run; if not, the set is as it was before. A line at the bottom of the window says which. See [Troubleshooting](troubleshooting.md) if the set does not open.

Switch back to **Separate copies** at any time; nothing changes until you export.
