# Focal Point Aligner

**Beta.** Line up a folder of photos and video clips around the spot that matters in each one, then export them all at the same size.

You click one point per picture: a face, a window, the horizon. The app crops and scales every picture so that point lands in the same place. Good for image sequences, slideshows, projections and anything where pictures follow each other quickly.

![The Arrange screen: thirteen pictures of a balloon, the balloon in the middle of each](docs/user/img/arrange.webp)

## What it does

- **Focal points** on photos, and on clips with keyframes that follow a movement.
- **Fill** the frame, or **Place** the whole picture anywhere on a clear background.
- **Arrange** by hand, or sorted by colour, depth, likeness or faces.
- **Export** numbered JPEG, PNG, MP4 or HAP files. Your originals stay as they are, unless you switch on *Work in place*.
- **On an iPhone** too: [hazetheai.github.io/focal-point-aligner](https://hazetheai.github.io/focal-point-aligner/). It works offline. Nothing is uploaded: your pictures stay on the phone until you send the set to your computer.

## Get it

**Windows 10 or 11**
1. Download `FocalPointAligner-portable-v….zip` from [Releases](https://github.com/Hazetheai/focal-point-aligner/releases). If there is none yet, build the app ([how](docs/DEVELOPING.md)).
2. Unzip the whole folder to a place of your own, such as Documents, and double-click **Start.bat**. You don't need Python or anything else.
3. If Windows says *Windows protected your PC*, choose **More info**, then **Run anyway**. The app isn't signed.

**Mac**
For Macs with Apple silicon (M1 or newer) and macOS 15 or newer. On an older one you can [build the app yourself](docs/DEVELOPING.md).
1. Download `FocalPointAligner-mac-v….zip` from [Releases](https://github.com/Hazetheai/focal-point-aligner/releases). If there is none yet, build the app.
2. Unzip it, drag **Focal Point Aligner** into your **Applications** folder and open it. You don't need Python or anything else.
3. The first time, macOS says it could not verify the app, because it isn't registered with Apple. Choose **Done**, then open **System Settings** → **Privacy & Security**, scroll down and choose **Open Anyway**.

**For clips** you also need [ffmpeg](https://ffmpeg.org/download.html), which is free and doesn't come with the app. Photos work without it.
- Windows: type `winget install Gyan.FFmpeg` in Terminal.
- Mac: type `brew install ffmpeg` in Terminal, with [Homebrew](https://brew.sh).

Then open the app again. While ffmpeg is missing, the start screen says so.

## First steps

1. Choose an empty folder as **working directory**. Everything you make goes there.
2. **Add folders**. In the download, `Samples/Balloons` has made-up pictures to try.
3. Open the set. Click the focal point in each picture and press **Enter** for the next one.
4. Look at **Preview**, put the pictures in order in **Arrange**, and press **E** to export.

**Help** in the app explains every screen, and **Take the tour** walks you through it. The same pages are in [docs/user](docs/user/README.md).

## Good to know

- This is a beta (0.x). Keep copies of pictures you can't replace, above all before you use *Work in place*.
- Depth and faces sorting download a small model the first time. After that they work offline.
- There is no promise of support. You can write an [issue](https://github.com/Hazetheai/focal-point-aligner/issues); it may take a while, or stay unanswered.
- What changed in each version: [CHANGELOG.md](CHANGELOG.md).

## Licence

[MIT](LICENSE), © 2026 Auratyk. You may use and change it, also in paid work, if you keep the licence text with it. Parts made by others have their own licences: [THIRD_PARTY.md](THIRD_PARTY.md).

Building or changing the app: [docs/DEVELOPING.md](docs/DEVELOPING.md).
