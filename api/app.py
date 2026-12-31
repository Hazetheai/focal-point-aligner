"""FastAPI wrapper around FocalPointAlignerCore and batch.py."""

from __future__ import annotations

import json
import os
import platform
import re
import shlex
import shutil
import struct
import subprocess
import sys
import threading
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Optional
from urllib.parse import unquote

import cv2
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

import montage_home
import montage_link
import phone_import
import provenance
import tags as montage_tags
from aligner_core import (
    DEFAULT_MAX_ZOOM,
    FocalPointAlignerCore,
    StillsError,
    ffmpeg_help,
    is_video_path,
    iter_video_frames,
    missing_video_tools,
    video_frame_times,
)
from batch import (
    BatchManager,
    fix_media_extensions,
    fix_media_extensions_tree,
    folder_is_aligned,
    merge_folders,
    move_aligned_outputs,
)

from focal_merge import read_when_free, replace_when_free, respell, same_path, spelled_as
from project import Project  # noqa: E402
from api import win_dialogs

# ONNX Runtime (Check setup and sorting load it) reports its use to Microsoft on the Mac unless told not to first.
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")

ROOT = Path(__file__).resolve().parent.parent
# FPA_DATA: where the ready-made Mac app writes, since nothing may change inside it (src-tauri/src/lib.rs).
DATA = Path(os.environ["FPA_DATA"]) if os.environ.get("FPA_DATA") else ROOT
# FPA_PREFS points a second copy (tests, previews) at its own prefs file.
PREFS_PATH = Path(os.environ["FPA_PREFS"]) if os.environ.get("FPA_PREFS") else DATA / "config.json"

# The ready-made downloads come without the HEIC reader; these get it.
HEIC_BAT = "Add HEIC photos.bat"     # in the portable Windows folder
HEIC_SH = "add-heic.sh"              # inside the Mac app; it installs into DATA / "packages"
if DATA != ROOT:
    sys.path.append(str(DATA / "packages"))

_session: Optional[FocalPointAlignerCore] = None
_batch: Optional[BatchManager] = None
_batch_seen: set[str] = set()
_project: Optional[Project] = None
_project_seen: set[str] = set()
RECENT_LIMIT = 8


def _core() -> FocalPointAlignerCore:
    if _session is None:
        raise HTTPException(status_code=409, detail="No session. POST /session first.")
    return _session


_prefs_lock = threading.Lock()   # requests run side by side


def load_prefs() -> dict:
    try:
        data = json.loads(read_when_free(PREFS_PATH).decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_prefs(data: dict) -> dict:
    with _prefs_lock:
        merged = load_prefs()
        merged.update({k: v for k, v in data.items() if v is not None})
        tmp = PREFS_PATH.with_name(f".{PREFS_PATH.name}.tmp{os.getpid()}")   # never seen half written
        tmp.write_text(json.dumps(merged, indent=2), encoding="utf-8")
        replace_when_free(tmp, PREFS_PATH)
        return merged


# The app's own pages: the dev server and this engine (any port), and the desktop window
# (tauri://localhost on macOS, http(s)://tauri.localhost on Windows).
_OWN_ORIGIN = re.compile(r"(https?://(localhost|127\.0\.0\.1|\[::1\]|tauri\.localhost)(:\d+)?|tauri://localhost)")
_OWN_HOST = re.compile(r"(localhost|127\.0\.0\.1|\[::1\]|tauri\.localhost|testserver)(:\d+)?")   # testserver: the tests


class OwnPagesOnly:
    """Refuse requests a web page from elsewhere makes. The engine reads, moves and trashes files, and any
    site open in a browser can send requests to 127.0.0.1: those carry its Origin, or (a site whose
    name was pointed at this computer) its Host. A picture, script, frame or link on a page carries no Origin, only
    Sec-Fetch-Site: cross-site. The desktop window is another site as well, so its pictures ask with crossOrigin,
    which sends the Origin. Programs that are not browsers send none of these and are let in. For browsers
    without Sec-Fetch-Site, Cross-Origin-Resource-Policy keeps the answer from the page."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            headers = {k: v.decode("latin-1") for k, v in scope["headers"] if k in (b"origin", b"host", b"sec-fetch-site")}
            origin, host = headers.get(b"origin"), headers.get(b"host")
            foreign = not _OWN_ORIGIN.fullmatch(origin) if origin is not None else (
                headers.get(b"sec-fetch-site") == "cross-site")
            if foreign or (host and not _OWN_HOST.fullmatch(host)):
                await JSONResponse({"detail": "Only the app's own pages may use this engine"}, 403,
                                   {"Cross-Origin-Resource-Policy": "same-origin"})(scope, receive, send)
                return

        async def answer(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), (b"cross-origin-resource-policy", b"same-origin")]
            await send(message)

        await self.app(scope, receive, answer)


class SameSet:
    """Refuse a change made on a page that shows another set than the open one (``X-Set``, the set's folder):
    a second window opened that one, and the change would land on its pictures."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and _session is not None:
            shown = next((v for k, v in scope["headers"] if k == b"x-set"), None)
            if shown is not None and unquote(shown.decode("latin-1")) != str(_session.input_folder.resolve()):
                await JSONResponse({"detail": f"Not saved: {_session.input_folder.name} was opened in another window, "
                                              "and only one set can be open. Go back to your sets and open this one "
                                              "again"}, 409)(scope, receive, send)
                return
        await self.app(scope, receive, send)


app = FastAPI(title="Focal Point Aligner API")
app.add_middleware(SameSet)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=_OWN_ORIGIN.pattern,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(OwnPagesOnly)


def _applescript_text(text: str) -> str:
    return '"' + str(text).replace("\\", "").replace('"', "") + '"'


class SessionCreate(BaseModel):
    input_folder: str
    output_folder: Optional[str] = None
    target_width: int = 2560
    target_height: int = 1440
    max_zoom: float = DEFAULT_MAX_ZOOM


class TagsBody(BaseModel):
    files: list[str]
    add: list[str] = []
    remove: list[str] = []


class FocalBody(BaseModel):
    x: float
    y: float
    auto_center: bool = False
    index: Optional[int] = None
    crop_scale: Optional[float] = None
    flip_h: Optional[bool] = None
    flip_v: Optional[bool] = None
    keyframe_frame: Optional[int] = None
    framing: Optional[str] = None          # "fill" | "place"
    place_x: Optional[float] = None
    place_y: Optional[float] = None
    trim: Optional[list[float]] = None
    clear_trim: bool = False


class FramingDefaultBody(BaseModel):
    default_framing: str


class FramingBody(BaseModel):
    index: Optional[int] = None
    framing: Optional[str] = None          # "fill" | "place"
    place_x: Optional[float] = None
    place_y: Optional[float] = None
    trim: Optional[list[float]] = None      # [x, y, w, h] in oriented source px
    clear_trim: bool = False
    hold_frames: Optional[int] = None       # frames this still holds in a sequence (60 fps)
    clear_hold: bool = False


class NavigateBody(BaseModel):
    index: Optional[int] = None
    direction: Optional[int] = None
    wrap: bool = False


class OrderBody(BaseModel):
    names: Optional[list[str]] = None   # the pictures in their new order
    order: Optional[list[int]] = None   # older callers: new position -> position now


class ExportBody(BaseModel):
    output_folder: Optional[str] = None
    orientation: str = "landscape"
    cleanup: bool = True
    # "copy" (write output_folder) or "in_place" (replace the media in their folder);
    # default: the session's export_mode (the working directory's mode).
    mode: Optional[str] = None


class ModeBody(BaseModel):
    mode: str


class MergeBody(BaseModel):
    sources: list[str]
    dest: str
    use_aligned: bool = True
    delete_sources: bool = False


class FixExtensionsBody(BaseModel):
    folder: str
    tree: bool = False
    dry_run: bool = False


class BatchRootBody(BaseModel):
    root: str


class FolderDialogBody(BaseModel):
    title: Optional[str] = "Select folder"
    multiple: bool = False


class FileDialogBody(BaseModel):
    title: Optional[str] = "Select file"
    types: Optional[list[str]] = None  # e.g. ["txt"], ["zip"]
    label: Optional[str] = None  # filter name on Windows, e.g. "Zip archive"


class TargetBody(BaseModel):
    target_width: int
    target_height: int


class ImportDownloadBody(BaseModel):
    dest: str
    name: Optional[str] = None
    urls: Optional[list[str]] = None
    url_file: Optional[str] = None
    url_folder: Optional[str] = None
    name_pattern: Optional[str] = None
    folder_template: Optional[str] = None
    force: bool = False


class ArrangeAutoBody(BaseModel):
    mode: str  # color | depth | lead | faces
    slot: Optional[str] = None
    near_to_far: bool = True
    lead_index: Optional[int] = None
    axis: str = "x"
    roi: Optional[list[float]] = None


class ArrangeSlotBody(BaseModel):
    slot: str
    order_names: Optional[list[str]] = None


class ArrangeRecallBody(BaseModel):
    slot: str


class ArrangeLeaveBody(BaseModel):
    commit: bool = True


class ArrangeClearBody(BaseModel):
    slot: Optional[str] = None


class VideoRangeBody(BaseModel):
    index: Optional[int] = None
    in_frame: Optional[int] = None
    out_frame: Optional[int] = None
    work_frame: Optional[int] = None


class VideoSplitBody(BaseModel):
    index: Optional[int] = None
    at_frame: int


class StillsBody(BaseModel):
    index: Optional[int] = None
    sections: list[dict]
    keep_clip: bool = True
    clip_timing: bool = False   # stills hold the clip's own timing instead of the player's pace


class StillsUndoBody(BaseModel):
    token: str


class VideoKeyframeBody(BaseModel):
    index: Optional[int] = None
    frame: int
    focal_x: Optional[float] = None
    focal_y: Optional[float] = None
    crop_scale: Optional[float] = None
    ease: Optional[str] = None
    place_x: Optional[float] = None
    place_y: Optional[float] = None


class VideoKeyframeMoveBody(BaseModel):
    index: Optional[int] = None
    from_frame: int
    to_frame: int


class VideoKeyframeEaseBody(BaseModel):
    index: Optional[int] = None
    frame: int
    ease: str


class VideoKeyframeDeleteBody(BaseModel):
    index: Optional[int] = None
    frame: int


def pick_folder_dialog(title: str = "Select folder") -> Optional[str]:
    """Open a native folder-only picker. Returns an absolute path, or None if cancelled."""
    system = platform.system()
    try:
        if system == "Darwin":
            script = (
                f'POSIX path of (choose folder with prompt {_applescript_text(title)})'
            )
            proc = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                return None
            path = proc.stdout.strip().rstrip("/")
            return path or None
        if system == "Windows":
            picked = win_dialogs.pick_folders(title, multiple=False)
            return picked[0] if picked else None
        zenity = shutil.which("zenity")
        kdialog = shutil.which("kdialog")
        if zenity:
            proc = subprocess.run(
                [zenity, "--file-selection", "--directory", f"--title={title}"],
                capture_output=True,
                text=True,
                check=False,
            )
            path = (proc.stdout or "").strip()
            return path or None
        if kdialog:
            proc = subprocess.run(
                [kdialog, "--getexistingdirectory", ".", title],
                capture_output=True,
                text=True,
                check=False,
            )
            path = (proc.stdout or "").strip()
            return path or None
    except (OSError, subprocess.SubprocessError):
        return None
    return None


def pick_folders_dialog(title: str = "Select folders") -> list[str]:
    """Native multi-folder picker (macOS, Windows Explorer picker, zenity); else a single pick."""
    system = platform.system()
    try:
        if system == "Darwin":
            script = "\n".join([
                f'set fs to (choose folder with prompt {_applescript_text(title)} with multiple selections allowed)',
                'set out to ""',
                "repeat with f in fs",
                "set out to out & POSIX path of f & linefeed",
                "end repeat",
                "return out",
            ])
            proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                return []
            return [line.rstrip("/") for line in proc.stdout.splitlines() if line.strip()]
        if system == "Windows":
            return win_dialogs.pick_folders(title, multiple=True)
        zenity = shutil.which("zenity")
        if zenity:
            proc = subprocess.run(
                [zenity, "--file-selection", "--directory", "--multiple", "--separator=\n", f"--title={title}"],
                capture_output=True, text=True, check=False,
            )
            return [line for line in (proc.stdout or "").splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError):
        return []
    one = pick_folder_dialog(title)
    return [one] if one else []


def pick_file_dialog(
    title: str = "Select file", types: Optional[list[str]] = None, label: Optional[str] = None,
) -> Optional[str]:
    system = platform.system()
    try:
        if system == "Darwin":
            if types:
                type_list = ", ".join(_applescript_text(t) for t in types)
                type_clause = f" of type {{{type_list}}}"
            else:
                type_clause = ""
            script = (
                f'POSIX path of (choose file with prompt {_applescript_text(title)}{type_clause})'
            )
            proc = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                return None
            return proc.stdout.strip() or None
        if system == "Windows":
            return win_dialogs.pick_file(title, types, label)
        zenity = shutil.which("zenity")
        if zenity:
            cmd = [zenity, "--file-selection", f"--title={title}"]
            if types:
                cmd.append(f"--file-filter=*.{' *.'.join(types)}")
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            path = (proc.stdout or "").strip()
            return path or None
    except (OSError, subprocess.SubprocessError):
        return None
    return None


@app.get("/health")
def health():
    # pid + root let the desktop shell recognise (and replace) an engine left over from an
    # earlier run of this same checkout instead of silently talking to old code. parent: the desktop
    # app that started this engine; its page works with no other (web/src/api.js).
    parent = os.environ.get("FPA_PARENT_PID", "").strip()
    return {
        "ok": True,
        "has_session": _session is not None,
        "version": _app_version(),
        "pid": os.getpid(),
        "root": str(ROOT.resolve()),
        "parent": int(parent) if parent.isdigit() else None,
        # Clips need ffmpeg, which does not come with the app: the start screen says when it is missing.
        "missing_video_tools": missing_video_tools(),
    }


def _app_version() -> str:
    return provenance.app_version()


@app.get("/diagnostics")
def diagnostics():
    """Setup check for Help → Troubleshooting: what the app needs, in plain words.

    Each check: {id, label, status: ok|warn|error, detail, fix}. Never raises.
    """
    import importlib

    checks = []

    def add(cid, label, status, detail="", fix=""):
        checks.append({"id": cid, "label": label, "status": status, "detail": detail, "fix": fix})

    add("engine", "App engine", "ok",
        f"Running · Python {platform.python_version()} · {platform.system()} {platform.machine()}")

    packages = [
        ("cv2", "Picture decoding (OpenCV)", True, ""),
        ("numpy", "Number crunching (NumPy)", True, ""),
        ("PIL", "Image files (Pillow)", True, ""),
        ("onnxruntime", "Depth and face sorting (ONNX Runtime)", False,
         "Only needed for Depth sorting in Arrange."),
    ]
    for mod, label, required, note in packages:
        try:
            m = importlib.import_module(mod)
            add(mod, label, "ok", f"Version {getattr(m, '__version__', '?')}")
        except Exception as e:  # noqa: BLE001
            add(mod, label, "error" if required else "warn", f"Not available ({e.__class__.__name__}). {note}".strip(),
                "Download the app again and replace this one." if DATA != ROOT
                else f"Reinstall the app's Python packages: {sys.executable} -m pip install -r requirements.txt")

    heic = phone_import.heic_available()
    add("heic", "iPhone photos (HEIC)", "ok" if heic else "warn",
        "Converted to JPEG when added from the phone" if heic
        else "Not available. HEIC photos are left out of Add from phone; JPEG photos and clips still work.",
        "" if heic else "Close the app and run \"Add HEIC photos.bat\" in its folder." if (ROOT / HEIC_BAT).is_file()
        else f"Paste this into Terminal, press Enter, then close the app and open it again:  sh {shlex.quote(str(ROOT / HEIC_SH))}"
        if (ROOT / HEIC_SH).is_file()
        else f"Install the app's Python packages: {sys.executable} -m pip install -r requirements.txt")

    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    install_ffmpeg = ffmpeg_help()
    if not ffmpeg:
        add("ffmpeg", "Video tools (ffmpeg)", "error",
            "Not found. Videos cannot be shown accurately or exported.", install_ffmpeg)
    else:
        version = ""
        encoders = ""
        try:
            out = subprocess.run([ffmpeg, "-hide_banner", "-version"], capture_output=True, encoding="utf-8", errors="replace", timeout=10)
            version = (out.stdout.splitlines() or [""])[0].split(" Copyright")[0]
            enc = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, encoding="utf-8", errors="replace", timeout=10)
            encoders = enc.stdout
        except (OSError, subprocess.SubprocessError) as e:
            version = f"Found at {ffmpeg} but it did not run ({e.__class__.__name__})"
        add("ffmpeg", "Video tools (ffmpeg)", "ok" if encoders else "warn", version or ffmpeg,
            "" if encoders else install_ffmpeg)
        if encoders:
            add("libx264", "MP4 video export (H.264)", "ok" if " libx264 " in encoders else "error",
                "Available" if " libx264 " in encoders else "This ffmpeg cannot write H.264 MP4.",
                "" if " libx264 " in encoders else f"Install a full ffmpeg build. {install_ffmpeg}")
            has_hap = " hap " in encoders
            add("hap", "Transparent video export (HAP Alpha)", "ok" if has_hap else "warn",
                "Available" if has_hap else "This ffmpeg cannot write HAP, so Place videos will not export.",
                "" if has_hap else f"Install an ffmpeg build with the HAP encoder. {install_ffmpeg}")
    if not ffprobe:
        add("ffprobe", "Video frame index (ffprobe)", "warn" if ffmpeg else "error",
            "Not found. Frames of phone videos may be off by a few.", install_ffmpeg)
    else:
        add("ffprobe", "Video frame index (ffprobe)", "ok", ffprobe)

    try:
        from arrange_auto import MODEL_CACHE
        models = sorted(f.name for f in MODEL_CACHE.glob("*.onnx")) if MODEL_CACHE.is_dir() else []
        add("models", "Sorting models", "ok" if models else "warn",
            ", ".join(models) if models else "Not downloaded yet; Depth and Faces download them on first use.")
    except Exception as e:  # noqa: BLE001
        add("models", "Sorting models", "warn", str(e))

    prefs = load_prefs()
    wd = prefs.get("workdir")
    if not wd:
        add("workdir", "Working directory", "warn", "None chosen yet.", "Choose one on the start screen.")
    else:
        path = Path(wd)
        if not path.is_dir():
            add("workdir", "Working directory", "error", f"Missing: {wd}",
                "Reconnect the drive, or choose another working directory.")
        elif not os.access(path, os.W_OK):
            add("workdir", "Working directory", "error", f"Cannot write to {wd}",
                "Choose a folder you can write to.")
        else:
            add("workdir", "Working directory", "ok", wd)

    try:
        home = montage_home.home(prefs)
        root = montage_link.montage_root(prefs)
        if root is not None:
            add("montage_home", "Montage", "ok", str(root))
        else:
            add("montage_home", "Montage", "ok",
                "Not found (optional)" + (f": nothing at {home}" if home else ": turned off"),
                f"Open in Montage appears once Montage is in {montage_home.default_home()}, "
                "or choose its folder here (Choose…).")
    except Exception as e:  # noqa: BLE001
        add("montage_home", "Montage", "warn", str(e))
    montage_info = {
        "home": None,
        "pref": prefs.get(montage_home.HOME_PREF),
        "env": os.environ.get(montage_home.HOME_ENV),
        "default": str(montage_home.default_home()),
    }
    try:
        h = montage_home.home(prefs)
        montage_info["home"] = str(h) if h is not None else None
    except Exception:  # noqa: BLE001
        pass

    try:
        index = montage_tags.library_index_path(prefs)
        if index is None:
            add("montage", "Montage tag suggestions", "ok", "Turned off")
        elif index.is_file():
            add("montage", "Montage tag suggestions", "ok", str(index))
        else:
            add("montage", "Montage tag suggestions", "warn",
                f"Library index not found ({index}). Tags still work, without library suggestions.")
    except Exception as e:  # noqa: BLE001
        add("montage", "Montage tag suggestions", "warn", str(e))

    registry = provenance.registry_status()
    if not registry["found"]:
        add("registry", "Tools' registry", "ok", registry["summary"],
            "Optional: shared through Dropbox (_software/interop/registry).")
    else:
        add("registry", "Tools' registry", "warn" if registry["flags"] else "ok", registry["summary"])

    worst = "error" if any(c["status"] == "error" for c in checks) else (
        "warn" if any(c["status"] == "warn" for c in checks) else "ok")
    return {
        "version": _app_version(),
        "status": worst,
        "checks": checks,
        "registry": registry,
        "montage": montage_info,
        "report": "\n".join(
            [f"Focal Point Aligner {_app_version()} · {platform.platform()}"]
            + [f"[{c['status']}] {c['label']}: {c['detail']}" for c in checks]
            + [f"  [{f['level']}] {f['text']}" for f in registry["flags"]]
        ),
    }


@app.get("/prefs")
def get_prefs():
    return load_prefs()


@app.post("/prefs")
def post_prefs(body: dict):
    return save_prefs(body)


@app.post("/dialog/folder")
def dialog_folder(body: Optional[FolderDialogBody] = None):
    """Native OS folder picker. Folder-only — never files."""
    title = (body.title if body else None) or "Select folder"
    if body is not None and body.multiple:
        paths = [str(Path(p).expanduser().resolve()) for p in pick_folders_dialog(title)]
        paths = [p for p in paths if Path(p).is_dir()]
        return {"path": paths[0] if paths else None, "paths": paths, "cancelled": not paths}
    path = pick_folder_dialog(title)
    if not path:
        return {"path": None, "cancelled": True}
    resolved = Path(path).expanduser().resolve()
    if not resolved.is_dir():
        raise HTTPException(400, f"Not a directory: {resolved}")
    return {"path": str(resolved), "cancelled": False}


@app.post("/dialog/file")
def dialog_file(body: Optional[FileDialogBody] = None):
    title = (body.title if body else None) or "Select file"
    types = body.types if body else None
    path = pick_file_dialog(title, types, body.label if body else None)
    if not path:
        return {"path": None, "cancelled": True}
    resolved = Path(path).expanduser().resolve()
    if not resolved.is_file():
        raise HTTPException(400, f"Not a file: {resolved}")
    return {"path": str(resolved), "cancelled": False}


@app.post("/session")
def create_session(body: SessionCreate):
    global _session
    input_folder = Path(body.input_folder).expanduser().resolve()
    if not input_folder.is_dir():
        raise HTTPException(400, f"Not a directory: {input_folder}")
    config = {
        "input_folder": str(input_folder),
        "target_width": body.target_width,
        "target_height": body.target_height,
        "max_zoom": body.max_zoom,
    }
    if body.output_folder:
        config["output_folder"] = str(Path(body.output_folder).expanduser().resolve())
    try:
        _session = FocalPointAlignerCore(config)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    save_prefs({
        "last_input_dir": str(input_folder),
        "last_output_dir": str(_session.output_folder),
        "target_width": body.target_width,
        "target_height": body.target_height,
        "max_zoom": body.max_zoom,
    })
    try:
        _session.ensure_thumbnails()
    except Exception:
        pass
    return _session.session_snapshot()


@app.get("/session")
def get_session():
    return _core().session_snapshot()


@app.delete("/session")
def close_session():
    global _session
    _session = None
    return {"ok": True}


@app.post("/session/target")
def set_session_target(body: TargetBody):
    core = _core()
    if body.target_width < 1 or body.target_height < 1:
        raise HTTPException(400, "target_width/height must be >= 1")
    core.set_target_size(body.target_width, body.target_height)
    save_prefs({
        "target_width": body.target_width,
        "target_height": body.target_height,
    })
    return core.session_snapshot()


@app.post("/import/download")
def import_download(body: ImportDownloadBody):
    """SSE stream of download progress, final event has complete=True and report fields."""
    import threading
    from queue import Queue

    from import_download import download_from_sources, parse_pasted_urls

    dest = Path(body.dest).expanduser().resolve()
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        raise HTTPException(400, f"Cannot create dest: {e}") from e
    urls = body.urls
    if urls is None and not body.url_file and not body.url_folder:
        raise HTTPException(400, "Provide urls, url_file, or url_folder")
    if isinstance(urls, list) and len(urls) == 1 and "\n" in urls[0]:
        urls = parse_pasted_urls(urls[0])

    q: Queue = Queue()

    def worker():
        try:
            def on_progress(ev):
                q.put(("progress", ev))

            report = download_from_sources(
                str(dest),
                name=body.name,
                urls=urls,
                url_file=body.url_file,
                url_folder=body.url_folder,
                name_pattern=body.name_pattern,
                folder_template=body.folder_template,
                force=body.force,
                progress=on_progress,
            )
            prefs_update = {"last_batch_root_dir": report["root"], "mode": "batch"}
            if body.name_pattern:
                prefs_update["import_name_pattern"] = body.name_pattern
            if body.folder_template:
                prefs_update["import_folder_template"] = body.folder_template
            save_prefs(prefs_update)
            q.put(("done", report))
        except Exception as e:
            q.put(("error", str(e)))

    threading.Thread(target=worker, daemon=True).start()

    def events():
        yield f"data: {json.dumps({'phase': 'start', 'dest': str(dest)})}\n\n"
        while True:
            kind, payload = q.get()
            if kind == "progress":
                yield f"data: {json.dumps({'phase': 'download', **payload})}\n\n"
            elif kind == "done":
                yield f"data: {json.dumps({**payload, 'phase': 'complete', 'complete': True})}\n\n"
                break
            elif kind == "error":
                yield f"data: {json.dumps({'phase': 'error', 'error': payload, 'complete': True})}\n\n"
                break

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/arrange/auto")
def arrange_auto(body: ArrangeAutoBody):
    """SSE progress while AutoArrange runs; final event includes session + auto_result."""
    core = _core()
    opts = {
        "slot": body.slot,
        "near_to_far": body.near_to_far,
        "lead_index": body.lead_index if body.lead_index is not None else core.current_idx,
        "axis": body.axis,
        "roi": body.roi,
    }

    def events():
        import threading
        from queue import Queue

        q: Queue = Queue()
        total = max(1, core.total_images)

        def on_progress(done, tot, name):
            q.put(("progress", {
                "done": int(done),
                "total": int(tot or total),
                "filename": name or "",
            }))

        def worker():
            try:
                ok, result = core.auto_arrange(body.mode, opts, progress_callback=on_progress)
                if not ok:
                    q.put(("error", str(result)))
                else:
                    q.put(("done", {**core.session_snapshot(), "auto_result": result}))
            except RuntimeError as e:
                q.put(("error", str(e)))
            except Exception as e:
                q.put(("error", str(e)))

        threading.Thread(target=worker, daemon=True).start()
        yield f"data: {json.dumps({'phase': 'start', 'mode': body.mode, 'done': 0, 'total': total})}\n\n"
        while True:
            kind, payload = q.get()
            if kind == "progress":
                yield f"data: {json.dumps({'phase': 'progress', **payload})}\n\n"
            elif kind == "done":
                yield f"data: {json.dumps({**payload, 'phase': 'complete', 'complete': True})}\n\n"
                break
            elif kind == "error":
                yield f"data: {json.dumps({'phase': 'error', 'error': payload, 'complete': True})}\n\n"
                break

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/arrange/slot")
def arrange_slot(body: ArrangeSlotBody):
    core = _core()
    if not core.save_arrangement_slot(body.slot, body.order_names):
        raise HTTPException(400, "Invalid slot")
    return core.session_snapshot()


@app.post("/arrange/recall")
def arrange_recall(body: ArrangeRecallBody):
    core = _core()
    if not core.recall_arrangement(body.slot):
        raise HTTPException(400, f"No arrangement saved for slot {body.slot}")
    return core.session_snapshot()


@app.post("/arrange/leave")
def arrange_leave(body: Optional[ArrangeLeaveBody] = None):
    core = _core()
    commit = True if body is None else body.commit
    slot = core.commit_arrange_draft_to_next_slot() if commit else None
    if not commit:
        core._arrange_draft = None
    return {**core.session_snapshot(), "committed_slot": slot}


@app.post("/arrange/reverse")
def arrange_reverse():
    """Reverse the current arrangement in place (updates active slot; no new preset)."""
    core = _core()
    if not core.reverse_arrangement_in_place():
        raise HTTPException(400, "Could not reverse arrangement")
    return core.session_snapshot()


@app.post("/arrange/clear")
def arrange_clear(body: ArrangeClearBody = ArrangeClearBody()):
    """Clear a numeric arrangement slot and recall Original."""
    core = _core()
    ok, err = core.clear_arrangement_slot(body.slot)
    if not ok:
        raise HTTPException(400, err or "Could not clear slot")
    return core.session_snapshot()


@app.post("/focal")
def set_focal(body: FocalBody):
    core = _core()
    if body.index is not None:
        if not core.navigate_to(body.index):
            raise HTTPException(400, "Index out of range")
    core.set_focal_point(
        body.x,
        body.y,
        auto_center=body.auto_center,
        crop_scale=body.crop_scale,
        flip_h=body.flip_h,
        flip_v=body.flip_v,
        keyframe_frame=body.keyframe_frame,
        framing=body.framing,
        place_x=body.place_x,
        place_y=body.place_y,
        trim=None if body.clear_trim else (body.trim if body.trim is not None else False),
    )
    core.save_focal_points()
    return core.session_snapshot()


@app.post("/framing")
def set_item_framing(body: FramingBody):
    """Change one item's framing / place / trim without touching its focal or keyframes."""
    from aligner_core import clamp_crop_scale, normalize_framing

    core = _core()
    idx = core.current_idx if body.index is None else int(body.index)
    if not 0 <= idx < len(core.image_files):
        raise HTTPException(400, "Index out of range")
    trim = None if body.clear_trim else (body.trim if body.trim is not None else False)
    if body.clear_hold or body.hold_frames is not None:
        core.set_hold(idx, None if body.clear_hold else body.hold_frames, save=False)
    core.set_framing(idx, framing=body.framing, place_x=body.place_x, place_y=body.place_y,
                     trim=trim, save=False)
    if body.framing is not None and normalize_framing(body.framing) == "fill" and idx in core.crop_scales:
        core.crop_scales[idx] = clamp_crop_scale(core.crop_scales[idx])
    core.save_focal_points()
    return core.session_snapshot()


@app.post("/session/defaults")
def session_defaults(body: FramingDefaultBody):
    """Set the set's default framing (fill | place) for items without their own."""
    core = _core()
    core.set_default_framing(body.default_framing)
    return core.session_snapshot()


@app.delete("/focal")
def clear_focal(index: Optional[int] = None):
    core = _core()
    if index is not None:
        core.navigate_to(index)
    core.clear_focal_point()
    return core.session_snapshot()


@app.post("/confirm")
def confirm():
    core = _core()
    ok = core.confirm_and_save()
    if not ok:
        raise HTTPException(400, "Could not confirm current image")
    return core.session_snapshot()


@app.post("/navigate")
def navigate(body: NavigateBody):
    core = _core()
    if body.index is not None:
        if not core.navigate_to(body.index):
            raise HTTPException(400, "Index out of range")
    elif body.direction is not None:
        if body.wrap:
            core.navigate_wrap(body.direction)
        else:
            core.navigate(body.direction)
    core.save_focal_points()
    return core.session_snapshot()


@app.post("/discard")
def discard(index: Optional[int] = None):
    core = _core()
    if index is not None:
        core.navigate_to(index)
    with _clips_let_go():
        core.discard_current()
    if not core.image_files:
        return {"empty": True, **core.session_snapshot()}
    return core.session_snapshot()


class RestoreBody(BaseModel):
    name: str


@app.post("/discard/restore")
def restore_discarded(body: RestoreBody):
    """Bring a discarded file back (appended at the end)."""
    core = _core()
    ok, err = core.restore_discarded(body.name)
    if not ok:
        raise HTTPException(400, err or "Restore failed")
    return core.session_snapshot()


@app.post("/duplicate")
def duplicate_current():
    """Copy the current image on disk and insert it after the current index."""
    core = _core()
    ok, err = core.duplicate_current()
    if not ok:
        raise HTTPException(400, err or "Duplicate failed")
    return core.session_snapshot()


@app.get("/tags")
def get_tags():
    """Montage tags for the session folder (its montage.json): per-file tags, folder tags,
    and a vocabulary (tag -> count) from this folder plus Montage's library index."""
    core = _core()
    folder = Path(core.sidecar_folder)
    info = montage_tags.folders_tags(core.tag_groups([p.name for p in core.image_files]))
    library = montage_tags.library_vocabulary(montage_tags.library_index_path(load_prefs()))
    info["vocabulary"] = montage_tags.vocabulary(info, library)
    info["sidecar"] = str(montage_tags.sidecar_path(folder))
    return info


@app.post("/tags")
def post_tags(body: TagsBody):
    """Add / remove tags on session files in montage.json; returns {files: {name: [tags]}}.
    Refuses (409) when the sidecar exists but cannot be read, so its tags are never wiped."""
    core = _core()
    if not body.files:
        raise HTTPException(400, "No files given")
    names = {p.name for p in core.image_files}
    spelled = spelled_as(names)
    wanted = [spelled(f) for f in body.files]
    unknown = [f for f in wanted if f not in names]
    if unknown:
        raise HTTPException(400, f"Not in this session: {', '.join(unknown[:5])}")
    try:
        files = montage_tags.edit_tags_in(
            {f: n for f, n in core.tag_groups(wanted).items() if n}, body.add, body.remove)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except montage_tags.SidecarError as e:
        raise HTTPException(409, f"Tags not saved: {e}") from e
    except OSError as e:
        raise HTTPException(500, f"Tags not saved: {e}") from e
    return {"files": files}


@app.get("/montage")
def montage_status():
    """Is Montage (the TouchDesigner player) on this computer, and is its web UI running?"""
    root = montage_link.montage_root(load_prefs())
    if root is None:
        return {"available": False, "root": None, "port": None}
    return {"available": True, "root": str(root), "port": montage_link.find_webui(root)}


class MontageOpenBody(BaseModel):
    arrangement: Optional[str] = None  # default: the active slot


@app.post("/montage/open")
def montage_open(body: MontageOpenBody = MontageOpenBody()):
    """Open Montage's "Cut it yourself" form filled in with this set (starting its web UI
    when it is not running). Plays the exports when they match the current order, else the
    originals (Montage crops them at the Aligner's focal points)."""
    import webbrowser

    core = _core()
    root = montage_link.montage_root(load_prefs())
    if root is None:
        raise HTTPException(404, "Montage is not on this computer (set montage_home in the prefs; "
                                 f"default {montage_home.default_home()})")
    port = montage_link.find_webui(root)
    started = False
    if port is None:
        port = montage_link.start_webui(root)
        started = True
        if port is None:
            raise HTTPException(502, "Montage's web UI did not start (see montage_webui_from_fpa.log in the temp folder)")
    status = core.export_status() if core.export_mode != "in_place" else {"current": False, "reason": None}
    exported = status["current"]
    use = "aligned" if exported else "source"
    note = None
    if status["reason"] == "order":
        note = "The export is older than this order, so Montage uses the originals"
    elif status["reason"] == "content":
        note = "Focal points or settings changed since the export (older than these edits), so Montage uses the originals"
    name = core.input_folder.name
    if _project is not None:
        for s in _project.sets():
            if _same_path(s["source"], core.input_folder):
                name = s["name"]
                break
    has_export = core.export_mode != "in_place" and core.has_export()
    folder, link_note = montage_link.folder_for(
        core.input_folder, core.output_folder, core.virtual_media, has_export)
    note = note or link_note
    url = montage_link.make_url(
        port, folder, arrangement=body.arrangement or core.arrangement_active,
        use=use, name=name,
    )
    webbrowser.open(url)
    return {"url": url, "port": port, "started": started, "use": use, "note": note}


def _same_path(a, b) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return False


_order_lock = threading.Lock()   # names are turned into positions, and those used, before the next order


@app.post("/order")
def apply_order(body: OrderBody):
    core = _core()
    with _order_lock:
        order = body.order
        if body.names is not None:
            order = [i for i in core.positions_of(body.names) if i is not None]   # (one was discarded meanwhile)
            if sorted(order) != list(range(core.total_images)):
                raise HTTPException(409, "Not moved: the pictures of this set changed meanwhile")
        if order is None or not core.apply_arrange_order(order):
            raise HTTPException(400, "Order length mismatch")
        core.keep_arrange_draft()
        core.save_focal_points()
        return core.session_snapshot()


@app.post("/shift")
def shift(direction: int = Query(..., ge=-1, le=1)):
    core = _core()
    core.shift_current(direction)
    core.keep_arrange_draft()
    core.save_focal_points()
    return core.session_snapshot()


@app.post("/mode")
def set_mode(body: ModeBody):
    if body.mode not in ("landscape", "portrait"):
        raise HTTPException(400, "mode must be landscape or portrait")
    core = _core()
    core.set_alignment_mode(body.mode)
    return core.session_snapshot()


@app.get("/crop/{idx}")
def get_crop(idx: int, orientation: Optional[str] = None):
    core = _core()
    if not (0 <= idx < core.total_images):
        raise HTTPException(404, "Index out of range")
    crop = core.crop_for(idx, orientation)
    if crop is None:
        raise HTTPException(404, "Could not compute crop")
    return crop


@app.post("/previews")
def generate_previews(orientation: Optional[str] = None):
    core = _core()
    core.prepare_aligned_previews(orientation or core.alignment_mode or "landscape")
    return {"ok": True, "count": core.get_preview_image_count(orientation or "landscape")}


@app.post("/thumbs")
def generate_thumbs():
    core = _core()
    core.ensure_thumbnails()
    return {"ok": True}


@app.post("/reset")
def reset_session():
    core = _core()
    core.reset_all()
    return core.session_snapshot()


@app.post("/export")
def export_images(body: ExportBody):
    core = _core()
    dest = Path(body.output_folder).expanduser().resolve() if body.output_folder else core.output_folder
    orientation = body.orientation if body.orientation in ("landscape", "portrait") else "landscape"
    mode = body.mode or core.export_mode
    if mode not in ("copy", "in_place"):
        raise HTTPException(400, f"Unknown export mode {mode!r}")

    def events():
        import threading
        from queue import Queue

        total = core.total_images
        q: Queue = Queue()

        def progress(done, tot, name, error=None):
            payload = {"done": done, "total": tot, "filename": name}
            if error:
                payload["error"] = error
                q.put(("item_error", payload))
            else:
                q.put(("progress", payload))

        def worker():
            try:
                if mode == "in_place":
                    with _clips_let_go():
                        report = core.export_in_place(orientation, progress_callback=progress)
                    q.put(("done", {
                        **report,
                        "mode": "in_place",
                        "output_folder": report["folder"],
                        "session": core.session_snapshot(),
                    }))
                    return
                exported = core.export_aligned(dest, orientation, progress_callback=progress)
                if body.cleanup:
                    # Clear preview cache only — keep focal_points.json for reopen/edit.
                    core.cleanup_preview_folders()
                q.put(("done", {"exported": exported, "output_folder": str(dest), "total": total,
                                "mode": "copy", "session": core.session_snapshot()}))   # turned, if asked for
            except Exception as e:
                q.put(("error", str(e)))

        threading.Thread(target=worker, daemon=True).start()
        yield f"data: {json.dumps({'phase': 'start', 'done': 0, 'total': total})}\n\n"
        while True:
            kind, payload = q.get()
            if kind == "progress":
                yield f"data: {json.dumps({'phase': 'export', **payload})}\n\n"
            elif kind == "item_error":
                yield f"data: {json.dumps({'phase': 'item_error', **payload})}\n\n"
            elif kind == "done":
                yield f"data: {json.dumps({**payload, 'phase': 'complete', 'complete': True, 'done': payload.get('total', total)})}\n\n"
                break
            elif kind == "error":
                yield f"data: {json.dumps({'phase': 'error', 'error': payload, 'complete': True})}\n\n"
                break

    return StreamingResponse(events(), media_type="text/event-stream")


def _media_file(path: Path, media_type: str = "image/jpeg", cache: bool = True):
    if not path.exists():
        raise HTTPException(404, f"Missing: {path.name}")
    if media_type == "image/jpeg" and path.suffix.lower() == ".png":
        media_type = "image/png"  # Place previews keep transparency
    headers = {} if cache else {"Cache-Control": "no-store"}
    return FileResponse(path, media_type=media_type, headers=headers)


def _asked_for(core, idx: int, name: Optional[str]) -> Path:
    """The file of a picture a page asks for: the one called ``name`` (``n`` in the address). Its position on the
    page can already be, or still be, another one's here. By position only for callers that give no name."""
    if name is not None:
        idx = core.position_of(name)
        if idx is None:
            raise HTTPException(404, f"Not in this set: {name}")
    files = core.image_files
    if not (0 <= idx < len(files)):
        raise HTTPException(404, "Index out of range")
    return files[idx]


@app.get("/media/original/{idx}")
def media_original(idx: int, n: Optional[str] = None):
    core = _core()
    path = _asked_for(core, idx, n)
    if is_video_path(path):
        frame_path = core.frame_jpeg_of(path)
        if frame_path is None:
            raise HTTPException(404, "Could not extract video frame")
        return _media_file(frame_path, "image/jpeg", cache=False)
    suffix = path.suffix.lower()
    mime = {
        ".png": "image/png",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
        ".tiff": "image/tiff",
        ".tif": "image/tiff",
    }.get(suffix, "image/jpeg")
    return _media_file(path, mime)


@app.get("/media/frame/{idx}")
def media_frame(idx: int, frame: Optional[int] = None, n: Optional[str] = None):
    """JPEG of a specific video frame (defaults to work_frame)."""
    core = _core()
    path = _asked_for(core, idx, n)
    if not is_video_path(path):
        # Images: ignore frame and return the original file as JPEG-ish.
        return _media_file(path, "image/jpeg", cache=False)
    frame_path = core.frame_jpeg_of(path, frame)
    if frame_path is None:
        raise HTTPException(404, "Could not extract video frame")
    return _media_file(frame_path, "image/jpeg", cache=False)


class _ClipFrames:
    """Frames of a playing clip. ffmpeg keeps the clip open, and Windows moves, renames and trashes no open
    file: what does that goes inside ``_clips_let_go()``."""

    playing: set = set()
    files = threading.Lock()   # held while files are moved: nothing starts to play then

    def __init__(self, frames):
        self._frames = frames
        self._turn = threading.Lock()   # one frame is read, or the reading ended, at a time
        self._started = self._over = False

    def __iter__(self):
        return self

    def __next__(self):
        if not self._started:
            with self.files:
                self.playing.add(self)
            self._started = True
        with self._turn:
            if self._over:
                raise StopIteration
            return next(self._frames)

    def close(self):
        with self._turn:
            self._over = True
            self._frames.close()   # ends ffmpeg and waits for it
        self.playing.discard(self)


@contextmanager
def _clips_let_go():
    with _ClipFrames.files:
        for clip in list(_ClipFrames.playing):
            clip.close()
        yield


class _FrameStream(StreamingResponse):
    """Ends its generator, and with it ffmpeg, as soon as the page stops listening (Pause)."""

    def __init__(self, frames, **kw):
        super().__init__(frames, **kw)
        self.frames = frames

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.frames.close()


@app.get("/media/play/{idx}")
def media_play(idx: int, start: int = 0, end: Optional[int] = None, n: Optional[str] = None):
    """A clip's frames start..end for playing, decoded in one go: for each its time in seconds
    (float64), the length (uint32, both big-endian) and a JPEG of at most 1280 pixels a side."""
    core = _core()
    path = _asked_for(core, idx, n)
    if not is_video_path(path):
        raise HTTPException(404, "Not a clip")
    if not path.exists():
        raise HTTPException(404, f"Missing: {path.name}")
    meta = core.video_meta.get(core.position_of(path.name), {})
    last = max(0, int(meta.get("frame_count") or 1) - 1)
    end = last if end is None else min(end, last)
    fps = float(meta.get("fps") or 30)

    def frames():
        if not path.exists():   # moved while this waited
            return
        times = video_frame_times(path) or []
        for n, frame in iter_video_frames(path, max(0, start), end, fit=1280):
            if frame is None:
                return
            ok, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if not ok:
                return
            yield struct.pack(">dI", times[n] if n < len(times) else n / fps, len(jpeg)) + jpeg.tobytes()

    return _FrameStream(_ClipFrames(frames()), media_type="application/octet-stream", headers={"Cache-Control": "no-store"})


@app.get("/media/thumb/{idx}")
def media_thumb(idx: int, n: Optional[str] = None):
    core = _core()
    path = core.thumbnail_of(_asked_for(core, idx, n))
    if path is None:
        raise HTTPException(404, "No thumbnail")
    return _media_file(path, cache=False)


@app.get("/media/preview/{idx}")
def media_preview(idx: int, orientation: str = "landscape", n: Optional[str] = None):
    core = _core()
    path = core.preview_of(_asked_for(core, idx, n), orientation)
    if path is None:
        raise HTTPException(404, "No preview")
    return _media_file(path, cache=False)


@app.post("/video/range")
def video_range(body: VideoRangeBody):
    core = _core()
    idx = body.index if body.index is not None else core.current_idx
    if not (0 <= idx < core.total_images):
        raise HTTPException(400, "Index out of range")
    if not core.is_video(idx):
        raise HTTPException(400, "Not a video")
    if not core.set_video_range(
        idx,
        in_frame=body.in_frame,
        out_frame=body.out_frame,
        work_frame=body.work_frame,
    ):
        raise HTTPException(400, "Could not update video range")
    return core.session_snapshot()


@app.post("/video/split")
def video_split(body: VideoSplitBody):
    core = _core()
    idx = body.index if body.index is not None else core.current_idx
    if not (0 <= idx < core.total_images):
        raise HTTPException(400, "Index out of range")
    ok, err = core.split_video_at(idx, body.at_frame)
    if not ok:
        raise HTTPException(400, err or "Split failed")
    return core.session_snapshot()


# Set by POST /video/stills/cancel (and when the client goes away); checked between stills.
_stills_cancel = None


@app.post("/video/stills")
def video_stills(body: StillsBody):
    """Stills from a clip's frames (aligner_core.extract_stills), progress over SSE like export.
    The final event carries the report (stills, token for Undo, positions) and the session."""
    import threading
    from queue import Queue

    global _stills_cancel
    core = _core()
    idx = body.index if body.index is not None else core.current_idx
    if not (0 <= idx < core.total_images):
        raise HTTPException(400, "Index out of range")
    if not core.is_video(idx):
        raise HTTPException(400, "Not a clip")
    cancel = threading.Event()
    _stills_cancel = cancel

    def events():
        q: Queue = Queue()

        def progress(done, total, name):
            if name:
                q.put(("progress", {"done": done, "total": total, "filename": name}))
            return not cancel.is_set()

        def worker():
            try:
                with nullcontext() if body.keep_clip else _clips_let_go():   # it is set aside
                    report = core.extract_stills(idx, body.sections, body.keep_clip, progress=progress,
                                                 clip_timing=body.clip_timing)
                q.put(("done", {**report, "session": core.session_snapshot()}))
            except StillsError as e:
                q.put(("error", str(e)))
            except Exception as e:  # noqa: BLE001 - reported to the UI
                q.put(("error", f"Stills failed: {e}"))

        threading.Thread(target=worker, daemon=True).start()
        try:
            yield f"data: {json.dumps({'phase': 'start', 'done': 0})}\n\n"
            while True:
                kind, payload = q.get()
                if kind == "progress":
                    yield f"data: {json.dumps({'phase': 'stills', **payload})}\n\n"
                elif kind == "done":
                    yield f"data: {json.dumps({**payload, 'phase': 'complete', 'complete': True})}\n\n"
                    break
                else:
                    yield f"data: {json.dumps({'phase': 'error', 'error': payload, 'complete': True})}\n\n"
                    break
        finally:
            cancel.set()   # the client went away: stop between stills

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/video/stills/cancel")
def video_stills_cancel():
    """Stop the stills run in progress between two stills; nothing it made is kept."""
    if _stills_cancel is not None:
        _stills_cancel.set()
    return {"ok": True}


@app.post("/video/stills/undo")
def video_stills_undo(body: StillsUndoBody):
    """Take back one stills run: stills removed, a clip set aside brought back, order as before."""
    core = _core()
    try:
        core.undo_stills(body.token)
    except StillsError as e:
        raise HTTPException(400, str(e))
    return core.session_snapshot()


@app.post("/video/keyframe")
def video_keyframe_upsert(body: VideoKeyframeBody):
    core = _core()
    idx = body.index if body.index is not None else core.current_idx
    if not (0 <= idx < core.total_images):
        raise HTTPException(400, "Index out of range")
    if not core.is_video(idx):
        raise HTTPException(400, "Not a video")
    fx = body.focal_x
    fy = body.focal_y
    if fx is None or fy is None:
        # Default to current focal or center
        if idx in core.focal_points:
            fx, fy = core.focal_points[idx]
        else:
            w, h = core.image_dimensions.get(idx, (0, 0))
            fx, fy = (w / 2.0, h / 2.0)
    if not core.add_or_update_keyframe(
        idx, body.frame, fx, fy,
        crop_scale=body.crop_scale,
        ease=body.ease,
    ):
        raise HTTPException(400, "Could not set keyframe")
    if body.place_x is not None or body.place_y is not None:
        fr = core.framing_for(idx)
        core.apply_keyframe_place(idx, body.frame, (
            body.place_x if body.place_x is not None else fr["place_x"],
            body.place_y if body.place_y is not None else fr["place_y"],
        ))
        core.preview_dirty.add(idx)
        core.save_focal_points()
    return core.session_snapshot()


@app.post("/video/keyframe/move")
def video_keyframe_move(body: VideoKeyframeMoveBody):
    core = _core()
    idx = body.index if body.index is not None else core.current_idx
    if not core.move_keyframe(idx, body.from_frame, body.to_frame):
        raise HTTPException(400, "Could not move keyframe")
    return core.session_snapshot()


@app.post("/video/keyframe/ease")
def video_keyframe_ease(body: VideoKeyframeEaseBody):
    core = _core()
    idx = body.index if body.index is not None else core.current_idx
    if not core.set_keyframe_ease(idx, body.frame, body.ease):
        raise HTTPException(400, "Could not set ease")
    return core.session_snapshot()


@app.post("/video/keyframe/delete")
def video_keyframe_delete(body: VideoKeyframeDeleteBody):
    core = _core()
    idx = body.index if body.index is not None else core.current_idx
    if not core.delete_keyframe(idx, body.frame):
        raise HTTPException(400, "Could not delete keyframe")
    return core.session_snapshot()


@app.post("/batch")
def open_batch(body: BatchRootBody):
    global _batch, _batch_seen
    root = Path(body.root).expanduser().resolve()
    if not root.is_dir():
        raise HTTPException(400, f"Not a directory: {root}")
    _batch = BatchManager(root)
    _batch_seen = set()
    save_prefs({"last_batch_root_dir": str(root), "mode": "batch"})
    return {"root": str(root), "queue": _batch.build_queue()}


@app.get("/batch")
def get_batch():
    if _batch is None:
        raise HTTPException(409, "No batch. POST /batch first.")
    return {"root": str(_batch.root), "queue": _batch.build_queue()}


@app.post("/batch/next")
def batch_next():
    """Open the next pending folder as the current session."""
    global _session, _batch_seen
    if _batch is None:
        raise HTTPException(409, "No batch")
    pending = _batch.discover_subfolders()
    prefs = load_prefs()
    tw = prefs.get("target_width", 2560)
    th = prefs.get("target_height", 1440)
    mz = prefs.get("max_zoom", DEFAULT_MAX_ZOOM)
    for folder in pending:
        key = str(folder.resolve())
        if key in _batch_seen:
            continue
        if _batch.is_done(folder):
            continue
        _batch_seen.add(key)
        output = _batch.aligned_output_for(folder)
        _session = FocalPointAlignerCore({
            "input_folder": str(folder),
            "output_folder": str(output),
            "target_width": tw,
            "target_height": th,
            "max_zoom": mz,
        })
        try:
            _session.ensure_thumbnails()
        except Exception:
            pass
        return {"folder": str(folder), "session": _session.session_snapshot()}
    return {"done": True, "session": None}


@app.post("/batch/merge")
def batch_merge(body: MergeBody):
    with _clips_let_go():
        report = merge_folders(
            [Path(s) for s in body.sources],
            Path(body.dest),
            use_aligned=body.use_aligned,
            delete_sources=body.delete_sources,
        )
    return report


@app.post("/batch/move-aligned")
def batch_move(root: Optional[str] = None):
    if root:
        path = Path(root)
    elif _batch is not None:
        path = _batch.root
    else:
        raise HTTPException(400, "No batch root")
    return move_aligned_outputs(path)


@app.post("/media/fix-extensions")
def media_fix_extensions(body: FixExtensionsBody):
    """Rename images whose extension does not match their contents (keeps focal points)."""
    global _session
    folder = Path(body.folder).expanduser().resolve()
    if not folder.is_dir():
        raise HTTPException(400, f"Not a directory: {folder}")
    with _clips_let_go():
        if body.tree:
            report = fix_media_extensions_tree(folder, dry_run=body.dry_run)
            touched = [Path(r["folder"]).resolve() for r in report["folders"] if r.get("renamed")]
        else:
            report = fix_media_extensions(folder, dry_run=body.dry_run)
            touched = [folder] if report.get("renamed") else []
    # An open session on a renamed folder holds stale paths: drop it (Start reopens it).
    if not body.dry_run and _session is not None and Path(_session.input_folder).resolve() in touched:
        _session = None
        report["session_closed"] = True
    return report


@app.get("/batch/is-aligned")
def batch_is_aligned(folder: str, use_aligned: bool = True):
    return {"aligned": folder_is_aligned(folder, use_aligned=use_aligned)}



# ---------- Working directory (project) ----------

class WorkdirBody(BaseModel):
    path: str


class WorkdirAddBody(BaseModel):
    paths: list[str]
    expand: bool = False


class WorkdirSetBody(BaseModel):
    name: str


class WorkdirArchiveBody(BaseModel):
    path: str


class WorkdirNextBody(BaseModel):
    reset: bool = False


class WorkdirModeBody(BaseModel):
    mode: str


def _proj() -> Project:
    if _project is None:
        raise HTTPException(409, "No working directory. POST /workdir/open first.")
    return _project


def _workdir_payload(extra: Optional[dict] = None) -> dict:
    proj = _proj()
    out = {"workdir": str(proj.workdir), "mode": proj.mode, "sets": proj.list_sets()}
    if extra:
        out.update(extra)
    return out


def _open_project_set(name: str) -> dict:
    global _session
    proj = _proj()
    prefs = load_prefs()
    try:
        cfg = proj.core_config(
            name,
            prefs.get("target_width", 2560),
            prefs.get("target_height", 1440),
            prefs.get("max_zoom", DEFAULT_MAX_ZOOM),
        )
    except KeyError:
        raise HTTPException(404, f"No set named {name}")
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    try:
        _session = FocalPointAlignerCore(cfg)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    note = proj.refresh_notes.pop(name, None)
    if note:  # the working copy took changes from the source's focal_points.json: say so
        _session._note_external_merge(note, {})
    try:
        _session.ensure_thumbnails()
    except Exception:
        pass
    return {"set": name, "session": _session.session_snapshot()}


@app.post("/workdir/open")
def workdir_open(body: WorkdirBody):
    """Use a folder as the working directory; remember it as recent. A new one is created, but not one used
    before: moved, renamed or on a disk that is not connected, an empty one in its place would look like lost work."""
    global _project, _project_seen
    prefs = load_prefs()
    used = [p for p in [prefs.get("workdir"), *prefs.get("recent_workdirs", [])] if p]
    if not os.path.exists(os.path.expanduser(body.path)) and any(same_path(p, body.path) for p in used):
        raise HTTPException(400, f"The working directory {body.path} is not there: it was moved or renamed, or its "
                                 "disk is not connected. Choose it where it is now, or another one")
    try:
        _project = Project(body.path)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except OSError as e:
        raise HTTPException(400, f"Cannot use {body.path}: {e}") from e
    _project_seen = set()
    key = str(_project.workdir)
    recent = [p for p in load_prefs().get("recent_workdirs", []) if not same_path(p, key)]
    save_prefs({"workdir": key, "recent_workdirs": [key, *recent][:RECENT_LIMIT]})
    return _workdir_payload()


@app.get("/workdir")
def workdir_get():
    if _project is None:
        return {"workdir": None, "sets": []}
    return _workdir_payload()


@app.post("/workdir/add")
def workdir_add(body: WorkdirAddBody):
    """Reference folders from anywhere as sets (never written to)."""
    try:
        added = _proj().add_sources(body.paths, expand=body.expand)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return _workdir_payload({"added": added, "skipped": _proj().skipped})


@app.post("/workdir/import-archive")
def workdir_import_archive(body: WorkdirArchiveBody):
    """Import a set sent from the phone app (``<Set name>.zip``) as a new in-workdir set,
    with its focal points, order, arrangements and tags."""
    report: dict = {}
    try:
        name = _proj().import_archive(body.path, report=report)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    try:  # so Add from phone does not offer it again from Downloads
        key = phone_import.zip_key(Path(body.path).expanduser())
        if key:
            _phone_ledger().add([key])
    except OSError:
        pass
    return _workdir_payload({
        "added": [name],
        "name": name,
        "media": report.get("media", 0),
        "runs": report.get("runs", 0),
        "skipped": report.get("skipped", []),
        "focal_points": report.get("focal_points", False),
        "tags": report.get("tags", False),
    })


# ---------- Add from phone: the phone folder and Downloads (phone_import.py) ----------

class PhoneFoldersBody(BaseModel):
    phone_folder: Optional[str] = None      # "" forgets it
    voice_folder: Optional[str] = None      # "" = the default inside the working directory


class PhoneAddBody(BaseModel):
    days: list[str] = []
    zips: list[str] = []
    everything: bool = False    # also what was added before


# One run at a time; its event stops it (POST /workdir/phone/cancel, or the client going away).
_phone_run = threading.Lock()
_phone_cancel: Optional[threading.Event] = None


def _phone_ledger() -> "phone_import.Ledger":
    return phone_import.Ledger(PREFS_PATH.with_name(phone_import.LEDGER_NAME))


def _phone_places(proj: Project) -> dict:
    prefs = load_prefs()
    return {
        "phone_folder": prefs.get("phone_folder") or None,
        "voice_folder": prefs.get("voice_folder") or str(phone_import.default_voice_folder(proj.workdir)),
        # FPA_DOWNLOADS points a second copy (tests, previews) at its own folder.
        "downloads": os.environ.get("FPA_DOWNLOADS") or str(Path.home() / "Downloads"),
    }


@app.get("/workdir/phone")
def workdir_phone(everything: bool = False):
    """What is new in the phone folder (by day) and in Downloads (sets sent by the phone app)."""
    proj = _proj()
    places = _phone_places(proj)
    found = phone_import.scan(places["phone_folder"], proj.workdir, places["voice_folder"], places["downloads"],
                              _phone_ledger(), everything=everything)
    return {**places, **found}


@app.post("/workdir/phone/folders")
def workdir_phone_folders(body: PhoneFoldersBody):
    """Choose the phone folder and / or the voice folder; remembered on this computer."""
    proj = _proj()
    changes = {}
    try:
        if body.phone_folder is not None:
            changes["phone_folder"] = body.phone_folder and str(
                phone_import.check_phone_folder(body.phone_folder, proj.workdir))
        if body.voice_folder is not None:
            changes["voice_folder"] = body.voice_folder and str(Path(body.voice_folder).expanduser().resolve())
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    merged = {**load_prefs(), **changes}
    phone, voice = merged.get("phone_folder"), merged.get("voice_folder")
    if phone and voice and Path(voice).is_relative_to(respell(phone, voice)):
        raise HTTPException(400, "The voice folder is inside the phone folder, which is only read. "
                                 "Choose a folder outside it.")
    save_prefs(changes)
    return workdir_phone()


@app.post("/workdir/phone/add")
def workdir_phone_add(body: PhoneAddBody, request: Request):
    """Add the chosen days and zips, progress in bytes over SSE. The last event carries the report and
    the ``/workdir`` payload."""
    import asyncio
    from queue import Empty, Queue

    global _phone_cancel
    proj = _proj()
    if not body.days and not body.zips:
        raise HTTPException(400, "Choose at least one")
    if not _phone_run.acquire(blocking=False):
        raise HTTPException(409, "Already adding from the phone")
    cancel = _phone_cancel = threading.Event()
    q: Queue = Queue()

    def worker():
        try:
            report = phone_import.add(
                proj, body.days, body.zips, **_phone_places(proj), ledger=_phone_ledger(),
                everything=body.everything, cancelled=cancel.is_set,
                progress=lambda done, total, label: q.put({"phase": "copy", "done": done, "total": total,
                                                           "label": label}))
            sets = {"workdir": str(proj.workdir), "mode": proj.mode, "sets": proj.list_sets()}
            q.put({**sets, **report, "phase": "complete", "complete": True})
        except phone_import.PhoneImportError as e:
            q.put({"phase": "error", "error": str(e), "complete": True})
        except Exception as e:  # noqa: BLE001 - reported to the UI
            q.put({"phase": "error", "error": f"Could not add from the phone: {e}", "complete": True})
        finally:
            _phone_run.release()

    threading.Thread(target=worker, daemon=True).start()

    async def events():     # async, so a page that closes is noticed while nothing is being sent
        try:
            while not await request.is_disconnected():
                try:
                    event = q.get_nowait()
                except Empty:
                    await asyncio.sleep(0.05)
                    continue
                yield f"data: {json.dumps(event)}\n\n"
                if event.get("complete"):
                    break
        finally:
            cancel.set()     # the client went away: stop

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/workdir/phone/cancel")
def workdir_phone_cancel():
    """Stop adding. The day in progress leaves nothing; days already finished stay."""
    if _phone_cancel is not None:
        _phone_cancel.set()
    return {"ok": True}


@app.post("/workdir/mode")
def workdir_mode(body: WorkdirModeBody):
    """``copy``: exports go to <set>_aligned, folders are never changed. ``in_place``:
    export replaces each set's media in its own folder (numbered, originals to the Trash)."""
    proj = _proj()
    try:
        proj.set_mode(body.mode)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if _session is not None and _session.state_folder.resolve().is_relative_to(proj.workdir):
        _session.export_mode = proj.mode
        _session._config["export_mode"] = proj.mode
    return _workdir_payload()


@app.post("/workdir/remove")
def workdir_remove(body: WorkdirSetBody):
    """Forget an external folder; its outputs and focal data stay in the working directory."""
    if not _proj().remove_source(body.name):
        raise HTTPException(400, f"{body.name} is not an added folder")
    return _workdir_payload()


class WorkdirMergeBody(BaseModel):
    names: list[str]
    dest_name: str
    use_aligned: bool = True


class WorkdirFixBody(BaseModel):
    dry_run: bool = False


@app.post("/workdir/merge")
def workdir_merge(body: WorkdirMergeBody):
    """Copy sets into a new in-workdir set; nothing is deleted."""
    if len(body.names) < 1:
        raise HTTPException(400, "Choose at least one set")
    try:
        report = _proj().merge(body.names, body.dest_name, use_aligned=body.use_aligned)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return _workdir_payload({"report": report})


@app.post("/workdir/fix-extensions")
def workdir_fix_extensions(body: WorkdirFixBody):
    """Fix extensions in in-workdir sets; external folders are never renamed."""
    global _session
    with _clips_let_go():
        report = _proj().fix_extensions(dry_run=body.dry_run)
    if not body.dry_run and report["renamed"]:
        _session = None
    return _workdir_payload({"report": report})


@app.post("/workdir/open-set")
def workdir_open_set(body: WorkdirSetBody):
    found = _proj().get(body.name)
    name = found["name"] if found else body.name    # the page may have it as the other computer spells it
    _project_seen.add(name)
    return _open_project_set(name)


@app.post("/workdir/next")
def workdir_next(body: WorkdirNextBody = WorkdirNextBody()):
    """Open the next set that is not exported and not yet opened in this run."""
    global _project_seen
    proj = _proj()
    if body.reset:
        _project_seen = set()
    for info in proj.list_sets():
        if info["status"] == "exported" or not info["available"] or not info["media_count"]:
            continue
        if info["name"] in _project_seen:
            continue
        _project_seen.add(info["name"])
        return _open_project_set(info["name"])
    return {"done": True, "session": None}


PARENT_POLL_S = 1.0


def exit_with_parent(parent_pid: int | None = None) -> bool:
    """Exit this process when the program that started it ends (env ``FPA_PARENT_PID``).

    The desktop shell sets it, so the engine never outlives the app window (a leftover engine
    keeps port 8765 and the next launch would talk to old code). Returns whether a watcher runs.
    """
    import threading
    import time

    if parent_pid is None:
        raw = os.environ.get("FPA_PARENT_PID", "").strip()
        if not raw.isdigit():
            return False
        parent_pid = int(raw)

    def watch() -> None:
        if os.name == "nt":
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x00100000, False, parent_pid)  # SYNCHRONIZE
            if handle:
                kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
        else:
            while os.getppid() == parent_pid:
                time.sleep(PARENT_POLL_S)
        os._exit(0)

    threading.Thread(target=watch, name="exit-with-parent", daemon=True).start()
    return True


def run():
    import uvicorn
    exit_with_parent()
    port = int(os.environ.get("FPA_API_PORT", "8765"))
    reload = os.environ.get("FPA_API_RELOAD", "").strip().lower() in ("1", "true", "yes")
    uvicorn.run("api.app:app", host="127.0.0.1", port=port, reload=reload)


if __name__ == "__main__":
    run()
