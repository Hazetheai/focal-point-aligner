# Folders & downloads

## The working directory

One folder holds **everything you make**: finished exports, your focal points, tags and some temporary files. Your original folders are only read, never changed — even when you discard, duplicate or rename things in the app. The one exception is tags: they are saved in a `montage.json` file beside the pictures, so Montage finds them.

The one exception is **Work in place** (the red switch on the start screen): then export replaces the files in each set's own folder on purpose, numbered in your order, with the originals sent to the Trash. See [The screens → Work in place](screens.md#work-in-place).

Inside it you will find:

- `<set>_aligned` — the finished files of each set
- `.fpa` — your progress (hidden on most computers; leave it alone)
- any folders of downloaded pictures

## Sets

Each folder of pictures is a **set**.

- **Add folders** picks folders from anywhere. They stay where they are; a link icon shows they live elsewhere.
- A folder with only subfolders adds each subfolder as its own set. Tick **Subfolders as sets** to do that even when the folder has pictures of its own.
- Drag folders onto the window to add them (desktop app).
- The **×** on a row removes the set from the list. Its exports and progress stay in the working directory, so adding it again picks up where you left off.
- Work done earlier with an older version of the app is picked up automatically.

## Add from URLs (downloading)

Paste web links to pictures (one per line), or pick a `.txt` file of links, or a folder of such files. Each list is downloaded into a new set in the working directory.

![The Add from URLs window with Folder naming open](img/add-from-urls.webp)

1. Paste links here, one per line (or pick a `.txt` file or a folder of them below).
2. **Folder naming**: click the row to open it. It shows an example of the name your new set will get.

**Folder naming** controls how list files are named and how the new folders are called. The default turns `image_urls--cats.txt` into a set called `cats`. The buttons add a number (`{n}`, `{nn}`) or the whole file name (`{stem}`) to the folder name.

Downloaded files get the right file type for what they really are, even when the link says otherwise.

## From the phone app

Pictures framed in the phone app come to the computer as one `.zip` file: on the phone, use **Send to Mac** (AirDrop puts it in your Downloads folder).

- Press **Add from phone…** on the start screen and pick that `.zip`. In the desktop app you can also drag the `.zip` onto the window.
- It becomes a new set in the working directory, named after the set on the phone (a number is added when that name is taken).
- Your focal points, framing, order, saved arrangements and tags come along, so you can carry on where you left off on the phone.
- The `.zip` itself is not changed or removed; delete it from Downloads when you no longer need it.
- Only pictures, clips and the phone's own settings are taken from it. Anything else is skipped, and the bottom line of the screen says what was skipped.

## Tools

- **Merge sets…** copies several sets into one new set (file names get the set's name in front). Nothing is deleted.
- **Fix extensions…** fixes files whose type does not match their name (for example a JPEG called `.webp`). It shows the list first and keeps all your work on those files. Normally it only touches sets inside the working directory; when you work in place it fixes every set.
