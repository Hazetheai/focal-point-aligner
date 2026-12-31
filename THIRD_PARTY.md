# Parts made by others

Focal Point Aligner itself is under the [MIT licence](LICENSE). It is built with the parts below, which keep their own licences. Each was checked at its source on 30 December 2026.

## In the app

| Part | What for | Licence | Source |
|---|---|---|---|
| React, React DOM | the pages | MIT | [facebook/react](https://github.com/facebook/react) |
| dnd kit | dragging in Arrange | MIT | [clauderic/dnd-kit](https://github.com/clauderic/dnd-kit) |
| marked | the Help pages | MIT | [markedjs/marked](https://github.com/markedjs/marked) |
| Mediabunny | clips in the phone app | MPL-2.0, used unchanged | [Vanilagy/mediabunny](https://github.com/Vanilagy/mediabunny) |
| Tauri and its dialog, fs and shell plugins | the desktop window | MIT or Apache-2.0 | [tauri-apps/tauri](https://github.com/tauri-apps/tauri), [plugins-workspace](https://github.com/tauri-apps/plugins-workspace) |
| Serde, serde_json | the desktop window | MIT or Apache-2.0 | [serde-rs](https://github.com/serde-rs) |

Tauri brings about 250 smaller Rust parts. Nearly all are MIT, Apache-2.0, BSD, Zlib or Unicode-3.0. Five are MPL-2.0 and used unchanged: `cssparser`, `cssparser-macros`, `dtoa-short`, `selectors` and `option-ext` (source on [crates.io](https://crates.io)). `python scripts/license_texts.py <file>` writes the licence texts of all web and Rust parts into one file. The Windows zip and the Mac download have it as `THIRD_PARTY_LICENSES.txt`.

## Python packages (`requirements.txt`)

| Part | What for | Licence | Source |
|---|---|---|---|
| OpenCV (`opencv-python`) | reading and resizing pictures | Apache-2.0; the packaging is MIT | [opencv/opencv](https://github.com/opencv/opencv), [opencv-python](https://github.com/opencv/opencv-python) |
| NumPy | calculating | BSD-3-Clause | [numpy/numpy](https://github.com/numpy/numpy) |
| Pillow | picture files | MIT-CMU | [python-pillow/Pillow](https://github.com/python-pillow/Pillow) |
| FastAPI | the engine | MIT | [fastapi/fastapi](https://github.com/fastapi/fastapi) |
| Uvicorn | the engine | BSD-3-Clause | [Kludex/uvicorn](https://github.com/Kludex/uvicorn) |
| python-multipart | the engine | Apache-2.0 | [Kludex/python-multipart](https://github.com/Kludex/python-multipart) |
| HTTPX | Add from URLs, models | BSD-3-Clause | [encode/httpx](https://github.com/encode/httpx) |
| ONNX Runtime | depth sorting | MIT | [microsoft/onnxruntime](https://github.com/microsoft/onnxruntime) |
| Send2Trash | the Trash / Recycle Bin | BSD-3-Clause | [arsenetar/send2trash](https://github.com/arsenetar/send2trash) |
| pillow-heif | iPhone photos (HEIC) | BSD-3-Clause; **its ready-made packages are GPLv2** | [bigcat88/pillow_heif](https://github.com/bigcat88/pillow_heif) |

- These bring smaller packages with them, under MIT, BSD, Apache-2.0, PSF-2.0 or, for `certifi`, MPL-2.0.
- The ready-made OpenCV package contains parts of FFmpeg under the LGPL-2.1 as a separate file. Its `LICENSE-3RD-PARTY.txt` says more. On the Mac that is so from OpenCV 5.1.0.95 on, which needs macOS 15: the packages before it contain x264 and x265 (GPLv2), and the Mac download is never made with those.
- The ready-made pillow-heif packages contain x265 (GPLv2), libheif and libde265 (LGPLv3). That is why the ready-made downloads come without pillow-heif. On Windows, **Add HEIC photos.bat** in the folder gets it from pypi.org; on the Mac, `add-heic.sh` inside the app does (**Check setup** shows the line to paste into Terminal).

## Only in the ready-made downloads

| Part | Licence | Source |
|---|---|---|
| Python (Windows) | PSF-2.0; the parts inside it are listed in `python\LICENSE.txt` | [python.org](https://docs.python.org/3/license.html) |
| Python (Mac) | PSF-2.0, in `python/lib/python3.13/LICENSE.txt`; the parts inside it (OpenSSL, SQLite, Tcl/Tk and others) in `LICENSE-PARTS.txt` beside it | [python-build-standalone](https://github.com/astral-sh/python-build-standalone) |

Each Python package there has its licence text in `site-packages`, in `<name>.dist-info`; ONNX Runtime has it in `onnxruntime`. `site-packages` is in `python\Lib` on Windows and in `python/lib/python3.13` on the Mac. There, `python` is inside the app: right-click it, **Show Package Contents**, then `Contents/Resources/app`.

## Not included; you or the app get them

| Part | What for | Licence | Source |
|---|---|---|---|
| FFmpeg | clips; you install it yourself | LGPL-2.1 or later, or GPL, depending on the build | [ffmpeg.org](https://ffmpeg.org/legal.html) |
| Depth Anything V2 Small | depth sorting; downloaded on first use | Apache-2.0 | [the ONNX version](https://huggingface.co/onnx-community/depth-anything-v2-small), [the original](https://huggingface.co/depth-anything/Depth-Anything-V2-Small) |
| YuNet | faces sorting; downloaded on first use | MIT | [opencv_zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) |

The pictures in the Help pages and in `Samples` are drawn by `scripts/make_help_demo.py`.
