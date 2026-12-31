# Something not working?

Start with **Check setup** above: it tests what the app needs and tells you what to fix.

## The app will not open (Mac)

The app is not signed by Apple, so the first time macOS may say it *cannot be opened*. Close that message, open **System Settings** → **Privacy & Security**, scroll down and press **Open Anyway** next to the app's name. After that it opens normally.

If the window opens but the start screen stays empty, or macOS asks about one file after the other, close the app and paste this line into **Terminal**. It takes the "downloaded" mark off this one app. Then open it again.

`xattr -dr com.apple.quarantine "/Applications/Focal Point Aligner.app"`

The ready-made Mac app needs Apple silicon (M1 or newer) and macOS 15 or newer.

## Windows says "Windows protected your PC"

Click **More info** → **Run anyway**. This appears once because the app is not signed.

## "Cannot reach the app" / the start screen stays empty

The app runs a small helper program in the background. Close the app completely and open it again. If it keeps happening, run **Check setup** and send the result to whoever set the app up for you.

## Videos do not export, or will not show

Clips need a free program called **ffmpeg**. It does not come with the app; while it is missing, the bottom line of the start screen says so. Photos work without it.

- **Windows**: open **Terminal** (or **PowerShell**) from the Start menu, type `winget install Gyan.FFmpeg` and press Enter. Without winget: [ffmpeg's download page](https://ffmpeg.org/download.html) links to ready-made Windows builds. Take a *full* build (it can write HAP), unpack it and add its `bin` folder to the PATH.
- **Mac**: install [Homebrew](https://brew.sh), then run `brew install ffmpeg` in Terminal.

Then close the app and open it again. **Check setup** shows whether it is found.

## HEIC photos are left out

iPhone photos in the HEIC format need one extra Python package. **Check setup** shows whether it is there, on the line *iPhone photos (HEIC)*, with what installs it. In the ready-made Windows folder: close the app and double-click **Add HEIC photos.bat**, once and online. In the ready-made Mac app: paste the line that **Check setup** shows into **Terminal**, once and online, then close the app and open it again. `npm run dev` installs it by itself when you are online. Photos left out are offered again by **Add from phone…** afterwards.

## Add from phone does not find anything

- The phone folder must be an ordinary folder outside the working directory. The Photos library cannot be used.
- On a Mac, the first look in Downloads may ask for permission: choose **Allow**.
- Tick **Show added before**: perhaps it was added already.

## A set says its folder is missing

The folder was moved, renamed, or is on a drive that is not connected. Reconnect the drive, or remove the set (×) and add the folder again from its new place — your work is kept.

## Open in Montage is missing

The app looks for Montage in `~/Dev/montage` (on Windows also `C:\Dev\montage`). If it is somewhere else, open **Check setup** above and use **Choose…** on the Montage line to pick its folder (**Default** goes back to that folder, **Turn off** stops looking).

## A set says "Source changed"

The `focal_points.json` in the set's own folder was changed by another program (for example DepthSeg) after the set was added, and you had also changed some of the same pictures here. Open the set: the other program's changes are taken, and your own changes to those pictures are kept. A note says which ones.

## A set does not open after Work in place was stopped

The app finishes a stopped run by itself when you open the set. It leaves the set shut only when it cannot tell what is right, and the line at the bottom says why:

- **It was running on your other computer.** Open the set there.
- **Pictures are missing or have changed.** With Dropbox, wait until everything has arrived, then open the set again. Or put the pictures back.

If neither is possible, make an empty folder named `finish work in place` in the set's folder and open the set again. The run is finished with the pictures that are there. The app removes that folder.

## Tags are greyed out

The set's tag file cannot be read. With Dropbox, it is probably *online-only*: right-click it in Finder (on Windows: File Explorer) → **Make available offline**, then reopen the set.

If the message says the file is *version 1* (or another format), a newer program wrote it: the tags are shown, but this app does not change that file. Update the Focal Point Aligner, or tag in the program that wrote it.

## The set says "Read-only"

Its `focal_points.json` was written by a newer version of a program (another *major* version, such as 3.0). The app reads what it can, but does not save over that file, so your changes in this set are not kept. Update the Focal Point Aligner. (A file from a slightly newer version, such as 2.3, is fine: it is saved as 2.3 and nothing in it is lost.)

## A picture is the wrong way round

Pictures are shown the way the camera recorded them. Use the **Flip** buttons on Preview to mirror one.

## Depth or Faces is slow the first time

**Depth** and **Faces** each download a small model the first time you use them. After that it is quick.

## Still stuck?

Open the **Developer** tab of this window for technical details, or share the **Check setup** result.
