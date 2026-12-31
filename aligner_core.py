#!/usr/bin/env python3
"""
Core logic for Focal Point Aligner — image processing, focal points, crop, export.
UI-free; used by the FastAPI backend and CLI.
"""

import copy
import errno
import filecmp
import hashlib
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional

import cv2

logger = logging.getLogger(__name__)

try:
    from PIL import Image, ImageCms, ImageOps
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False
import numpy as np

import file_versions
import in_place
import provenance
import tags as montage_tags
from data_files import data_file_filter
# What this app writes into focal_points.json (anything else came from another tool and is kept on
# save), and the merge with a file another program changed while a set is open.
from focal_merge import (  # noqa: F401 - OWN_* are part of this module's interface
    OWN_ENTRY_KEYS,
    OWN_META_KEYS,
    OWN_TOP_KEYS,
    describe as describe_merge,
    disk_paths,
    file_stamp,
    folded,
    is_entry_key,
    match_names,
    merge_focal_data,
    read_when_free,
    replace_when_free,
    spelled_as,
    weave_absent,
    when_free,
    WAITS,
    WRITE_LOCK,
)

JSON_VERSION = "2.0"

# Sensible framing for any image size. Tweak these if output framing feels wrong;
# they are documented in README.md and AGENTS.md.
DEFAULT_MAX_ZOOM = 3.0  # session/config compatibility; framing uses crop_scale
UPSCALE_CAP = 2.0       # unused legacy; kept for importers
THUMB_MAX = 512
CACHE_DIR_NAME = ".fpa_cache"
# In-place export renders into this folder inside the media folder before anything is replaced (in_place.py).
IN_PLACE_STAGING = in_place.STAGING
# Written beside the exports: which original each numbered file came from (Montage reads it).
EXPORT_RECORD = "fpa_export.json"
EXPORT_FORMAT = "fpa.export"
_EXPORT_NAME = re.compile(r"^(\d{4}|[1-9]\d{4})\.(jpg|png|mp4|mov)$", re.I)   # not 20240512.jpg
# Entry fields that do not change an exported picture (left out of the export's content_hash).
_EXPORT_HASH_SKIP = {"timestamp", "original_width", "original_height", "auto_center", "work_frame"}
EXPORT_MODES = ("copy", "in_place")
_IN_PLACE_PREFIX = re.compile(r"^\d{4,}_")


def normalize_export_mode(mode) -> str:
    return mode if mode in EXPORT_MODES else "copy"


def move_to_trash(path) -> None:
    """Move a file to the Trash / Recycle Bin (send2trash). Raises OSError when it cannot."""
    try:
        from send2trash import send2trash
    except ImportError as e:  # pragma: no cover - requirements.txt installs it
        raise OSError("send2trash is not installed (pip install send2trash)") from e
    try:
        send2trash(str(path))
    except Exception as e:
        raise OSError(f"Could not move {Path(path).name} to the Trash: {e}") from e
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.bmp', '.webp', '.tiff'}
VIDEO_EXTENSIONS = {'.mp4', '.mov', '.m4v', '.webm', '.hap'}
MEDIA_EXTENSIONS = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS
DEFAULT_CROP_SCALE = 1.0
KEYFRAME_EASES = ('linear', 'ease-in', 'ease-out', 'ease-in-out')
DEFAULT_KEYFRAME_EASE = 'ease-in-out'
MIN_CROP_SCALE = 0.05   # zoom in vs base framing (~20×)
ARRANGEMENT_SLOT_MAX = 6  # numeric presets 1…6 (plus original)
MAX_CROP_SCALE = 8.0    # zoom out (clamped by image bounds)
# Place framing: the image may shrink well below cover (thumbnail on a big canvas).
MAX_PLACE_SCALE = 64.0
FRAMINGS = ('fill', 'place')
DEFAULT_FRAMING = 'fill'
PLACE_RANGE = (-1.0, 2.0)   # focal position on the canvas; outside 0..1 = partly off-canvas
HOLD_FPS = 60                # hold_frames count frames at Montage's playback rate
HOLD_RANGE = (1, 600)        # per-item hold: 1 frame … 10 s
FRAMING_KEYS = ("framing", "place_x", "place_y", "trim")


def normalize_hold(frames):
    """Frames one still holds in a sequence (None = the player's pace)."""
    try:
        n = int(round(float(frames)))
    except (TypeError, ValueError):
        return None
    return max(HOLD_RANGE[0], min(HOLD_RANGE[1], n))


def is_video_path(path) -> bool:
    return Path(path).suffix.lower() in VIDEO_EXTENSIONS


def is_image_path(path) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXTENSIONS


# Where Homebrew puts its programs (Apple silicon, Intel).
MAC_PROGRAM_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin")


def add_mac_program_folders():
    """macOS gives an app opened from Finder or the Dock only the system's own folders as PATH, without
    Homebrew's: ffmpeg and ffprobe were "not found". Added at the end: a program that is on PATH stays the one used."""
    if sys.platform != "darwin":
        return
    path = os.environ.get("PATH") or os.defpath
    have = path.split(os.pathsep)
    os.environ["PATH"] = os.pathsep.join([path, *(d for d in MAC_PROGRAM_FOLDERS if d not in have)])


add_mac_program_folders()


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def missing_video_tools() -> list:
    """Which of the two programs clips need are not on this computer (both come with ffmpeg)."""
    return [name for name in ("ffmpeg", "ffprobe") if not shutil.which(name)]


def ffmpeg_help() -> str:
    """Where to get ffmpeg, for the person using the app. It is not part of the app."""
    if sys.platform == "win32":
        get = ("Get it free: open Terminal (or PowerShell), type  winget install Gyan.FFmpeg  and press Enter, "
               "or see ffmpeg.org/download.html.")
    elif sys.platform == "darwin":
        get = "Get it free with Homebrew (brew.sh): type  brew install ffmpeg  in Terminal."
    else:
        get = "Get it with your system's package manager, or see ffmpeg.org/download.html."
    return f"{get} Then close the app and open it again."


def clamp_crop_scale(crop_scale):
    try:
        value = float(crop_scale)
    except (TypeError, ValueError):
        value = DEFAULT_CROP_SCALE
    if not math.isfinite(value):
        value = DEFAULT_CROP_SCALE
    return max(MIN_CROP_SCALE, min(value, MAX_CROP_SCALE))


def max_crop_for_aspect(orig_w, orig_h, target_w, target_h):
    """Largest target-aspect rectangle that fits in the source."""
    aspect = target_w / target_h if target_h else 1.0
    if orig_h <= 0 or orig_w <= 0:
        return 1.0, 1.0
    if (orig_w / orig_h) >= aspect:
        h = float(orig_h)
        w = h * aspect
    else:
        w = float(orig_w)
        h = w / aspect
    return w, h


def calculate_transformation(focal_x, focal_y, orig_w, orig_h, target_w, target_h):
    """
    Calculate transformation to center focal point and fill target frame.
    """
    focal_x = max(1, min(focal_x, orig_w - 1))
    focal_y = max(1, min(focal_y, orig_h - 1))
    
    half_target_w = target_w / 2
    half_target_h = target_h / 2
    
    scale_fill = max(orig_w / target_w, orig_h / target_h)
    
    scale_horizontal = max(
        half_target_w / focal_x if focal_x > 0 else float('inf'),
        half_target_w / (orig_w - focal_x) if (orig_w - focal_x) > 0 else float('inf')
    )
    
    scale_vertical = max(
        half_target_h / focal_y if focal_y > 0 else float('inf'),
        half_target_h / (orig_h - focal_y) if (orig_h - focal_y) > 0 else float('inf')
    )
    
    scale_focal = max(scale_horizontal, scale_vertical)
    
    scale = max(scale_fill, scale_focal)
    
    if scale == float('inf') or scale > 50:
        scale = scale_fill
    
    # Additional safety: cap scale to prevent memory issues with huge images
    if scale > 20:
        scale = 20
    
    scaled_w = orig_w * scale
    scaled_h = orig_h * scale
    
    focal_scaled_x = focal_x * scale
    focal_scaled_y = focal_y * scale
    
    tx = half_target_w - focal_scaled_x
    ty = half_target_h - focal_scaled_y
    
    crop_x = -tx
    crop_y = -ty
    
    return crop_x, crop_y, scale, target_w, target_h


def _crop_scales(focal_x, focal_y, orig_w, orig_h, target_w, target_h, crop_scale):
    """Return (fx, fy, s0, s_req, s_eff, w_fit, h_fit) for framing helpers."""
    eps = 1e-6
    fx = max(eps, min(float(focal_x), orig_w - eps))
    fy = max(eps, min(float(focal_y), orig_h - eps))
    aspect = target_w / target_h if target_h else 1.0

    max_half_w = min(fx, orig_w - fx)
    max_half_h = min(fy, orig_h - fy)
    h_fit = 2.0 * min(max_half_h, max_half_w / aspect)
    h_fit = max(1.0, min(h_fit, orig_h))
    w_fit = h_fit * aspect
    if w_fit > orig_w:
        w_fit = orig_w
        h_fit = w_fit / aspect

    cover = max(target_w / orig_w, target_h / orig_h)
    s0 = max(1.0, cover)
    s_fit = max(target_w / w_fit, target_h / h_fit)
    crop_scale = clamp_crop_scale(crop_scale)
    s_req = s0 / crop_scale
    s_max = s0 / MIN_CROP_SCALE
    s_req = max(s0 / MAX_CROP_SCALE, min(s_req, s_max))
    s_eff = max(s_req, s_fit)
    return fx, fy, s0, s_req, s_eff, w_fit, h_fit


def bake_crop_scale(focal_x, focal_y, orig_w, orig_h, target_w, target_h,
                    crop_scale=DEFAULT_CROP_SCALE):
    """Bake edge-forced magnification into crop_scale when s_eff > s_req."""
    orig_w = float(orig_w)
    orig_h = float(orig_h)
    target_w = float(target_w)
    target_h = float(target_h)
    if orig_w <= 0 or orig_h <= 0 or target_w <= 0 or target_h <= 0:
        return clamp_crop_scale(crop_scale)
    _fx, _fy, s0, s_req, s_eff, _w_fit, _h_fit = _crop_scales(
        focal_x, focal_y, orig_w, orig_h, target_w, target_h, crop_scale,
    )
    if s_eff <= s_req + 1e-9:
        return clamp_crop_scale(crop_scale)
    return clamp_crop_scale(s0 / s_eff)


def compute_crop_frame(focal_x, focal_y, orig_w, orig_h, target_w, target_h,
                       max_zoom=DEFAULT_MAX_ZOOM, crop_scale=DEFAULT_CROP_SCALE):
    """Return requested (x, y, w, h) centered on focal — may extend outside the image.

    Used by the Original overlay so wheel zoom always moves the white box.
    `max_zoom` is unused (kept for callers).
    """
    del max_zoom
    orig_w = float(orig_w)
    orig_h = float(orig_h)
    target_w = float(target_w)
    target_h = float(target_h)
    if orig_w <= 0 or orig_h <= 0 or target_w <= 0 or target_h <= 0:
        return (0, 0, 1, 1)

    fx, fy, _s0, s_req, _s_eff, _w_fit, _h_fit = _crop_scales(
        focal_x, focal_y, orig_w, orig_h, target_w, target_h, crop_scale,
    )
    w = max(1.0, target_w / s_req)
    h = max(1.0, target_h / s_req)
    x = fx - w / 2.0
    y = fy - h / 2.0
    return (int(round(x)), int(round(y)), int(round(w)), int(round(h)))


def compute_crop(focal_x, focal_y, orig_w, orig_h, target_w, target_h,
                 max_zoom=DEFAULT_MAX_ZOOM, crop_scale=DEFAULT_CROP_SCALE):
    """Return effective in-bounds (x, y, w, h) crop for Preview/export.

    Always centered on the focal. Large sources default to a 1:1 target-sized
    crop at crop_scale=1. When the requested frame (see compute_crop_frame)
    would leave the image, the sample shrinks to the largest centered
    target-aspect rect and render_aligned upscales it — never slides along an
    edge. `max_zoom` is unused (kept for callers).
    """
    del max_zoom
    orig_w = float(orig_w)
    orig_h = float(orig_h)
    target_w = float(target_w)
    target_h = float(target_h)
    if orig_w <= 0 or orig_h <= 0 or target_w <= 0 or target_h <= 0:
        return (0, 0, 1, 1)

    fx, fy, _s0, _s_req, s_eff, w_fit, h_fit = _crop_scales(
        focal_x, focal_y, orig_w, orig_h, target_w, target_h, crop_scale,
    )
    w = max(1.0, target_w / s_eff)
    h = max(1.0, target_h / s_eff)
    if w > w_fit + 1e-6 or h > h_fit + 1e-6:
        w, h = w_fit, h_fit

    x = fx - w / 2.0
    y = fy - h / 2.0
    # Numerical safety — size is already capped to stay centered in-bounds.
    x = min(max(x, 0.0), max(0.0, orig_w - w))
    y = min(max(y, 0.0), max(0.0, orig_h - h))
    return (int(round(x)), int(round(y)), int(round(w)), int(round(h)))


def render_aligned(img, focal, target_w, target_h, max_zoom=DEFAULT_MAX_ZOOM,
                   crop_scale=DEFAULT_CROP_SCALE):
    """Render one image to exactly (target_h, target_w).

    Crops around the focal point, then scales to the target size. Small
    sources are upscaled; large sources keep native pixels in the crop.
    """
    h, w = img.shape[:2]
    if focal is None:
        focal = (w / 2, h / 2)
    fx, fy = focal
    x, y, cw, ch = compute_crop(
        fx, fy, w, h, target_w, target_h, max_zoom, crop_scale=crop_scale,
    )
    region = img[y:y + ch, x:x + cw]
    aligned = cv2.resize(region, (target_w, target_h), interpolation=cv2.INTER_LANCZOS4)
    return aligned, False


# ---------------------------------------------------------------- Place framing
#
# Fill (above) keeps the focal at the canvas center and never leaves the image.
# Place treats the focal as an anchor point: it lands at (place_x, place_y) of the
# canvas, the image is scaled by s around it, an optional trim box masks the
# image, and canvas pixels the image does not cover are transparent.
# Same scale convention as Fill: s = s0 / crop_scale with s0 = max(1, cover).

def normalize_framing(value) -> str:
    return 'place' if str(value or '').strip().lower() == 'place' else 'fill'


def clamp_place_scale(crop_scale):
    try:
        value = float(crop_scale)
    except (TypeError, ValueError):
        value = DEFAULT_CROP_SCALE
    if not math.isfinite(value):
        value = DEFAULT_CROP_SCALE
    return max(MIN_CROP_SCALE, min(value, MAX_PLACE_SCALE))


def clamp_place(value, default=0.5):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(v):
        return default
    return max(PLACE_RANGE[0], min(v, PLACE_RANGE[1]))


def normalize_trim(trim, orig_w=None, orig_h=None):
    """[x, y, w, h] in oriented source pixels, clamped to the image; None = whole image."""
    if not trim or not isinstance(trim, (list, tuple)) or len(trim) != 4:
        return None
    try:
        x, y, w, h = (float(v) for v in trim)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (x, y, w, h)):
        return None
    if w < 0:
        x, w = x + w, -w
    if h < 0:
        y, h = y + h, -h
    if orig_w and orig_h:
        x0, y0 = max(0.0, x), max(0.0, y)
        x1, y1 = min(float(orig_w), x + w), min(float(orig_h), y + h)
        x, y, w, h = x0, y0, x1 - x0, y1 - y0
        if w >= orig_w - 0.5 and h >= orig_h - 0.5:
            return None
    if w < 2 or h < 2:
        return None
    return [round(x, 2), round(y, 2), round(w, 2), round(h, 2)]


def flip_trim(trim, orig_w, orig_h, flip_h=False, flip_v=False):
    """Trim rect in flipped image space (trims are stored unflipped, like focals)."""
    if not trim:
        return None
    x, y, w, h = trim
    if flip_h:
        x = orig_w - (x + w)
    if flip_v:
        y = orig_h - (y + h)
    return [x, y, w, h]


def place_scale(orig_w, orig_h, target_w, target_h, crop_scale=DEFAULT_CROP_SCALE) -> float:
    """Source px -> canvas px for Place framing."""
    cover = max(target_w / orig_w, target_h / orig_h) if orig_w and orig_h else 1.0
    s0 = max(1.0, cover)
    return s0 / clamp_place_scale(crop_scale)


def place_crop_scale_for(orig_w, orig_h, target_w, target_h, scale) -> float:
    """Inverse of place_scale: the crop_scale that gives canvas scale ``scale``."""
    cover = max(target_w / orig_w, target_h / orig_h) if orig_w and orig_h else 1.0
    s0 = max(1.0, cover)
    return clamp_place_scale(s0 / max(scale, 1e-9))


def place_preset_crop_scale(preset, orig_w, orig_h, target_w, target_h, trim=None) -> float:
    """crop_scale for 'fit' (whole visible image inside), 'fill' (cover) or '1:1'."""
    t = normalize_trim(trim, orig_w, orig_h)
    vw, vh = (t[2], t[3]) if t else (float(orig_w), float(orig_h))
    if preset == 'fit':
        s = min(target_w / vw, target_h / vh)
    elif preset == 'fill':
        s = max(target_w / vw, target_h / vh)
    else:
        s = 1.0
    return place_crop_scale_for(orig_w, orig_h, target_w, target_h, s)


def compute_place_rect(focal_x, focal_y, orig_w, orig_h, target_w, target_h,
                       crop_scale=DEFAULT_CROP_SCALE, place_x=0.5, place_y=0.5):
    """Source-pixel rect (x, y, w, h) that maps onto the whole canvas. May extend past the image.

    With place 0.5/0.5 this is compute_crop_frame's box (the Fill overlay)."""
    orig_w, orig_h = float(orig_w), float(orig_h)
    target_w, target_h = float(target_w), float(target_h)
    if orig_w <= 0 or orig_h <= 0 or target_w <= 0 or target_h <= 0:
        return (0.0, 0.0, 1.0, 1.0)
    fx = max(0.0, min(float(focal_x), orig_w))
    fy = max(0.0, min(float(focal_y), orig_h))
    s = place_scale(orig_w, orig_h, target_w, target_h, crop_scale)
    w = target_w / s
    h = target_h / s
    return (fx - clamp_place(place_x) * w, fy - clamp_place(place_y) * h, w, h)


def render_placed(img, focal, target_w, target_h, crop_scale=DEFAULT_CROP_SCALE,
                  place_x=0.5, place_y=0.5, trim=None):
    """Render to a (target_h, target_w, 4) BGRA canvas; alpha 0 where the image is not."""
    h_img, w_img = img.shape[:2]
    if focal is None:
        focal = (w_img / 2, h_img / 2)
    canvas = np.zeros((target_h, target_w, 4), dtype=np.uint8)
    x0, y0, rw, rh = compute_place_rect(
        focal[0], focal[1], w_img, h_img, target_w, target_h, crop_scale, place_x, place_y,
    )
    s = target_w / rw
    t = normalize_trim(trim, w_img, h_img) or [0.0, 0.0, float(w_img), float(h_img)]
    # Visible part of the (trimmed) image, in source pixels.
    vx0 = max(t[0], x0)
    vy0 = max(t[1], y0)
    vx1 = min(t[0] + t[2], x0 + rw)
    vy1 = min(t[1] + t[3], y0 + rh)
    if vx1 - vx0 <= 0 or vy1 - vy0 <= 0:
        return canvas
    # Whole source pixels; its canvas box follows from the same transform.
    sx0, sy0 = int(math.floor(vx0)), int(math.floor(vy0))
    sx1, sy1 = int(math.ceil(vx1)), int(math.ceil(vy1))
    cx0 = (sx0 - x0) * s
    cy0 = (sy0 - y0) * s
    cx1 = (sx1 - x0) * s
    cy1 = (sy1 - y0) * s
    px0, py0 = int(round(cx0)), int(round(cy0))
    pw, ph = max(1, int(round(cx1)) - px0), max(1, int(round(cy1)) - py0)
    region = img[sy0:sy1, sx0:sx1]
    if region.ndim == 2:
        region = cv2.cvtColor(region, cv2.COLOR_GRAY2BGR)
    if region.shape[2] == 3:
        region = cv2.cvtColor(region, cv2.COLOR_BGR2BGRA)
    interp = cv2.INTER_AREA if s < 1.0 else cv2.INTER_LANCZOS4
    patch = cv2.resize(region, (pw, ph), interpolation=interp)
    # Mask to the exact trim / visible edges (sub-pixel bounds rounded to canvas px).
    mx0 = int(round((vx0 - x0) * s)) - px0
    my0 = int(round((vy0 - y0) * s)) - py0
    mx1 = int(round((vx1 - x0) * s)) - px0
    my1 = int(round((vy1 - y0) * s)) - py0
    patch[:, :max(0, mx0), 3] = 0
    patch[:max(0, my0), :, 3] = 0
    patch[:, max(0, mx1):, 3] = 0
    patch[max(0, my1):, :, 3] = 0
    # Paste with clipping to the canvas.
    dx0, dy0 = max(0, px0), max(0, py0)
    dx1, dy1 = min(target_w, px0 + pw), min(target_h, py0 + ph)
    if dx1 <= dx0 or dy1 <= dy0:
        return canvas
    canvas[dy0:dy1, dx0:dx1] = patch[dy0 - py0:dy1 - py0, dx0 - px0:dx1 - px0]
    return canvas


def render_framed(img, focal, target_w, target_h, crop_scale=DEFAULT_CROP_SCALE,
                  framing=DEFAULT_FRAMING, place_x=0.5, place_y=0.5, trim=None):
    """Fill -> BGR (render_aligned, unchanged); Place -> BGRA with transparency."""
    if normalize_framing(framing) == 'place':
        return render_placed(img, focal, target_w, target_h, crop_scale, place_x, place_y, trim)
    aligned, _ = render_aligned(img, focal, target_w, target_h, crop_scale=crop_scale)
    return aligned


def crop_to_widget(crop_x, crop_y, crop_w, crop_h, img_x, img_y, disp_w, disp_h, orig_w, orig_h):
    """Map an original-pixel crop rect to widget display coordinates (pure helper)."""
    sx = disp_w / orig_w if orig_w else 1.0
    sy = disp_h / orig_h if orig_h else 1.0
    wx = img_x + crop_x * sx
    wy = img_y + crop_y * sy
    ww = crop_w * sx
    wh = crop_h * sy
    return (int(round(wx)), int(round(wy)), int(round(ww)), int(round(wh)))


def write_image(path, img, params=None) -> None:
    """``cv2.imwrite`` that raises OSError when it fails, for any name (OpenCV's own file writing
    returns False silently and on Windows garbles names outside the ANSI code page)."""
    path = Path(path)
    ok, buf = cv2.imencode(path.suffix, img, params or [])
    if not ok:
        raise OSError(f"Could not encode {path.name}")
    tmp = path.with_name(f".w{os.getpid()}-{threading.get_ident()}")   # never seen half written
    try:
        tmp.write_bytes(buf.tobytes())
        replace_when_free(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read_image(path, flags=cv2.IMREAD_UNCHANGED):
    """``cv2.imread`` for any name (see ``write_image``); None when it cannot be read or decoded."""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        return cv2.imdecode(data, flags) if data.size else None
    except (OSError, cv2.error):
        return None


def _can_judge(path) -> bool:
    """Whether a failed probe says something about the file itself: its bytes can be read and, for a
    clip, ffmpeg is there to decode it."""
    try:
        with open(path, "rb") as f:
            f.read(1)
    except OSError:
        return False
    return not is_video_path(path) or (ffmpeg_available() and shutil.which("ffprobe") is not None)


def _exif_orientation(img_path):
    if not PIL_AVAILABLE:
        return 1
    try:
        with Image.open(str(img_path)) as im:
            return int(im.getexif().get(0x0112, 1) or 1)
    except Exception:
        return 1


def _transpose_hw(img):
    if img.ndim == 3:
        return np.ascontiguousarray(np.transpose(img, (1, 0, 2)))
    return np.ascontiguousarray(np.transpose(img, (1, 0)))



def apply_user_flips(img, flip_h=False, flip_v=False):
    """Apply user flips to a BGR image (after EXIF).

    Naming matches axis of reflection (not "which way the image moves"):
    - flip_v (Flip X in the UI): reflect across the X axis → upside down (top ↔ bottom)
    - flip_h (Flip Y in the UI): reflect across the Y axis → mirror (left ↔ right)
    """
    if img is None:
        return None
    flip_h = bool(flip_h)
    flip_v = bool(flip_v)
    if flip_h and flip_v:
        return cv2.flip(img, -1)
    if flip_h:
        return cv2.flip(img, 1)
    if flip_v:
        return cv2.flip(img, 0)
    return img


def transform_focal_for_flips(fx, fy, width, height, flip_h=False, flip_v=False):
    """Map a focal from unflipped EXIF space into flipped image space.

    flip_h = Flip Y (left ↔ right); flip_v = Flip X (upside down).
    """
    fx = float(fx)
    fy = float(fy)
    if flip_h:
        fx = (float(width) - 1.0) - fx
    if flip_v:
        fy = (float(height) - 1.0) - fy
    return fx, fy


def _apply_exif_orientation(img, orientation):
    """Rotate/flip a BGR array so it matches browser (and PIL) display orientation."""
    orientation = int(orientation or 1)
    if orientation == 2:
        return cv2.flip(img, 1)
    if orientation == 3:
        return cv2.rotate(img, cv2.ROTATE_180)
    if orientation == 4:
        return cv2.flip(img, 0)
    if orientation == 5:
        return _transpose_hw(img)
    if orientation == 6:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if orientation == 7:
        return cv2.flip(_transpose_hw(img), 1)
    if orientation == 8:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return img


def _to_uint8_bgr(img):
    """Normalize OpenCV image arrays to 8-bit BGR for JPEG preview/export."""
    if img is None or not getattr(img, "size", 0):
        return None
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    elif img.ndim == 3:
        channels = img.shape[2]
        if channels == 4:
            img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
        elif channels == 2:
            img = cv2.cvtColor(img[:, :, 0], cv2.COLOR_GRAY2BGR)
        elif channels != 3:
            return None
    else:
        return None

    if img.dtype == np.uint8:
        return img

    arr = img.astype(np.float32, copy=False)
    maxv = float(arr.max()) if arr.size else 0.0
    if maxv <= 0:
        return np.zeros(img.shape[:2] + (3,), dtype=np.uint8)

    if np.issubdtype(img.dtype, np.floating):
        scale = 255.0 if maxv <= 1.0 + 1e-6 else (255.0 / maxv)
    else:
        # 10/12/14/16-bit payloads often live in uint16 containers.
        if maxv <= 255:
            scale = 1.0
        elif maxv <= 1023:
            scale = 255.0 / 1023.0
        elif maxv <= 4095:
            scale = 255.0 / 4095.0
        elif maxv <= 16383:
            scale = 255.0 / 16383.0
        else:
            scale = 255.0 / 65535.0
    return np.clip(arr * scale, 0, 255).astype(np.uint8)


def _colour_profile(img_path) -> Optional[bytes]:
    """The colour profile of an RGB picture when it is not sRGB (iPhone photos are Display P3)."""
    if not PIL_AVAILABLE:
        return None
    try:
        with Image.open(str(img_path)) as im:
            icc = im.info.get("icc_profile")
            if not icc or im.mode not in ("RGB", "RGBA"):
                return None
        name = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(BytesIO(icc)))
        return None if "srgb" in name.lower() else icc
    except Exception:
        return None


def _to_srgb(img, icc):
    """8-bit BGR pixels in the profile's colours as sRGB, as a browser (Original, Preview) shows them."""
    try:
        rgb = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        ImageCms.profileToProfile(rgb, ImageCms.ImageCmsProfile(BytesIO(icc)), ImageCms.createProfile("sRGB"),
                                  inPlace=True)
        return cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)
    except Exception as e:
        logger.warning(f"Colour profile not used: {e}")
        return img


def load_image_safely(img_path):
    """Load an image using OpenCV, with PIL fallback. Honors EXIF orientation and colour profile.

    Always returns 8-bit BGR (or None). High-bit-depth sources are scaled down
    so preview/export JPEGs are not clipped to near-white.
    """
    orientation = _exif_orientation(img_path)
    icc = _colour_profile(img_path)
    img = read_image(img_path)
    if img is not None and img.size > 0:
        img = _to_uint8_bgr(img)
        if img is not None:
            if icc:
                img = _to_srgb(img, icc)
            return _apply_exif_orientation(img, orientation), "opencv"

    if not PIL_AVAILABLE:
        return None, "failed"

    try:
        with Image.open(str(img_path)) as pil_img:
            oriented = ImageOps.exif_transpose(pil_img)
            if oriented is not None:
                pil_img = oriented
            if pil_img.mode != "RGB":
                pil_img = pil_img.convert("RGB")
            img = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
            return _to_srgb(img, icc) if icc else img, "pil"
    except Exception:
        return None, "failed"


def _exif_float(value):
    """Coerce an EXIF rational / int / tuple into a float, or None."""
    if value is None:
        return None
    try:
        if hasattr(value, "numerator") and hasattr(value, "denominator"):
            den = float(value.denominator)
            return float(value.numerator) / den if den else None
        if isinstance(value, (tuple, list)) and value:
            if len(value) >= 2 and value[1]:
                return float(value[0]) / float(value[1])
            return float(value[0])
        return float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def probe_image_meta(img_path):
    """Header-only image facts: size, DPI, format, mode, file size.

    Size follows EXIF orientation so it matches the displayed / OpenCV pixels.
    """
    path = Path(img_path)
    try:
        nbytes = path.stat().st_size if path.exists() else 0
    except OSError:
        nbytes = 0
    meta = {
        "width": 0,
        "height": 0,
        "bytes": nbytes,
        "format": (path.suffix.lstrip(".") or None),
        "mode": None,
        "dpi": None,
        "orientation": 1,
    }
    if PIL_AVAILABLE:
        try:
            with Image.open(str(path)) as im:
                w, h = im.size
                orientation = int(im.getexif().get(0x0112, 1) or 1)
                if orientation in (5, 6, 7, 8):
                    w, h = h, w
                meta["width"] = int(w)
                meta["height"] = int(h)
                meta["format"] = (im.format or meta["format"] or "").lower() or None
                meta["mode"] = im.mode
                meta["orientation"] = orientation
                dpi = im.info.get("dpi")
                if dpi:
                    dx = _exif_float(dpi[0] if isinstance(dpi, (tuple, list)) else dpi)
                    dy = _exif_float(dpi[1] if isinstance(dpi, (tuple, list)) and len(dpi) > 1 else dx)
                    if dx:
                        meta["dpi"] = [round(dx, 2), round(dy or dx, 2)]
                if meta["dpi"] is None:
                    exif = im.getexif()
                    dx = _exif_float(exif.get(282))
                    dy = _exif_float(exif.get(283))
                    unit = int(exif.get(296) or 2)
                    if dx:
                        if unit == 3:  # pixels per cm
                            dx, dy = dx * 2.54, (dy or dx) * 2.54
                        meta["dpi"] = [round(dx, 2), round((dy or dx), 2)]
                if meta["width"] > 0 and meta["height"] > 0:
                    return meta
        except Exception:
            pass
    img, _ = load_image_safely(img_path)
    if img is None or img.size == 0:
        return None
    h, w = img.shape[:2]
    if h <= 0 or w <= 0:
        return None
    meta["width"] = int(w)
    meta["height"] = int(h)
    return meta


def probe_image_size(img_path):
    """Return (width, height) from file headers without decoding pixels.

    Uses EXIF orientation so the size matches what a browser displays.
    Falls back to a full decode only if the header probe fails.
    """
    meta = probe_image_meta(img_path)
    if not meta:
        return None
    return (meta["width"], meta["height"])


def probe_video_meta_ffmpeg(video_path):
    """Probe video via ffprobe (needed for HAP and other OpenCV-hostile codecs)."""
    if not shutil.which("ffprobe"):
        return None
    path = Path(video_path)
    try:
        nbytes = path.stat().st_size if path.exists() else 0
    except OSError:
        nbytes = 0
    cmd = [
        "ffprobe", "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,avg_frame_rate,nb_frames,duration,codec_name",
        "-show_entries", "format=duration",
        "-of", "json",
        str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", check=False)
    except OSError:
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None
    streams = payload.get("streams") or []
    if not streams:
        return None
    stream = streams[0]
    width = int(stream.get("width") or 0)
    height = int(stream.get("height") or 0)
    if width <= 0 or height <= 0:
        return None
    # fps is the *average* rate (frames / duration), like OpenCV's CAP_PROP_FPS.
    # r_frame_rate is the base rate and is wrong for variable-frame-rate files.
    fps = 0.0
    for rate in (stream.get("avg_frame_rate"), stream.get("r_frame_rate")):
        try:
            if rate and "/" in str(rate):
                num, den = str(rate).split("/", 1)
                fps = float(num) / float(den) if float(den) else 0.0
            elif rate:
                fps = float(rate)
        except (TypeError, ValueError, ZeroDivisionError):
            fps = 0.0
        if math.isfinite(fps) and fps > 0:
            break
    if not math.isfinite(fps) or fps <= 0:
        fps = 30.0
    frame_count = 0
    try:
        frame_count = int(stream.get("nb_frames") or 0)
    except (TypeError, ValueError):
        frame_count = 0
    duration = None
    for src in (stream.get("duration"), (payload.get("format") or {}).get("duration")):
        try:
            if src is not None:
                duration = float(src)
                break
        except (TypeError, ValueError):
            continue
    if frame_count <= 0 and duration and duration > 0:
        frame_count = max(1, int(round(duration * fps)))
    if frame_count <= 0:
        frame_count = 1
    duration_ms = int(round(1000.0 * frame_count / fps)) if fps > 0 else 0
    codec = (stream.get("codec_name") or path.suffix.lstrip(".") or "mp4").lower()
    return {
        "width": int(width),
        "height": int(height),
        "bytes": nbytes,
        "format": codec,
        "mode": "video",
        "dpi": None,
        "orientation": 1,
        "media_kind": "video",
        "fps": float(fps),
        "frame_count": int(frame_count),
        "duration_ms": duration_ms,
        "decoder": "ffmpeg",
    }


_STREAM_FACTS_CACHE: dict = {}


def _stream_facts(path) -> dict:
    """ffprobe's facts about the video stream from the file header and its first packets (duration, height,
    color_space…, starts_hidden: it begins with frames that are never shown; {} when it cannot say),
    cached per clip."""
    key = _file_cache_key(Path(path))
    if key is None or not shutil.which("ffprobe"):
        return {}
    if key not in _STREAM_FACTS_CACHE:
        try:
            proc = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "v:0", "-of", "json", "-read_intervals", "%+#9",
                 "-show_entries", "stream=width,height,duration,color_space:packet=flags", str(path)],
                capture_output=True, encoding="utf-8", errors="replace", check=False)
            found = json.loads(proc.stdout or "{}")
            _STREAM_FACTS_CACHE[key] = {**(found.get("streams") or [{}])[0], "starts_hidden": any(
                "D" in str(p.get("flags") or "") for p in found.get("packets") or [])}
        except (OSError, ValueError):
            return {}
    return _STREAM_FACTS_CACHE[key]


def probe_video_meta(video_path):
    """Size, frame count and average rate of a clip.

    The header's frame count is wrong where frames exist that are never shown (a clip trimmed on the
    phone, in QuickTime or by splitting without re-encoding) and a guess for WebM (length x rate). When
    it does not fit the length, or the clip starts with such frames (a few of them pass for rounding), the
    frames are counted (``video_frame_times``)."""
    meta = _probe_video_header(video_path)
    if not meta or not shutil.which("ffprobe"):
        return meta
    facts = _stream_facts(video_path)
    try:
        duration = float(facts.get("duration"))
    except (TypeError, ValueError):
        duration = 0.0
    if duration and not facts.get("starts_hidden") and abs(duration * meta["fps"] - meta["frame_count"]) < 1.5:
        return meta
    times = video_frame_times(video_path)
    if not times or len(times) == meta["frame_count"]:
        return meta
    n = len(times)
    rate = (n - 1) / (times[-1] - times[0]) if n > 1 and times[-1] > times[0] else meta["fps"]
    if abs(rate - meta["fps"]) > 0.02 * meta["fps"]:
        meta["fps"] = float(rate)
    meta["frame_count"] = n
    meta["duration_ms"] = int(round(1000.0 * n / meta["fps"]))
    return meta


def _probe_video_header(video_path):
    """Probe a video with OpenCV, falling back to ffprobe for HAP / unsupported codecs."""
    path = Path(video_path)
    try:
        nbytes = path.stat().st_size if path.exists() else 0
    except OSError:
        nbytes = 0
    cap = cv2.VideoCapture(str(path))
    if cap.isOpened():
        try:
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if width <= 0 or height <= 0:
                ok, frame = cap.read()
                if ok and frame is not None:
                    height, width = frame.shape[:2]
                    frame_count = max(frame_count, 1)
            if width > 0 and height > 0:
                if frame_count <= 0:
                    frame_count = 1
                if not math.isfinite(fps) or fps <= 0:
                    fps = 30.0
                duration_ms = int(round(1000.0 * frame_count / fps)) if fps > 0 else 0
                return {
                    "width": int(width),
                    "height": int(height),
                    "bytes": nbytes,
                    "format": (path.suffix.lstrip(".") or "mp4").lower(),
                    "mode": "video",
                    "dpi": None,
                    "orientation": 1,
                    "media_kind": "video",
                    "fps": float(fps),
                    "frame_count": int(frame_count),
                    "duration_ms": int(duration_ms),
                    "decoder": "opencv",
                }
        finally:
            cap.release()
    return probe_video_meta_ffmpeg(video_path)


def probe_media_meta(path):
    """Probe image or video headers; returns None when undecodable."""
    path = Path(path)
    if is_video_path(path):
        return probe_video_meta(path)
    if is_image_path(path):
        meta = probe_image_meta(path)
        if meta is not None:
            meta = dict(meta)
            meta["media_kind"] = "image"
        return meta
    return None


# ---------------------------------------------------------------------------
# Video frames by decode index
#
# "Frame n" always means the n-th frame the decoder outputs (presentation
# order), never n / fps seconds. OpenCV's CAP_PROP_POS_FRAMES seek converts n to
# a time with the *average* rate, so on variable-frame-rate files (phone
# recordings) it lands several frames off and the error drifts along the clip;
# its reported timestamps after a seek are also unreliable with B-frames.
#
# So: read every frame's real timestamp once per clip (ffprobe packet scan, no
# decoding), and let ffmpeg seek to that exact timestamp and decode forward.
# Without ffmpeg, OpenCV decodes in order from frame 0, which is slow for late
# frames but exact.
# ---------------------------------------------------------------------------

_FRAME_TIMES_CACHE: dict = {}
_FRAME_TIMES_LOCK = threading.Lock()


def _file_cache_key(path: Path):
    try:
        st = path.stat()
        # A clip's runs are links to it: one file, read once.
        one = f"{st.st_dev}:{st.st_ino}" if st.st_nlink > 1 and st.st_ino else str(path.resolve())
        return (one, st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _frame_times_ffprobe(path: Path) -> Optional[list]:
    """Times of every video frame in output order, in seconds from the file start.

    "File start" is the container's start time, which is what ffmpeg's input
    ``-ss`` counts from.
    """
    if not shutil.which("ffprobe"):
        return None
    cmd = [
        "ffprobe", "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "format=start_time:packet=pts_time,dts_time,flags",
        "-of", "json",
        str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", check=False)
    except OSError:
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None
    times = []
    for pkt in payload.get("packets") or []:
        if "D" in str(pkt.get("flags") or ""):
            continue  # discarded by the container's edit list; never output
        t = pkt.get("pts_time")
        if t in (None, "N/A"):
            t = pkt.get("dts_time")
        try:
            tf = float(t)
        except (TypeError, ValueError):
            continue
        if math.isfinite(tf):
            times.append(tf)
    if not times:
        return None
    times.sort()  # packets arrive in decode order; frames come out in pts order
    try:
        start = float((payload.get("format") or {}).get("start_time"))
    except (TypeError, ValueError):
        start = None
    if start is None or not math.isfinite(start):
        start = times[0]
    return [t - start for t in times]


def video_frame_times(path) -> Optional[list]:
    """Cached per clip: element n is frame n's time in seconds from the file start."""
    path = Path(path)
    key = _file_cache_key(path)
    if key is None:
        return None
    with _FRAME_TIMES_LOCK:
        if key in _FRAME_TIMES_CACHE:
            return _FRAME_TIMES_CACHE[key]
    times = _frame_times_ffprobe(path)
    with _FRAME_TIMES_LOCK:
        _FRAME_TIMES_CACHE[key] = times
    return times


def _ffmpeg_seek_seconds(times: list, n: int) -> float:
    """Input ``-ss`` whose first output frame is frame n.

    ffmpeg decodes from the keyframe before ``-ss`` and drops frames earlier than
    it, so aim halfway between frame n-1 and frame n.
    """
    if n <= 0:
        return 0.0
    return max(0.0, times[n] - (times[n] - times[n - 1]) / 2.0)


def _read_exact(stream, size: int) -> bytes:
    chunks = []
    while size > 0:
        b = stream.read(size)
        if not b:
            break
        chunks.append(b)
        size -= len(b)
    return b"".join(chunks)


def _read_ppm_frame(stream) -> Optional[np.ndarray]:
    """Read one binary PPM (P6) frame from an ffmpeg image2pipe stream."""
    fields = []
    token = b""
    while len(fields) < 4:
        c = stream.read(1)
        if not c:
            return None
        if c == b"#":
            while c not in (b"\n", b""):
                c = stream.read(1)
            continue
        if c.isspace():
            if token:
                fields.append(token)
                token = b""
            continue
        token += c
    if fields[0] != b"P6":
        return None
    w, h, maxval = int(fields[1]), int(fields[2]), int(fields[3])
    if maxval > 255:
        return None
    buf = _read_exact(stream, w * h * 3)
    if len(buf) < w * h * 3:
        return None
    rgb = np.frombuffer(buf, dtype=np.uint8).reshape((h, w, 3))
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def _yuv_matrix(width, height) -> str:
    """The colour matrix players assume for a clip of this size that does not say."""
    return "bt709" if width >= 1280 or height > 576 else "smpte170m"


# ffmpeg's own choice rounds down on both ways between a clip's colours and RGB: a grey 2 of 255 too dark each time.
_EXACT = "flags=accurate_rnd+full_chroma_int+bicubic"


def iter_video_frames_ffmpeg(path, start, end, fit=None):
    """Yield BGR frames start..end inclusive (decode index) from one ffmpeg pipe.

    Frames are PPM so the size comes from ffmpeg itself (rotation metadata can
    swap width and height). HAP-safe. Yields fewer frames if the clip ends early
    or ffmpeg fails. ``fit``: no side longer than this.
    """
    path = Path(path)
    if not ffmpeg_available():
        return
    start = max(0, int(start))
    end = max(start, int(end))
    count = end - start + 1
    times = video_frame_times(path)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error"]
    filters = []
    if times and start < len(times):
        cmd += ["-ss", f"{_ffmpeg_seek_seconds(times, start):.6f}", "-i", str(path), "-map", "0:v:0"]
    else:
        # No timestamp table: count decoded frames instead (exact, decodes from 0).
        cmd += ["-i", str(path), "-map", "0:v:0"]
        filters.append(f"select=gte(n\\,{start})")
    facts = _stream_facts(path)
    untagged_hd = facts and facts.get("color_space") in (None, "unknown") \
        and _yuv_matrix(facts.get("width") or 0, facts.get("height") or 0) == "bt709"
    # ffmpeg itself would take an HD clip that does not say for SD
    smaller = f"w='min({int(fit)},iw)':h='min({int(fit)},ih)':force_original_aspect_ratio=decrease:" if fit else ""
    filters.append(f"scale={smaller}{'in_color_matrix=bt709:' if untagged_hd else ''}{_EXACT}")
    cmd += [
        "-vf", ",".join(filters),
        "-fps_mode", "passthrough",
        "-frames:v", str(count),
        "-pix_fmt", "rgb24",   # 10-bit clips (iPhone HDR, ProRes) would come as 16-bit PPM
        "-f", "image2pipe", "-vcodec", "ppm",
        "pipe:1",
    ]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        return
    try:
        for _ in range(count):
            frame = _read_ppm_frame(proc.stdout)
            if frame is None:
                break
            yield _to_uint8_bgr(frame)
    finally:
        try:
            proc.stdout.close()
        except Exception:
            pass
        if proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass
        proc.wait()


def iter_video_frames_opencv(path, start, end, fit=None):
    """Yield BGR frames start..end inclusive by decoding in order from frame 0."""
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return
    try:
        for _ in range(max(0, int(start))):
            if not cap.grab():
                return
        for _ in range(max(0, int(end) - int(start) + 1)):
            ok, frame = cap.read()
            if not ok or frame is None or frame.size == 0:
                return
            small = min(1.0, fit / max(frame.shape[:2])) if fit else 1.0
            if small < 1.0:
                frame = cv2.resize(frame, None, fx=small, fy=small, interpolation=cv2.INTER_AREA)
            yield _to_uint8_bgr(frame)
    finally:
        cap.release()


def iter_video_frames(path, start, end, fit=None):
    """Yield (index, BGR frame or None) for frames start..end inclusive, decoded in order.

    One decoder and at most one seek, so frame k is decoded frame start + k even on
    variable-frame-rate files; also far faster than a seek per frame. Uses ffmpeg
    when installed (HAP-safe), else OpenCV from frame 0.
    """
    path = Path(path)
    start = max(0, int(start))
    end = max(start, int(end))
    i = start
    for frame in iter_video_frames_ffmpeg(path, start, end, fit):
        yield i, frame
        i += 1
    if i == start:
        for frame in iter_video_frames_opencv(path, start, end, fit):
            yield i, frame
            i += 1
    while i <= end:
        yield i, None
        i += 1


def extract_video_frame_ffmpeg(path, frame_idx, fps=None, width=None, height=None) -> Optional[np.ndarray]:
    """Decode frame ``frame_idx`` (decode index) with ffmpeg. Returns BGR uint8 or None."""
    for frame in iter_video_frames_ffmpeg(path, frame_idx, frame_idx):
        return frame
    return None


def extract_video_frame(path, frame_idx) -> Optional[np.ndarray]:
    """Return frame ``frame_idx`` (the n-th decoded frame) as BGR uint8, or None."""
    path = Path(path)
    frame_idx = max(0, int(frame_idx))
    frame = extract_video_frame_ffmpeg(path, frame_idx)
    if frame is not None:
        return frame
    for frame in iter_video_frames_opencv(path, frame_idx, frame_idx):
        return frame
    return None


def default_video_range(frame_count: int):
    """Return (in_frame, out_frame, work_frame) defaults for a clip."""
    n = max(1, int(frame_count))
    in_f = 0
    out_f = n - 1
    work_f = n // 2
    return in_f, out_f, work_f


def normalize_ease(ease) -> str:
    e = str(ease or DEFAULT_KEYFRAME_EASE).lower().strip()
    return e if e in KEYFRAME_EASES else DEFAULT_KEYFRAME_EASE


def apply_ease(t: float, ease: str = DEFAULT_KEYFRAME_EASE) -> float:
    """Map linear t in [0,1] through a named ease curve."""
    t = max(0.0, min(1.0, float(t)))
    ease = normalize_ease(ease)
    if ease == "linear":
        return t
    if ease == "ease-in":
        return t * t
    if ease == "ease-out":
        return 1.0 - (1.0 - t) * (1.0 - t)
    if t < 0.5:
        return 2.0 * t * t
    return 1.0 - ((-2.0 * t + 2.0) ** 2) / 2.0


def _normalize_keyframe(kf, in_f=None, out_f=None) -> Optional[dict]:
    if not isinstance(kf, dict):
        return None
    try:
        frame = int(kf.get("frame"))
        fx = float(kf.get("focal_x"))
        fy = float(kf.get("focal_y"))
    except (TypeError, ValueError):
        return None
    if in_f is not None and out_f is not None:
        if frame < int(in_f) or frame > int(out_f):
            return None
    out = {
        "frame": frame,
        "focal_x": fx,
        "focal_y": fy,
        "crop_scale": clamp_place_scale(kf.get("crop_scale", DEFAULT_CROP_SCALE)),
        "ease": normalize_ease(kf.get("ease")),
    }
    # Place framing: where the focal sits on the canvas (only stored when given).
    if kf.get("place_x") is not None or kf.get("place_y") is not None:
        out["place_x"] = clamp_place(kf.get("place_x", 0.5))
        out["place_y"] = clamp_place(kf.get("place_y", 0.5))
    return out


def normalize_keyframes(raw, in_f=None, out_f=None) -> list:
    """Dedupe by frame (last wins), clamp to [in,out], sort ascending."""
    by_frame = {}
    for item in raw or []:
        kf = _normalize_keyframe(item, in_f=in_f, out_f=out_f)
        if kf is None:
            continue
        by_frame[kf["frame"]] = kf
    return [by_frame[f] for f in sorted(by_frame)]


def interpolate_from_keyframes(keyframes, frame) -> Optional[tuple]:
    """Return (fx, fy, crop_scale) at frame, or None if no keyframes."""
    kfs = normalize_keyframes(keyframes)
    if not kfs:
        return None
    frame = int(frame)
    if frame <= kfs[0]["frame"]:
        k = kfs[0]
        return (k["focal_x"], k["focal_y"], k["crop_scale"])
    if frame >= kfs[-1]["frame"]:
        k = kfs[-1]
        return (k["focal_x"], k["focal_y"], k["crop_scale"])
    for i in range(len(kfs) - 1):
        a, b = kfs[i], kfs[i + 1]
        if a["frame"] <= frame <= b["frame"]:
            span = max(1, b["frame"] - a["frame"])
            t = apply_ease((frame - a["frame"]) / span, a.get("ease"))
            fx = a["focal_x"] + (b["focal_x"] - a["focal_x"]) * t
            fy = a["focal_y"] + (b["focal_y"] - a["focal_y"]) * t
            cs = a["crop_scale"] + (b["crop_scale"] - a["crop_scale"]) * t
            return (fx, fy, clamp_place_scale(cs))
    k = kfs[-1]
    return (k["focal_x"], k["focal_y"], k["crop_scale"])


def interpolate_place_from_keyframes(keyframes, frame, default=(0.5, 0.5)) -> tuple:
    """(place_x, place_y) at frame, with the same hold / left-ease rules. Keys without a
    place use ``default``."""
    kfs = normalize_keyframes(keyframes)
    if not kfs:
        return default

    def _p(k):
        return (k.get("place_x", default[0]), k.get("place_y", default[1]))

    frame = int(frame)
    if frame <= kfs[0]["frame"]:
        return _p(kfs[0])
    if frame >= kfs[-1]["frame"]:
        return _p(kfs[-1])
    for i in range(len(kfs) - 1):
        a, b = kfs[i], kfs[i + 1]
        if a["frame"] <= frame <= b["frame"]:
            span = max(1, b["frame"] - a["frame"])
            t = apply_ease((frame - a["frame"]) / span, a.get("ease"))
            (ax, ay), (bx, by) = _p(a), _p(b)
            return (ax + (bx - ax) * t, ay + (by - ay) * t)
    return _p(kfs[-1])


# ---------------------------------------------------------------- stills from a clip
# Ported to web/src/engine/stills.js (tests/test_video_stills.py checks both agree).

STILLS_MAX = 300            # stills per run
STILLS_EVERY_DEFAULT = 12
STILL_PLACES = ("in_place", "after", "start", "middle", "end", "position", "spread")
STILL_JPEG_QUALITY = 95


def still_origin(data) -> dict:
    """``from_clip`` / ``from_frame`` (the clip and frame a still was taken from) out of an entry or
    framing dict, when both are there and sound."""
    if not isinstance(data, dict):
        return {}
    clip, frame = data.get("from_clip"), data.get("from_frame")
    if not isinstance(clip, str) or not clip or isinstance(frame, bool):
        return {}
    try:
        frame = int(frame)
    except (TypeError, ValueError):
        return {}
    return {"from_clip": clip, "from_frame": frame} if frame >= 0 else {}


# ---------------------------------------------------------------- runs of a clip
# A run is a piece of a clip with an entry of its own (the phone's Weave makes them): a video entry whose
# ``from_clip`` names the whole clip, its master. The phone sends the master once and its runs without files.

def run_origin(data) -> dict:
    """``from_clip`` (the master) out of a video entry or framing dict; ``from_frame`` too when the file holds only
    a part of the master: the master's frame that is its frame 0."""
    if not isinstance(data, dict):
        return {}
    clip, frame = data.get("from_clip"), data.get("from_frame")
    if not isinstance(clip, str) or not clip:
        return {}
    part = isinstance(frame, int) and not isinstance(frame, bool) and frame >= 0
    return {"from_clip": clip, **({"from_frame": frame} if part else {})}


def _link_file(src: Path, dest: Path) -> None:
    """``dest`` as the same file as ``src``: a link where the disk has them (Windows gives symbolic ones only to
    developers, so a hard link there), else a copy, if there is room."""
    if dest.is_symlink():   # its file is gone: the working directory moved
        dest.unlink()
    try:
        os.symlink(os.path.relpath(src.resolve(), dest.parent.resolve()), dest)
        return
    except (OSError, ValueError):   # ValueError: on another drive
        pass
    try:
        os.link(src, dest)
        return
    except OSError:
        pass
    if montage_tags.is_online_only(src):
        raise OSError(f"{src.name} is only online")
    if src.stat().st_size + (200 << 20) > shutil.disk_usage(dest.parent).free:
        raise OSError(errno.ENOSPC, "not enough room")
    tmp = dest.with_name(f".{dest.name}.tmp{os.getpid()}")
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def link_runs(media_folder, extra_folder, data) -> dict:
    """Give every run in focal_points.json's ``data`` that has no file yet one in ``extra_folder``: a link to its
    master in ``media_folder``. Returns ``{linked: [names], missing: [names]}``; missing = no master here, or no
    room for a copy. The names come from a file someone sent, so only plain file names are used."""
    report = {"linked": [], "missing": []}
    if not isinstance(data, dict):
        return report
    runs = {name: run_origin(e) for name, e in data.items()
            if is_entry_key(name) and is_video_path(name) and isinstance(e, dict)}
    runs = {name: origin for name, origin in runs.items() if origin}
    if not runs:
        return report
    extra = Path(extra_folder)
    masters = {f.name: f for f in Path(media_folder).iterdir() if f.is_file()}
    here = {folded(n) for n in masters}
    if extra.is_dir():
        here |= {folded(f.name) for f in extra.iterdir() if f.is_file()}
    fix = spelled_as(masters)
    for name, origin in runs.items():
        if folded(name) in here:
            continue
        master = masters.get(fix(origin["from_clip"]))
        plain = not re.search(r'[\x00-\x1f/\\:*?"<>|]', name) and not name.startswith(".")
        if master is None or not is_video_path(master) or not plain or "from_frame" in origin:
            report["missing"].append(name)
            continue
        try:
            extra.mkdir(parents=True, exist_ok=True)
            _link_file(master, extra / name)
        except OSError as e:
            logger.warning(f"{name} not linked to {master.name}: {e}")
            report["missing"].append(name)
            continue
        here.add(folded(name))
        report["linked"].append(name)
    return report


class StillsError(ValueError):
    """Stills could not be made (or undone); the message says why, in plain words."""


def _round_half_up(x: float) -> int:
    """JavaScript's Math.round for the values used here (Python's round() rounds half to even)."""
    return int(math.floor(x + 0.5))


def normalize_section(section, frame_count: int, default_from: int = 0, default_to=None) -> dict:
    """One section of a stills run, clamped to the clip: ``{from, to, every | count, place,
    position?}``. ``from`` > ``to`` swap. Without ``every`` / ``count``: every 12 frames."""
    if not isinstance(section, dict):
        raise StillsError("A section must be an object")
    last = max(0, int(frame_count) - 1)
    if default_to is None:
        default_to = last

    def _int(key, default):
        v = section.get(key, default)
        try:
            return int(v)
        except (TypeError, ValueError):
            raise StillsError(f"{key} must be a whole number") from None

    a = max(0, min(last, _int("from", default_from)))
    b = max(0, min(last, _int("to", default_to)))
    if a > b:
        a, b = b, a
    out = {"from": a, "to": b}
    if section.get("count") not in (None, ""):
        out["count"] = max(1, _int("count", 1))
    else:
        out["every"] = max(1, _int("every", STILLS_EVERY_DEFAULT))
    place = str(section.get("place") or "after")
    if place not in STILL_PLACES:
        raise StillsError(f"Unknown place {place!r}")
    out["place"] = place
    if place == "position":
        out["position"] = max(1, _int("position", 1))
    return out


def section_frames(section) -> list:
    """The frames one section takes: every N frames from ``from`` to ``to`` (both included when
    the step lands on it), or N stills spread evenly from ``from`` to ``to``."""
    a, b = int(section["from"]), int(section["to"])
    if a > b:
        a, b = b, a
    if section.get("count") is not None:
        n = max(1, int(section["count"]))
        if n == 1 or a == b:
            return [a]
        return sorted({a + _round_half_up(i * (b - a) / (n - 1)) for i in range(n)})
    step = max(1, int(section.get("every") or STILLS_EVERY_DEFAULT))
    return list(range(a, b + 1, step))


def still_holds(section, frames, fps) -> list:
    """Hold of each still (``hold_frames``, 60 fps): the gap to the section's next still,
    ``round(gap / fps · 60)`` clamped 1–600. The last still holds the step (with a count: the
    previous gap; one still alone: the section's length)."""
    fps = float(fps) if fps and float(fps) > 0 else 30.0
    gaps = [frames[i + 1] - frames[i] for i in range(len(frames) - 1)]
    if section.get("count") is None:
        last = max(1, int(section.get("every") or STILLS_EVERY_DEFAULT))
    elif gaps:
        last = gaps[-1]
    else:
        last = int(section["to"]) - int(section["from"]) + 1
    gaps.append(last)
    lo, hi = HOLD_RANGE
    return [max(lo, min(hi, _round_half_up(g / fps * HOLD_FPS))) for g in gaps]


def place_stills(order, clip_name, groups, keep_clip=True) -> list:
    """The set's new order (names) with each group of stills placed.

    ``groups``: ``[{names, place, position?}]`` in section order. Start, Middle, End and
    Position count in the set as it was before the stills (``order``, with the clip); groups
    aimed at the same spot keep the sections' order. In place: where the clip is (a kept clip
    stays right after its stills). After the clip: right after it. Spread across the set: evenly
    from the first place to the last, the set's other pictures between them. Without
    ``keep_clip`` the clip leaves the order."""
    order = list(order)
    n = len(order)
    ci = order.index(clip_name) if clip_name in order else n
    base = order if keep_clip or clip_name not in order else [x for x in order if x != clip_name]

    def to_base(g):  # a gap in the order before → the same gap once the clip has left
        g = max(0, min(n, int(g)))
        return g - 1 if (base is not order and g > ci) else g

    buckets: dict = {}
    for grp in groups:
        names = list(grp.get("names") or [])
        place = grp.get("place") or "after"
        if place == "spread":
            m, nb = len(names), len(base)
            for j, name in enumerate(names):
                g = nb // 2 if m == 1 else _round_half_up(j * nb / (m - 1))
                buckets.setdefault(g, []).append(name)
            continue
        if place == "in_place":
            g = to_base(ci)
        elif place == "start":
            g = 0
        elif place == "middle":
            g = to_base(n // 2)
        elif place == "end":
            g = len(base)
        elif place == "position":
            g = to_base(int(grp.get("position") or 1) - 1)
        else:  # after the clip
            g = to_base(ci + 1)
        buckets.setdefault(g, []).extend(names)
    out = []
    for g in range(len(base) + 1):
        out.extend(buckets.get(g, []))
        if g < len(base):
            out.append(base[g])
    return out


class FocalPointAlignerCore:
    """
    Core Focal Point Aligner - all processing logic without UI.
    """
    
    def __init__(self, config: dict = None):
        """
        Initialize the Focal Point Aligner Core.
        
        Args:
            config: Dictionary containing:
                - input_folder: Path to input images
                - output_folder: Path for output (optional, defaults to input_aligned)
                - target_width: Target width for aligned images (optional, default 2560)
                - target_height: Target height for aligned images (optional, default 1440)
        """
        if config is None:
            config = {}
        self._config = dict(config)
        # "copy": exports go to output_folder. "in_place": exports replace the media in
        # input_folder, numbered in order (see export_in_place).
        self.export_mode = normalize_export_mode(config.get('export_mode'))
        # Set by an in-place export: original file name of each numbered file, and when.
        self.original_names: dict = {}
        self.in_place_exported = None
        
        self.input_folder = Path(config.get('input_folder', '.'))
        # State (focal_points.json, cache, montage.json, extra media such as duplicates)
        # lives in state_folder. When it differs from input_folder the source folder is
        # treated as read-only: discard/duplicate/split never move, copy into or rename it.
        state = config.get('state_folder')
        self.state_folder = Path(state) if state else self.input_folder
        self.virtual_media = self.state_folder.resolve() != self.input_folder.resolve()
        if self.virtual_media:
            self.state_folder.mkdir(parents=True, exist_ok=True)
        self.extra_media_folder = (
            self.state_folder / "media" if self.virtual_media else self.input_folder
        )
        # Montage tags (montage.json) live with the media, where Montage reads and writes them,
        # also in a working directory: it is the one file the Aligner writes beside the originals.
        self.sidecar_folder = self.input_folder
        settled = self._settle_in_place()   # a Work in place run that was stopped
        if self.virtual_media:
            try:  # tags kept in the state folder by v0.5-v0.6 move to the media folder once
                moved = montage_tags.move_sidecar(self.state_folder, self.input_folder)
                if moved == "merged":
                    logger.info(f"Tags moved from {self.state_folder} into {self.input_folder}/montage.json")
            except (montage_tags.SidecarError, OSError) as e:
                logger.warning(f"Tags not moved to the media folder: {e}")
            self._link_runs()
            self._move_stray_tags()
        
        default_output = self.input_folder.parent / f"{self.input_folder.name}_aligned"
        self.output_folder = Path(config.get('output_folder', default_output))
        if self.export_mode != "in_place":  # in place never writes there
            self.output_folder.mkdir(parents=True, exist_ok=True)
        
        self.target_width = config.get('target_width', 2560)
        self.target_height = config.get('target_height', 1440)
        self.max_zoom = config.get('max_zoom', DEFAULT_MAX_ZOOM)
        
        self.cache_root = self.state_folder / CACHE_DIR_NAME
        self.thumb_folder = self.cache_root / "thumbs"
        self.preview_cache_folder = self.cache_root / "previews"
        # Legacy sibling preview folders (kept as aliases; new writes go to cache).
        self.preview_landscape_folder = self.preview_cache_folder
        self.preview_portrait_folder = self.preview_cache_folder
        self._drop_dark_clip_pictures()
        
        self.json_path = self.state_folder / "focal_points.json"
        legacy_json = self.output_folder / "focal_points.json"
        # One-time migrate: older sessions wrote focals next to aligned output.
        if not self.virtual_media and not self.json_path.exists() and legacy_json.exists():
            try:
                shutil.copy2(legacy_json, self.json_path)
            except Exception as e:
                logger.warning(f"Could not migrate focal_points.json from output: {e}")
        
        self.alignment_mode = None
        self.preview_state = {}
        self.discarded = set()
        # Saved entries of discarded files, so Restore brings their focal / framing back.
        self.discarded_entries: dict = {}
        # Keys other tools wrote (DepthSeg's _depthseg_focus, unknown _meta or per-file keys): kept on save.
        self.foreign_top: dict = {}
        self.foreign_meta: dict = {}
        self.foreign_entry: dict = {}
        # Entries of files not in this folder (not synced yet, unreadable, moved away for now): kept as
        # they are, with their places in the order and the slots ({list: {name: the name before it}}).
        self.foreign_orphans: dict = {}
        self.absent_places: dict = {}
        # focal_points.json as last read / written (stamp + content): a different stamp at save time
        # means another program wrote it, so the save merges instead of overwriting.
        self._disk_stamp = None
        self._disk_data: dict = {}
        # Last merge with such a change, for the UI ({n, at, text, writer, taken, conflicts, kept}).
        self.external_merge = None
        # The file's format version (file_versions): another major version is read but never
        # written over (write_refused says why); a newer minor one is kept on save (version_note).
        self.write_refused: Optional[str] = None
        self.version_note: Optional[str] = None
        self._file_version = None

        if self.json_path.exists():
            try:
                data = json.loads(read_when_free(self.json_path).decode("utf-8"))
                if "alignment_mode" in data and data["alignment_mode"]:
                    self.alignment_mode = data["alignment_mode"]
                if "preview_state" in data:
                    self.preview_state = data["preview_state"]
                if isinstance(data.get("discarded"), list):
                    self.discarded = {n for n in data["discarded"] if isinstance(n, str)}
            except:
                pass
        
        self.image_files = self._discover_media()
        
        self.invalid_images = set()
        self.image_dimensions = {}
        self.image_meta = {}
        self.video_meta = {}  # idx -> {fps, frame_count, duration_ms, ...}
        self.in_frames = {}
        self.out_frames = {}
        self.work_frames = {}
        self.keyframes = {}  # idx -> list[{frame, focal_x, focal_y, crop_scale, ease}]
        self._validate_and_discard_images()
        
        if not self.image_files:
            staging = self.input_folder / IN_PLACE_STAGING
            if staging.is_dir() and any(f.suffix.lower() in MEDIA_EXTENSIONS for f in staging.iterdir()):
                raise in_place.InPlaceStopped(in_place.by_hand(staging))
            raise ValueError(f"No media files found in {self.input_folder}")
        
        self.current_idx = 0
        self.focal_points = {}
        self.completed = set()
        self.auto_center_flags = {}
        self.crop_scales = {}
        self.flip_h = {}
        self.flip_v = {}
        self.framing = {}  # idx -> {framing, place_x, place_y, trim, hold_frames}
        self.default_framing = DEFAULT_FRAMING
        
        self.preview_dirty = set()
        self._cancel_preview_generation = False
        self._preview_generation_lock = threading.Lock()
        # Saves come from the request thread and from preview threads: one at a time.
        self._save_lock = threading.RLock()

        # Arrangement history: "original" + "1".."6" filename lists
        self.arrangements = {}
        self.arrangement_active = "original"
        self.arrangement_reversed = {}  # slot -> bool (Reverse button lit state)
        self.arrangement_methods = {}  # slot -> "color"|"depth"|"lead"|"faces"|"manual"
        self.arrangement_modified = {}  # slot -> bool (manual tweak after AutoArrange)
        self._arrange_draft = None  # pending manual order while on Arrange tab
        self._stills_undo: dict = {}  # token -> how to take back one stills run (undo_stills)
        
        self.load_focal_points()
        self._ensure_video_ranges()

        if "original" not in self.arrangements:
            self.arrangements["original"] = [f.name for f in self.image_files]
            self.arrangement_active = "original"
        else:
            self._sync_arrangements_with_files()
        self._part_from_discarded()
        
        if self.image_files:
            for idx, img_file in enumerate(self.image_files):
                if not self.preview_path(img_file, "landscape").exists():
                    self.preview_dirty.add(idx)
            w, h = self.image_dimensions.get(0, (2560, 1440))
            self.ref_w, self.ref_h = w, h
        else:
            self.ref_h, self.ref_w = 1440, 2560
        if settled:
            self._note_external_merge(settled["note"], {})
    
    def is_video(self, idx) -> bool:
        if not (0 <= idx < len(self.image_files)):
            return False
        return is_video_path(self.image_files[idx])

    def media_kind(self, idx) -> str:
        return "video" if self.is_video(idx) else "image"

    def _sync_arrangements_with_files(self):
        """Append newly discovered files (e.g. videos) into arrangement slots.

        Persisted `order` / `arrangements.original` from an images-only session
        must pick up media added later without dropping the saved order.
        """
        names = [f.name for f in self.image_files]
        name_set = set(names)
        for slot, slot_names in list(self.arrangements.items()):
            if not isinstance(slot_names, list):
                continue
            kept = [n for n in slot_names if n in name_set]
            missing = [n for n in names if n not in kept]
            if missing or len(kept) != len(slot_names):
                self.arrangements[slot] = kept + missing

    def _ensure_video_ranges(self):
        """Fill/clamp in/out/work frames for every video; re-probe if needed."""
        for idx, img_file in enumerate(self.image_files):
            if not is_video_path(img_file):
                continue
            meta = self.image_meta.get(img_file.name)
            if not meta or not meta.get("frame_count"):
                meta = probe_video_meta(img_file)
                if meta:
                    self.image_meta[img_file.name] = meta
                    self.image_dimensions[idx] = (meta["width"], meta["height"])
            if not meta:
                continue
            self.video_meta[idx] = {
                "fps": float(meta.get("fps") or 30.0),
                "frame_count": int(meta.get("frame_count") or 1),
                "duration_ms": int(meta.get("duration_ms") or 0),
            }
            n = max(1, int(self.video_meta[idx]["frame_count"]))
            din, dout, dwork = default_video_range(n)
            if idx not in self.in_frames:
                self.in_frames[idx] = din
            if idx not in self.out_frames:
                self.out_frames[idx] = dout
            if idx not in self.work_frames:
                self.work_frames[idx] = dwork
            self.in_frames[idx] = max(0, min(int(self.in_frames[idx]), n - 1))
            self.out_frames[idx] = max(self.in_frames[idx], min(int(self.out_frames[idx]), n - 1))
            self.work_frames[idx] = max(
                self.in_frames[idx],
                min(int(self.work_frames[idx]), self.out_frames[idx]),
            )

    def work_frame_for(self, idx) -> int:
        if idx in self.work_frames:
            return int(self.work_frames[idx])
        if idx in self.in_frames:
            return int(self.in_frames[idx])
        return 0

    def load_media_bgr(self, idx, frame_idx=None):
        """Load image pixels or a video frame as BGR uint8."""
        if not (0 <= idx < len(self.image_files)):
            return None
        path = self.image_files[idx]
        if is_video_path(path):
            if frame_idx is None:
                frame_idx = self.work_frame_for(idx)
            return extract_video_frame(path, frame_idx)
        img, _ = load_image_safely(path)
        return img

    def frame_cache_path(self, img_file, frame_idx) -> Path:
        frames_dir = self.cache_root / "frames"
        # `_e` = exact colours; up to 0.8.2 `_d`, slightly too dark (see `_drop_dark_clip_pictures`).
        return frames_dir / f"{self._cache_name(img_file)}_e{int(frame_idx)}.jpg"

    def _drop_dark_clip_pictures(self):
        """Delete the clip frames and thumbnails that versions up to 0.8.2 left in the cache: they are
        too dark and no longer used. (An old preview goes when the new one is drawn.)"""
        for folder, old in ((self.cache_root / "frames", r"_d\d+\.jpg"), (self.thumb_folder, r"_vd\d+\.jpg")):
            try:
                names = os.listdir(folder)
            except OSError:
                continue
            for name in names:
                if re.search(old + "$", name):
                    try:
                        (folder / name).unlink()
                    except OSError:
                        pass   # being shown on Windows: the next time

    def positions_of(self, names) -> list:
        """Where the pictures called ``names`` are now; None for one that is not in the set."""
        here = {f.name: i for i, f in enumerate(self.image_files)}
        spelled = spelled_as(here)
        return [here.get(spelled(name)) for name in names]

    def position_of(self, name):
        for i, f in enumerate(self.image_files):
            if f.name == name:
                return i
        return self.positions_of([name])[0]   # as another computer spells it

    def _work_frame_of(self, img_file) -> int:
        idx = self.position_of(Path(img_file).name)
        return 0 if idx is None else int(self.work_frame_for(idx))

    def ensure_frame_jpeg(self, idx, frame_idx=None):
        """Return a cached JPEG path for a video frame (or image itself)."""
        if not (0 <= idx < len(self.image_files)):
            return None
        return self.frame_jpeg_of(self.image_files[idx], frame_idx)

    def frame_jpeg_of(self, img_file, frame_idx=None):
        """``ensure_frame_jpeg`` for a file: its place may change meanwhile."""
        if not is_video_path(img_file):
            return img_file
        if frame_idx is None:
            frame_idx = self._work_frame_of(img_file)
        frame_idx = int(frame_idx)
        path = self.frame_cache_path(img_file, frame_idx)
        if path.exists():
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        frame = extract_video_frame(img_file, frame_idx)
        if frame is None:
            return None
        write_image(path, frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
        return path

    def set_video_range(self, idx, in_frame=None, out_frame=None, work_frame=None):
        """Update in/out/work frames for a video index. Returns True on success."""
        if not self.is_video(idx):
            return False
        self._ensure_video_ranges()
        n = int(self.video_meta.get(idx, {}).get("frame_count") or 1)
        n = max(1, n)
        old_in = int(self.in_frames.get(idx, 0))
        old_out = int(self.out_frames.get(idx, n - 1))
        cur_in = old_in
        cur_out = old_out
        cur_work = int(self.work_frames.get(idx, cur_in))
        if in_frame is not None:
            cur_in = max(0, min(int(in_frame), n - 1))
        if out_frame is not None:
            cur_out = max(0, min(int(out_frame), n - 1))
        if cur_out < cur_in:
            cur_out = cur_in
        if work_frame is not None:
            cur_work = int(work_frame)
        cur_work = max(cur_in, min(cur_work, cur_out))
        prev_work = self.work_frames.get(idx)
        self.in_frames[idx] = cur_in
        self.out_frames[idx] = cur_out
        self.work_frames[idx] = cur_work
        self._clamp_keyframes_to_trim(idx, old_in=old_in, old_out=old_out)
        # Always refresh display focal from keyframes when seeking / trimming so
        # the UI shows that frame's focal — not the last-saved top-level point.
        if self.keyframes_for(idx):
            self._sync_display_focal_from_keyframes(idx)
        if prev_work != cur_work:
            thumb = self.thumb_path(self.image_files[idx])
            if thumb.exists():
                try:
                    thumb.unlink()
                except OSError:
                    pass
            self.preview_dirty.add(idx)
        self.save_focal_points()
        return True


    def _trim_bounds(self, idx):
        n = max(1, int(self.video_meta.get(idx, {}).get("frame_count") or 1))
        din, dout, _ = default_video_range(n)
        in_f = int(self.in_frames.get(idx, din))
        out_f = int(self.out_frames.get(idx, dout))
        return in_f, out_f

    def keyframes_for(self, idx) -> list:
        if not self.is_video(idx):
            return []
        in_f, out_f = self._trim_bounds(idx)
        return normalize_keyframes(self.keyframes.get(idx) or [], in_f=in_f, out_f=out_f)

    def interpolate_focal_at(self, idx, frame=None):
        """Return (fx, fy, crop_scale) at frame for videos with keyframes.

        Falls back to stored focal + crop_scale, then image center.
        """
        self._ensure_dims(idx)
        dims = self.image_dimensions.get(idx, (0, 0))
        w, h = dims[0] or 0, dims[1] or 0
        if frame is None:
            frame = self.work_frame_for(idx) if self.is_video(idx) else 0
        kfs = self.keyframes_for(idx) if self.is_video(idx) else []
        if kfs:
            got = interpolate_from_keyframes(kfs, frame)
            if got is not None:
                return got
        if idx in self.focal_points:
            fx, fy = self.focal_points[idx]
            return (float(fx), float(fy), clamp_place_scale(self.crop_scales.get(idx, DEFAULT_CROP_SCALE)))
        return (w / 2.0, h / 2.0, clamp_place_scale(self.crop_scales.get(idx, DEFAULT_CROP_SCALE)))

    def _sync_display_focal_from_keyframes(self, idx):
        """Keep top-level focal/crop_scale aligned with work_frame interpolation."""
        if not self.is_video(idx):
            return
        kfs = self.keyframes_for(idx)
        if not kfs:
            return
        fx, fy, cs = self.interpolate_focal_at(idx, self.work_frame_for(idx))
        self.focal_points[idx] = (fx, fy)
        self.crop_scales[idx] = cs
        self.completed.add(idx)

    def _ensure_endpoint_keyframes(self, idx, fx, fy, crop_scale, ease=None):
        """Guarantee In and Out keyframes exist (copying fx/fy/scale when creating)."""
        if not self.is_video(idx):
            return
        in_f, out_f = self._trim_bounds(idx)
        ease = normalize_ease(ease)
        cs = clamp_crop_scale(crop_scale)
        by_frame = {k["frame"]: dict(k) for k in self.keyframes_for(idx)}
        if in_f not in by_frame:
            by_frame[in_f] = {
                "frame": in_f, "focal_x": float(fx), "focal_y": float(fy),
                "crop_scale": cs, "ease": ease,
            }
        if out_f not in by_frame:
            by_frame[out_f] = {
                "frame": out_f, "focal_x": float(fx), "focal_y": float(fy),
                "crop_scale": cs, "ease": ease,
            }
        self.keyframes[idx] = normalize_keyframes(by_frame.values(), in_f=in_f, out_f=out_f)

    def _clamp_keyframes_to_trim(self, idx, old_in=None, old_out=None):
        """Keep keyframes inside [in,out]; move endpoint KFs with the trim handles."""
        if not self.keyframes.get(idx):
            return
        in_f, out_f = self._trim_bounds(idx)
        raw = list(self.keyframes.get(idx) or [])
        if not raw:
            self.keyframes.pop(idx, None)
            return
        by_frame = {}
        for item in raw:
            kf = _normalize_keyframe(item, in_f=None, out_f=None)
            if kf is None:
                continue
            fr = kf["frame"]
            # Remap former endpoints onto the new In/Out.
            if old_in is not None and fr == int(old_in):
                fr = in_f
            elif old_out is not None and fr == int(old_out):
                fr = out_f
            if fr < in_f or fr > out_f:
                continue
            kf = dict(kf)
            kf["frame"] = fr
            by_frame[fr] = kf
        # Guarantee In/Out endpoint keyframes when any keyframes remain (or after remap).
        if by_frame:
            seed = next(iter(by_frame.values()))
            if in_f not in by_frame:
                by_frame[in_f] = {
                    "frame": in_f,
                    "focal_x": seed["focal_x"],
                    "focal_y": seed["focal_y"],
                    "crop_scale": seed["crop_scale"],
                    "ease": seed["ease"],
                }
            if out_f not in by_frame:
                seed_out = by_frame.get(max(by_frame.keys()), seed)
                by_frame[out_f] = {
                    "frame": out_f,
                    "focal_x": seed_out["focal_x"],
                    "focal_y": seed_out["focal_y"],
                    "crop_scale": seed_out["crop_scale"],
                    "ease": seed_out["ease"],
                }
        self.keyframes[idx] = normalize_keyframes(by_frame.values(), in_f=in_f, out_f=out_f)
        if not self.keyframes[idx]:
            self.keyframes.pop(idx, None)

    def add_or_update_keyframe(self, idx, frame, focal_x, focal_y, crop_scale=None, ease=None, create=True):
        """Upsert a keyframe at frame.

        create=False updates an existing keyframe only (no new mid markers).
        In/Out endpoints are seeded when the clip has no keyframes yet.
        """
        if not self.is_video(idx):
            return False
        self._ensure_dims(idx)
        in_f, out_f = self._trim_bounds(idx)
        frame = max(in_f, min(out_f, int(frame)))
        cs = clamp_place_scale(
            crop_scale if crop_scale is not None
            else self.crop_scales.get(idx, DEFAULT_CROP_SCALE)
        )
        fx, fy = float(focal_x), float(focal_y)
        ease_v = normalize_ease(ease) if ease is not None else DEFAULT_KEYFRAME_EASE
        existing = self.keyframes_for(idx)
        by_frame = {k["frame"]: dict(k) for k in existing}

        if not existing:
            by_frame[in_f] = {
                "frame": in_f, "focal_x": fx, "focal_y": fy,
                "crop_scale": cs, "ease": ease_v,
            }
            by_frame[out_f] = {
                "frame": out_f, "focal_x": fx, "focal_y": fy,
                "crop_scale": cs, "ease": ease_v,
            }
            if create and frame not in (in_f, out_f):
                by_frame[frame] = {
                    "frame": frame, "focal_x": fx, "focal_y": fy,
                    "crop_scale": cs, "ease": ease_v,
                }
            self.keyframes[idx] = normalize_keyframes(by_frame.values(), in_f=in_f, out_f=out_f)
        else:
            if frame not in by_frame and not create and frame not in (in_f, out_f):
                # Focal save without inventing a mid keyframe.
                self.focal_points[idx] = (fx, fy)
                self.crop_scales[idx] = cs
                self.completed.add(idx)
                self.save_focal_points()
                return True
            prev = by_frame.get(frame) or {}
            placed = {}
            if any("place_x" in k for k in existing):   # where it sits on the canvas stays as it was here
                placed["place_x"], placed["place_y"] = self.place_at(idx, frame)
            by_frame[frame] = {
                "frame": frame,
                "focal_x": fx,
                "focal_y": fy,
                "crop_scale": cs,
                "ease": normalize_ease(ease if ease is not None else prev.get("ease", ease_v)),
                **placed,
            }
            if in_f not in by_frame:
                seed = by_frame[min(by_frame.keys())]
                by_frame[in_f] = {
                    "frame": in_f, "focal_x": seed["focal_x"], "focal_y": seed["focal_y"],
                    "crop_scale": seed["crop_scale"], "ease": seed["ease"],
                }
            if out_f not in by_frame:
                seed = by_frame[max(by_frame.keys())]
                by_frame[out_f] = {
                    "frame": out_f, "focal_x": seed["focal_x"], "focal_y": seed["focal_y"],
                    "crop_scale": seed["crop_scale"], "ease": seed["ease"],
                }
            self.keyframes[idx] = normalize_keyframes(by_frame.values(), in_f=in_f, out_f=out_f)

        self.focal_points[idx] = (fx, fy)
        self.crop_scales[idx] = cs
        self.completed.add(idx)
        self.work_frames[idx] = frame
        self.preview_dirty.add(idx)
        self.save_focal_points()
        return True

    def set_keyframe_ease(self, idx, frame, ease):
        if not self.is_video(idx):
            return False
        in_f, out_f = self._trim_bounds(idx)
        frame = int(frame)
        by_frame = {k["frame"]: dict(k) for k in self.keyframes_for(idx)}
        if frame not in by_frame:
            return False
        by_frame[frame]["ease"] = normalize_ease(ease)
        self.keyframes[idx] = normalize_keyframes(by_frame.values(), in_f=in_f, out_f=out_f)
        self.save_focal_points()
        return True

    def move_keyframe(self, idx, from_frame, to_frame):
        """Retimed mid keyframes only — In/Out stay tied to the trim handles."""
        if not self.is_video(idx):
            return False
        in_f, out_f = self._trim_bounds(idx)
        from_frame = int(from_frame)
        if from_frame == in_f or from_frame == out_f:
            return False
        to_frame = max(in_f + 1 if out_f > in_f else in_f, min(out_f - 1 if out_f > in_f else out_f, int(to_frame)))
        by_frame = {k["frame"]: dict(k) for k in self.keyframes_for(idx)}
        if from_frame not in by_frame:
            return False
        frames = sorted(by_frame.keys())
        pos = frames.index(from_frame)
        lo = frames[pos - 1] + 1 if pos > 0 else in_f + 1
        hi = frames[pos + 1] - 1 if pos < len(frames) - 1 else out_f - 1
        if lo > hi:
            return False
        to_frame = max(lo, min(hi, to_frame))
        kf = by_frame.pop(from_frame)
        kf["frame"] = to_frame
        by_frame[to_frame] = kf
        self.keyframes[idx] = normalize_keyframes(by_frame.values(), in_f=in_f, out_f=out_f)
        if self.work_frames.get(idx) == from_frame:
            self.work_frames[idx] = to_frame
        self._sync_display_focal_from_keyframes(idx)
        self.save_focal_points()
        return True

    def delete_keyframe(self, idx, frame):
        """Delete a mid keyframe. In/Out endpoints cannot be deleted (they are the trim handles)."""
        if not self.is_video(idx):
            return False
        in_f, out_f = self._trim_bounds(idx)
        frame = int(frame)
        if frame == in_f or frame == out_f:
            return False
        by_frame = {k["frame"]: dict(k) for k in self.keyframes_for(idx)}
        if frame not in by_frame:
            return False
        del by_frame[frame]
        remaining = normalize_keyframes(by_frame.values(), in_f=in_f, out_f=out_f)
        if remaining:
            if in_f not in {k["frame"] for k in remaining}:
                seed = remaining[0]
                remaining.insert(0, {
                    "frame": in_f,
                    "focal_x": seed["focal_x"],
                    "focal_y": seed["focal_y"],
                    "crop_scale": seed["crop_scale"],
                    "ease": seed["ease"],
                })
            if out_f not in {k["frame"] for k in remaining}:
                seed = remaining[-1]
                remaining.append({
                    "frame": out_f,
                    "focal_x": seed["focal_x"],
                    "focal_y": seed["focal_y"],
                    "crop_scale": seed["crop_scale"],
                    "ease": seed["ease"],
                })
            self.keyframes[idx] = normalize_keyframes(remaining, in_f=in_f, out_f=out_f)
        else:
            self.keyframes.pop(idx, None)
        self._sync_display_focal_from_keyframes(idx)
        self.preview_dirty.add(idx)
        self.save_focal_points()
        return True

    def _discover_media(self):
        """Media in input_folder (plus the state folder's extra media when virtual).

        In virtual mode files named in ``discarded`` are skipped instead of having been
        moved away.
        """
        folders = [self.input_folder]
        if self.virtual_media and self.extra_media_folder.is_dir():
            folders.append(self.extra_media_folder)
        seen = set()
        files = []
        found = [(folder, list(folder.iterdir())) for folder in folders]
        discarded = set(map(spelled_as(f.name for _, inside in found for f in inside), self.discarded))
        for folder, inside in found:
            is_data = data_file_filter(folder)
            for f in inside:
                if not (f.is_file() and f.suffix.lower() in MEDIA_EXTENSIONS):
                    continue
                if is_data(f.name):
                    continue
                if f.name in seen:
                    continue
                if self.virtual_media and f.name in discarded:
                    continue
                seen.add(f.name)
                files.append(f)
        return sorted(files, key=lambda f: f.name)

    def _names_here(self) -> set:
        """Every media name on this disk for this set, discarded ones too."""
        names = {f.name for f in self.image_files}
        for folder in (self.input_folder, self.extra_media_folder, self.input_folder / "discarded",
                       self.input_folder / "discarded" / "invalid"):
            try:
                names.update(n for n in os.listdir(folder) if Path(n).suffix.lower() in MEDIA_EXTENSIONS)
            except OSError:
                pass
        return names

    def _name_taken(self, name: str) -> bool:
        if any(f.name == name for f in self.image_files):
            return True
        for folder in {self.input_folder, self.extra_media_folder}:
            if (folder / name).exists() or (folder / name).is_symlink():
                return True
        return False

    def _unique_extra_path(self, src: Path, tag: str, first: int) -> Path:
        """'{stem}__{tag}{n}{suffix}' in extra_media_folder that no file uses yet."""
        stem, suffix = src.stem, src.suffix
        n = first
        while True:
            label = f"{tag}{'' if n == 1 else n}"
            name = f"{stem}__{label}{suffix}"
            if not self._name_taken(name):
                self.extra_media_folder.mkdir(parents=True, exist_ok=True)
                return self.extra_media_folder / name
            n += 1

    def _unique_part_path(self, src: Path) -> Path:
        return self._unique_extra_path(src, "part", 2)

    # Per-index state: every dict / set keyed by position in image_files moves with the files.
    _INDEX_DICTS = ("focal_points", "auto_center_flags", "crop_scales", "flip_h", "flip_v", "framing",
                    "image_dimensions", "in_frames", "out_frames", "work_frames", "keyframes", "video_meta")
    _INDEX_SETS = ("completed", "preview_dirty")
    _VIDEO_DICTS = ("in_frames", "out_frames", "work_frames", "keyframes", "video_meta")

    def _copied_entry(self, idx, with_video=True) -> dict:
        """Item ``idx``'s per-index state as an ``_insert_files`` entry (independent copies)."""
        entry = {}
        for name in self._INDEX_DICTS:
            if not with_video and name in self._VIDEO_DICTS:
                continue
            d = getattr(self, name)
            if idx in d:
                entry[name] = copy.deepcopy(d[idx])
        for name in self._INDEX_SETS:
            if idx in getattr(self, name):
                entry[name] = True
        return entry

    def _insert_files(self, at, paths, entries):
        """Insert ``paths`` at position ``at`` and shift every per-index dict / set to match.
        ``entries[k]`` gives the new file's values by attribute name (``{"focal_points": (x, y),
        "completed": True, ...}``); missing or None = not set. New files need a preview."""
        k = len(paths)
        if not k:
            return
        for name in self._INDEX_DICTS:
            d = getattr(self, name)
            out = {(i if i < at else i + k): v for i, v in d.items()}
            for j, e in enumerate(entries):
                if e.get(name) is not None:
                    out[at + j] = e[name]
            setattr(self, name, out)
        for name in self._INDEX_SETS:
            out = {(i if i < at else i + k) for i in getattr(self, name)}
            out.update(at + j for j, e in enumerate(entries) if e.get(name))
            setattr(self, name, out)
        self.preview_dirty.update(range(at, at + k))
        self.image_files[at:at] = list(paths)
        if self.current_idx >= at:
            self.current_idx += k

    def _insert_in_slots(self, after_name, names):
        """Put ``names`` right after ``after_name`` in every arrangement slot that has it."""
        for slot, slot_names in list(self.arrangements.items()):
            if not isinstance(slot_names, list) or after_name not in slot_names:
                continue
            pos = slot_names.index(after_name) + 1
            self.arrangements[slot] = slot_names[:pos] + list(names) + slot_names[pos:]

    def _drop_index(self, idx):
        """Take item ``idx`` out of image_files and every per-index dict / set (no file is touched)."""
        for name in self._INDEX_DICTS:
            d = getattr(self, name)
            setattr(self, name, {(i if i < idx else i - 1): v for i, v in d.items() if i != idx})
        for name in self._INDEX_SETS:
            setattr(self, name, {(i if i < idx else i - 1) for i in getattr(self, name) if i != idx})
        self.image_files.pop(idx)
        if self.current_idx > idx:
            self.current_idx -= 1
        if self.current_idx >= len(self.image_files):
            self.current_idx = max(0, len(self.image_files) - 1)

    def split_video_at(self, idx, at_frame):
        """Split video at at_frame: part A keeps file with out=at_frame; part B is new file.

        Returns (ok, error_message|None).
        """
        if not self.is_video(idx):
            return False, "Not a video"
        if not ffmpeg_available():
            return False, f"ffmpeg is missing, so clips cannot be split. {ffmpeg_help()}"
        src = self.image_files[idx]
        meta = self.video_meta.get(idx) or {}
        n = max(1, int(meta.get("frame_count") or 1))
        fps = float(meta.get("fps") or 30.0)
        at_frame = max(0, min(int(at_frame), n - 1))
        if at_frame >= n - 1:
            return False, "Nothing to split after the last frame"

        dest = self._unique_part_path(src)
        start_frame = at_frame + 1
        times = video_frame_times(src)
        if times and start_frame < len(times):
            start_sec = _ffmpeg_seek_seconds(times, start_frame)
        else:
            start_sec = start_frame / fps if fps > 0 else 0.0
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{start_sec:.6f}",
            "-i", str(src),
            "-c", "copy",
            str(dest),
        ]
        try:
            subprocess.run(cmd, check=True, capture_output=True)
        except subprocess.CalledProcessError as e:
            err = (e.stderr or b"").decode("utf-8", errors="replace").strip()
            return False, err or f"ffmpeg split failed for {src.name}"
        except OSError as e:
            return False, str(e)

        if not dest.is_file() or dest.stat().st_size <= 0:
            return False, "Split produced an empty file"

        run_end = self.out_frames.get(idx, n - 1)
        # Part A: clamp out/work to at_frame
        self.set_video_range(idx, out_frame=at_frame, work_frame=min(self.work_frame_for(idx), at_frame))

        # Part B starts with part A's focal / framing / flips; its range comes from the new file.
        entry = self._copied_entry(idx, with_video=False)
        origin = run_origin(entry.get("framing"))
        if origin:   # a run's second half: its file starts later in the master
            entry["framing"].update(from_frame=origin.get("from_frame", 0) + start_frame)
        self._insert_files(idx + 1, [dest], [entry])
        insert_at = idx + 1

        part_meta = probe_video_meta(dest)
        if part_meta:
            self.image_meta[dest.name] = part_meta
            self.image_dimensions[insert_at] = (part_meta["width"], part_meta["height"])
            self.video_meta[insert_at] = {
                "fps": float(part_meta.get("fps") or 30.0),
                "frame_count": int(part_meta.get("frame_count") or 1),
                "duration_ms": int(part_meta.get("duration_ms") or 0),
            }
            din, dout, dwork = default_video_range(part_meta["frame_count"])
            if origin and run_end >= start_frame:   # a run ends where it did, not where the whole clip does
                dout = min(dout, run_end - start_frame)
                dwork = min(dwork, dout)
            self.in_frames[insert_at] = din
            self.out_frames[insert_at] = dout
            self.work_frames[insert_at] = dwork

        self._insert_in_slots(src.name, [dest.name])

        self.save_focal_points()
        return True, None

    def _still_paths(self, stem, frames) -> list:
        """Free paths ``<stem>__f00123.jpg`` in extra_media_folder, one per frame (a frame taken
        twice, by overlapping sections, gets ``_2``)."""
        taken, out = set(), []
        for frame in frames:
            base = f"{stem}__f{int(frame):05d}"
            name, n = f"{base}.jpg", 2
            while name in taken or self._name_taken(name):
                name, n = f"{base}_{n}.jpg", n + 1
            taken.add(name)
            out.append(self.extra_media_folder / name)
        return out

    def extract_stills(self, idx, sections, keep_clip=True, progress=None, clip_timing=False) -> dict:
        """Turn frames of clip ``idx`` into stills (JPEG, full size, quality 95).

        ``sections``: ``[{from, to, every | count, place, position?}]`` (``normalize_section``).
        The clip is read once, from the first frame wanted to the last (frame n = the n-th decoded
        frame). Each still starts with the clip's focal, zoom and Place position at its frame, its
        flips, framing and trim, ``from_clip`` / ``from_frame``, the clip's tags
        and a ``thread`` named after the clip (montage.json). Files go to a temporary folder and
        are moved in only when all are written. Arrangement slots get the stills right after the
        clip; the current order gets each section's placement (``place_stills``). Without
        ``keep_clip`` the clip is set aside (discarded, restorable). Stills have no hold of their
        own (the player's pace decides) unless ``clip_timing``: then each holds the gap to its
        section's next still, so they play at the clip's own speed (``still_holds``).

        ``progress(done, total, name)`` may return False to cancel (name is None between stills).
        Returns ``{stills, token, clip, kept, positions}``; raises StillsError."""
        if not self.is_video(idx):
            raise StillsError("Stills come from a clip; this is a picture")
        if self.write_refused:
            raise StillsError(self.write_refused)
        if not isinstance(sections, list) or not sections:
            raise StillsError("No sections given")
        clip = self.image_files[idx]
        meta = self.video_meta.get(idx) or {}
        n = max(1, int(meta.get("frame_count") or 1))
        fps = float(meta.get("fps") or 30.0)
        in_f, out_f = self._trim_bounds(idx)
        secs = [normalize_section(s, n, in_f, out_f) for s in sections]
        plan = []  # (section index, frame, hold)
        for si, sec in enumerate(secs):
            frames = section_frames(sec)
            holds = still_holds(sec, frames, fps) if clip_timing else [None] * len(frames)
            plan.extend((si, f, h) for f, h in zip(frames, holds))
        total = len(plan)
        if total > STILLS_MAX:
            raise StillsError(f"At most {STILLS_MAX} stills at a time; this would make {total}. "
                              "Take a larger step or fewer stills.")
        paths = self._still_paths(clip.stem, [f for _, f, _ in plan])
        wanted: dict = {}
        for k, (_, f, _) in enumerate(plan):
            wanted.setdefault(f, []).append(k)
        lo, hi = min(wanted), max(wanted)

        def _go(done, name):
            if progress is not None and progress(done, total, name) is False:
                raise StillsError("Cancelled")

        folder = self.extra_media_folder
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f".fpa-stills-{os.getpid()}-{int(time.time() * 1000)}"
        tmp.mkdir()
        dims: dict = {}
        moved = []
        frames_iter = iter_video_frames(clip, lo, hi)
        try:
            done = 0
            _go(0, None)
            for i, frame in frames_iter:
                if i not in wanted:
                    if (i - lo) % 25 == 0:
                        _go(done, None)
                    continue
                if frame is None:
                    raise StillsError(f"Frame {i} of {clip.name} could not be read")
                ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, STILL_JPEG_QUALITY])
                if not ok:
                    raise StillsError(f"Frame {i} of {clip.name} could not be saved as JPEG")
                data = buf.tobytes()
                for k in wanted[i]:
                    (tmp / paths[k].name).write_bytes(data)
                    dims[k] = (int(frame.shape[1]), int(frame.shape[0]))
                    done += 1
                    _go(done, paths[k].name)
            if done < total:
                raise StillsError(f"{clip.name} ended before frame {hi}")
            for p in paths:
                os.replace(tmp / p.name, p)
                moved.append(p)
        except BaseException:
            for p in moved:
                try:
                    p.unlink()
                except OSError:
                    pass
            raise
        finally:
            frames_iter.close()
            shutil.rmtree(tmp, ignore_errors=True)

        # Session state: one entry per still from the clip at that frame.
        before = {
            "order": self.current_order_names(),
            "arrangements": copy.deepcopy(self.arrangements),
            "arrangement_active": self.arrangement_active,
        }
        has_focal = idx in self.focal_points or bool(self.keyframes_for(idx))
        clip_fr = {k: copy.deepcopy(v) for k, v in (self.framing.get(idx) or {}).items()
                   if k in FRAMING_KEYS}
        is_place = self.framing_for(idx)["framing"] == "place"
        entries = []
        for k, (si, frame, hold) in enumerate(plan):
            fr = copy.deepcopy(clip_fr)
            if is_place:
                fr["place_x"], fr["place_y"] = self.place_at(idx, frame)
            fr.update({"from_clip": clip.name, "from_frame": int(frame)})
            if hold:
                fr["hold_frames"] = hold
            e = {
                "framing": fr,
                "image_dimensions": dims[k],
                "auto_center_flags": False,
                "flip_h": True if self.flip_h.get(idx) else None,
                "flip_v": True if self.flip_v.get(idx) else None,
            }
            if has_focal:
                fx, fy, cs = self.interpolate_focal_at(idx, frame)
                e.update({"focal_points": (float(fx), float(fy)), "crop_scales": float(cs), "completed": True})
            entries.append(e)
        names = [p.name for p in paths]
        self._insert_files(idx + 1, paths, entries)
        for p in paths:
            info = probe_media_meta(p)
            if info:
                self.image_meta[p.name] = info
        self._insert_in_slots(clip.name, names)

        # Tags and the thread (montage.json beside the stills).
        try:
            montage_tags.add_stills(self.tag_folder(clip), clip.name, self.tag_folder(paths[0]), names,
                                    montage_tags.thread_name(clip.stem))
        except (montage_tags.SidecarError, OSError) as e:
            logger.warning(f"montage.json: tags / thread not written for the stills of {clip.name}: {e}")

        if not keep_clip:
            self.current_idx = idx
            self.discard_current(save=False)
        groups = [{"names": [names[k] for k in range(total) if plan[k][0] == si],
                   "place": sec["place"], "position": sec.get("position")} for si, sec in enumerate(secs)]
        new_order = place_stills(before["order"], clip.name, groups, keep_clip)
        self.apply_arrange_order(self._names_to_order(new_order), mark_draft=False)
        pos = {f.name: i for i, f in enumerate(self.image_files)}
        self.current_idx = pos[names[0]]
        self.save_focal_points()

        token = f"{int(time.time() * 1000)}-{len(self._stills_undo)}"
        self._stills_undo[token] = {**before, "clip": clip.name, "kept": bool(keep_clip), "stills": names}
        while len(self._stills_undo) > 5:
            self._stills_undo.pop(next(iter(self._stills_undo)))
        return {"stills": names, "token": token, "clip": clip.name, "kept": bool(keep_clip),
                "positions": sorted(pos[nm] + 1 for nm in names)}

    def undo_stills(self, token) -> None:
        """Take back one stills run: its stills leave the set and are deleted (they are this app's
        own files), their montage.json entries go, a clip that was set aside comes back, and the
        order and arrangement slots are as they were."""
        u = self._stills_undo.pop(str(token), None)
        if not u:
            raise StillsError("Nothing to undo")
        names = set(u["stills"])
        folders: dict = {}
        for i in range(len(self.image_files) - 1, -1, -1):
            path = self.image_files[i]
            if path.name not in names:
                continue
            folders.setdefault(self.tag_folder(path), []).append(path.name)
            self._drop_cached(path)
            when_free(lambda: path.unlink(missing_ok=True))
            self._drop_index(i)
            self.image_meta.pop(path.name, None)
        for name in names & set(self.discarded):  # a still discarded since
            f = self._discarded_file(name)
            if f is not None:
                folders.setdefault(self.tag_folder(self.extra_media_folder / name), []).append(name)
                f.unlink(missing_ok=True)
            self.discarded.discard(name)
            self.discarded_entries.pop(name, None)
        for folder, gone in folders.items():
            try:
                montage_tags.drop_keys(folder, gone)
            except (montage_tags.SidecarError, OSError) as e:
                logger.warning(f"montage.json: entries of removed stills kept: {e}")
        if not u["kept"] and u["clip"] in self.discarded:
            ok, err = self.restore_discarded(u["clip"])
            if not ok:
                logger.warning(f"Undo stills: {u['clip']} not brought back: {err}")
        self.apply_arrange_order(self._names_to_order(u["order"]), mark_draft=False)
        live = {f.name for f in self.image_files}
        self.arrangements = {slot: [x for x in lst if x in live] if isinstance(lst, list) else lst
                             for slot, lst in u["arrangements"].items()}
        self._sync_arrangements_with_files()
        self.arrangement_active = u["arrangement_active"] if u["arrangement_active"] in self.arrangements \
            else "original"
        for i, f in enumerate(self.image_files):
            if f.name == u["clip"]:
                self.current_idx = i
        self.save_focal_points()

    @property
    def preview_folder(self):
        if self.alignment_mode == "landscape":
            return self.preview_landscape_folder
        elif self.alignment_mode == "portrait":
            return self.preview_portrait_folder
        return None
    
    @property
    def total_images(self):
        return len(self.image_files)
    
    @property
    def completed_count(self):
        return len(self.completed)
    
    def _apply_saved_entry(self, idx, coords, img_file) -> bool:
        """Load one file's saved entry into the index dicts. Returns True when it has a focal."""
        has_focal = False
        if isinstance(coords, dict):
            def number(key):   # a damaged value counts as absent: it must not stop the other files' entries
                v = coords.get(key)
                return v if isinstance(v, (int, float)) and math.isfinite(v) else None

            if number("focal_x") is not None and number("focal_y") is not None:
                self.focal_points[idx] = (coords["focal_x"], coords["focal_y"])
                has_focal = True
            ow = coords.get("original_width", 0)
            oh = coords.get("original_height", 0)
            # The file's own size counts: up to 0.8.1 a preview that finished after the order had changed could
            # save another picture's size here.
            if ow and oh and not all(self.image_dimensions.get(idx) or (0, 0)):
                self.image_dimensions[idx] = (ow, oh)
            self.auto_center_flags[idx] = coords.get("auto_center", False)
            if "crop_scale" in coords:
                self.crop_scales[idx] = clamp_place_scale(coords.get("crop_scale"))
            if coords.get("flip_h"):
                self.flip_h[idx] = True
            if coords.get("flip_v"):
                self.flip_v[idx] = True
            fr = {k: coords[k] for k in FRAMING_KEYS if k in coords}
            hold = normalize_hold(coords.get("hold_frames"))
            if hold:
                fr["hold_frames"] = hold
            fr.update(run_origin(coords) if is_video_path(img_file) else still_origin(coords))
            if fr:
                self.framing[idx] = fr
            for key, frames in (("in_frame", self.in_frames), ("out_frame", self.out_frames),
                                ("work_frame", self.work_frames)):
                if number(key) is not None:
                    frames[idx] = int(coords[key])
            if "keyframes" in coords and isinstance(coords["keyframes"], list):
                self.keyframes[idx] = normalize_keyframes(coords["keyframes"])
            elif has_focal and is_video_path(img_file):
                # Migrate legacy single focal → In/Out keyframes at work or mid.
                fx, fy = self.focal_points[idx]
                cs = clamp_place_scale(self.crop_scales.get(idx, DEFAULT_CROP_SCALE))
                n = int(number("frame_count") or 1)
                din, dout, dwork = default_video_range(n)
                in_f = self.in_frames.get(idx, din)
                out_f = self.out_frames.get(idx, dout)
                work = self.work_frames.get(idx, dwork)
                work = max(in_f, min(out_f, work))
                seed = [
                    {"frame": in_f, "focal_x": fx, "focal_y": fy, "crop_scale": cs, "ease": DEFAULT_KEYFRAME_EASE},
                    {"frame": out_f, "focal_x": fx, "focal_y": fy, "crop_scale": cs, "ease": DEFAULT_KEYFRAME_EASE},
                ]
                if work not in (in_f, out_f):
                    seed.append({"frame": work, "focal_x": fx, "focal_y": fy, "crop_scale": cs, "ease": DEFAULT_KEYFRAME_EASE})
                self.keyframes[idx] = normalize_keyframes(seed, in_f=in_f, out_f=out_f)
        elif not isinstance(coords, list) or not all(isinstance(v, (int, float)) for v in coords):
            pass
        elif len(coords) >= 4:
            self.focal_points[idx] = (coords[0], coords[1])
            self.image_dimensions[idx] = (coords[2], coords[3])
            self.auto_center_flags[idx] = False
            has_focal = True
        elif len(coords) >= 2:
            self.focal_points[idx] = (coords[0], coords[1])
            self.auto_center_flags[idx] = False
            has_focal = True
        return has_focal

    def load_focal_points(self):
        # Stamp first: a write between the stat and the read is then seen (and merged) at the next save.
        stamp = file_stamp(self.json_path)
        # Until it is read there is no stamp: when that fails (locked, damaged), the next save reads it again
        # and merges, or keeps a copy, instead of writing over it with a session that started empty.
        self._disk_stamp = None
        self._disk_data = {}
        self.write_refused = self.version_note = self._file_version = None
        if self.json_path.exists():
            try:
                data = json.loads(read_when_free(self.json_path).decode("utf-8"))
                data = match_names(data, self._names_here())
                self._disk_stamp = stamp
                if isinstance(data, dict):
                    self._disk_data = data
                self._note_file_version(data)

                if "alignment_mode" in data:
                    self.alignment_mode = data["alignment_mode"]
                
                if "preview_state" in data:
                    self.preview_state = data["preview_state"]
                
                if isinstance(data.get("discarded"), list):
                    self.discarded = {n for n in data["discarded"] if isinstance(n, str)}

                if "arrangements" in data and isinstance(data["arrangements"], dict):
                    self.arrangements = {
                        str(k): list(v) for k, v in data["arrangements"].items()
                        if isinstance(v, list)
                    }
                if "arrangement_active" in data:
                    self.arrangement_active = str(data["arrangement_active"])
                if "arrangement_reversed" in data and isinstance(data["arrangement_reversed"], dict):
                    self.arrangement_reversed = {
                        str(k): bool(v) for k, v in data["arrangement_reversed"].items()
                    }
                if "arrangement_methods" in data and isinstance(data["arrangement_methods"], dict):
                    allowed = {"color", "depth", "lead", "faces", "manual"}
                    self.arrangement_methods = {
                        str(k): str(v)
                        for k, v in data["arrangement_methods"].items()
                        if str(v) in allowed
                    }
                if "arrangement_modified" in data and isinstance(data["arrangement_modified"], dict):
                    self.arrangement_modified = {
                        str(k): bool(v) for k, v in data["arrangement_modified"].items() if v
                    }

                if "current_idx" in data:
                    at = data["current_idx"] if isinstance(data["current_idx"], int) else 0
                    self.current_idx = max(0, min(at, len(self.image_files) - 1))
                    self._current_idx_loaded = True
                
                meta = data.get("_meta") if isinstance(data.get("_meta"), dict) else {}
                self.default_framing = normalize_framing(meta.get("default_framing"))
                self.in_place_exported = meta.get("in_place_exported") or None
                if isinstance(data.get("original_names"), dict):
                    self.original_names = {
                        str(k): str(v) for k, v in data["original_names"].items() if v
                    }
                skip_keys = OWN_TOP_KEYS
                self.foreign_meta = {k: v for k, v in meta.items() if k not in OWN_META_KEYS}
                self.foreign_top = {
                    k: v for k, v in data.items() if k.startswith("_") and k not in skip_keys
                }
                focal_data = {
                    k: v for k, v in data.items() if k not in skip_keys and k not in self.foreign_top
                }
                self.foreign_entry = {}
                for name, entry in focal_data.items():
                    if isinstance(entry, dict):
                        extra = {k: v for k, v in entry.items() if k not in OWN_ENTRY_KEYS}
                        if extra:
                            self.foreign_entry[name] = extra
                
                existing_files = {f.name for f in self.image_files}
                
                self.discarded_entries = {
                    k: v for k, v in focal_data.items()
                    if k in self.discarded and isinstance(v, dict)   # also when another file has its name now
                }
                self.foreign_orphans = {
                    k: v for k, v in focal_data.items()
                    if k not in existing_files and k not in self.discarded and isinstance(v, (dict, list))
                }
                saved = data.get("_absent") if isinstance(data.get("_absent"), dict) else {}
                self.absent_places = {}
                lists = {**self.arrangements, "order": data.get("order")}
                for key, names in lists.items():
                    if not isinstance(names, list):
                        continue
                    if isinstance(saved.get(key), dict):
                        names = weave_absent(names, saved[key])
                        if key == "order":
                            data = {**data, "order": names}
                        else:
                            self.arrangements[key] = names
                    places, last = {}, None
                    for name in names:
                        if name not in existing_files and name not in self.discarded:
                            places[name] = last
                        last = name
                    if places:
                        self.absent_places[key] = places
                for filename, coords in focal_data.items():
                    if filename not in existing_files:
                        continue
                    for idx, img_file in enumerate(self.image_files):
                        if img_file.name == filename:
                            if self._apply_saved_entry(idx, coords, img_file):
                                self.completed.add(idx)
                            break
                
                if "order" in data and isinstance(data["order"], list):
                    self._reorder_files_by_names(data["order"])
                
                if self.focal_points:
                    # Only set first_pending if current_idx was NOT loaded from JSON
                    if not hasattr(self, '_current_idx_loaded'):
                        first_pending = 0
                        for i in range(len(self.image_files)):
                            if i not in self.completed:
                                first_pending = i
                                break
                        else:
                            first_pending = len(self.image_files) - 1
                        self.current_idx = first_pending
                else:
                    # No focal points, start at 0
                    self.current_idx = 0
            except Exception as e:
                logger.warning(f"Warning: Could not load focal points: {e}")
                # Not all of it is in this session: the next save must merge, not write over it.
                self._disk_stamp = None
                self._disk_data = {}
    
    def _reorder_files_by_names(self, ordered_names):
        """Reorder self.image_files to match a persisted order list (by filename).

        Filenames no longer present are skipped; files not listed (e.g. newly added)
        are appended in sorted order. All per-index dicts are remapped by filename.
        """
        if not ordered_names:
            return
        by_name = {f.name: f for f in self.image_files}
        
        ordered = []
        for name in ordered_names:
            if name in by_name:
                ordered.append(by_name.pop(name))
        ordered.extend(sorted(by_name.values()))
        
        if len(ordered) != len(self.image_files):
            logger.warning(f"[ALIGNER _reorder_files_by_names] Length mismatch: order={len(ordered)} vs files={len(self.image_files)}")
            return
        
        old_name_to_idx = {f.name: i for i, f in enumerate(self.image_files)}
        name_to_new_idx = {f.name: i for i, f in enumerate(ordered)}
        new_framing = {}
        
        new_focal = {}
        new_completed = set()
        new_auto_center = {}
        new_dimensions = {}
        new_crop_scales = {}
        new_flip_h = {}
        new_flip_v = {}
        new_in = {}
        new_out = {}
        new_work = {}
        new_keyframes = {}
        new_vmeta = {}
        for new_idx, img_file in enumerate(ordered):
            old_idx = old_name_to_idx[img_file.name]
            if old_idx in self.focal_points:
                new_focal[new_idx] = self.focal_points[old_idx]
            if old_idx in self.completed:
                new_completed.add(new_idx)
            if old_idx in self.auto_center_flags:
                new_auto_center[new_idx] = self.auto_center_flags[old_idx]
            if old_idx in self.image_dimensions:
                new_dimensions[new_idx] = self.image_dimensions[old_idx]
            if old_idx in self.crop_scales:
                new_crop_scales[new_idx] = self.crop_scales[old_idx]
            if self.flip_h.get(old_idx):
                new_flip_h[new_idx] = True
            if self.flip_v.get(old_idx):
                new_flip_v[new_idx] = True
            if old_idx in self.framing:
                new_framing[new_idx] = self.framing[old_idx]
            if old_idx in self.in_frames:
                new_in[new_idx] = self.in_frames[old_idx]
            if old_idx in self.out_frames:
                new_out[new_idx] = self.out_frames[old_idx]
            if old_idx in self.work_frames:
                new_work[new_idx] = self.work_frames[old_idx]
            if old_idx in self.keyframes:
                new_keyframes[new_idx] = list(self.keyframes[old_idx])
            if old_idx in self.video_meta:
                new_vmeta[new_idx] = self.video_meta[old_idx]
        
        self.image_files = ordered
        self.focal_points = new_focal
        self.completed = new_completed
        self.auto_center_flags = new_auto_center
        self.image_dimensions = new_dimensions
        self.crop_scales = new_crop_scales
        self.flip_h = new_flip_h
        self.flip_v = new_flip_v
        self.framing = new_framing
        self.in_frames = new_in
        self.out_frames = new_out
        self.work_frames = new_work
        self.keyframes = new_keyframes
        self.video_meta = new_vmeta
        logger.info(f"[ALIGNER _reorder_files_by_names] Reordered to {[f.name[:20] for f in ordered[:5]]}...")
    
    def _validate_and_discard_images(self):
        """Validate media via header/video probe; move undecodable files aside.

        Stores original (width, height) in image_dimensions without a full decode. A file that
        cannot be judged now (online-only while offline, locked, no rights, a clip without ffmpeg)
        is only left out of this session.
        """
        if not self.image_files:
            return
        
        videos = [f for f in self.image_files if is_video_path(f)]
        if len(videos) > 1:   # one ffprobe start per clip: side by side
            with ThreadPoolExecutor(8) as pool:
                list(pool.map(_stream_facts, videos))

        invalid_indices = []
        unread = set()
        
        for idx, img_file in enumerate(self.image_files):
            meta = probe_media_meta(img_file)
            if meta is None:
                invalid_indices.append(idx)
                if not _can_judge(img_file):
                    logger.warning(f"[VALIDATE] Cannot be read now, left out: {img_file.name}")
                    unread.add(idx)
                    continue
                logger.warning(f"[VALIDATE] Invalid media (cannot probe): {img_file.name}")
                self.invalid_images.add(img_file.name)
                continue
            self.image_dimensions[idx] = (meta["width"], meta["height"])
            self.image_meta[img_file.name] = meta
            if meta.get("media_kind") == "video":
                self.video_meta[idx] = {
                    "fps": float(meta.get("fps") or 30.0),
                    "frame_count": int(meta.get("frame_count") or 1),
                    "duration_ms": int(meta.get("duration_ms") or 0),
                }
        
        if not invalid_indices:
            logger.info(f"[VALIDATE] All {len(self.image_files)} media files are valid")
            return
        
        logger.info(f"[VALIDATE] Found {len(invalid_indices)} invalid files, moving to discarded/invalid/")
        
        # A read-only source is not changed: the file is left out each time it is opened. (Not counted
        # as discarded, which Work in place moves to the Trash.)
        if not self.virtual_media and len(unread) < len(invalid_indices):
            invalid_folder = self.input_folder / "discarded" / "invalid"
            invalid_folder.mkdir(parents=True, exist_ok=True)
            for idx in reversed(invalid_indices):
                if idx in unread:
                    continue
                img_file = self.image_files[idx]
                if img_file.exists():
                    # Not over another of its name. (os.replace: shutil.move leaves a copy of a file in use.)
                    dest = invalid_folder / self._free_name(img_file.name, [invalid_folder])
                    when_free(lambda: os.replace(img_file, dest))
                    logger.info(f"[VALIDATE] Moved invalid media to: {dest}")
        
        valid = []
        new_dims = {}
        new_vmeta = {}
        new_i = 0
        for i, f in enumerate(self.image_files):
            if i in invalid_indices:
                continue
            valid.append(f)
            if i in self.image_dimensions:
                new_dims[new_i] = self.image_dimensions[i]
            if i in self.video_meta:
                new_vmeta[new_i] = self.video_meta[i]
            new_i += 1
        self.image_files = valid
        self.image_dimensions = new_dims
        self.video_meta = new_vmeta
        
        logger.info(f"[VALIDATE] After validation: {len(self.image_files)} valid media remain")
    
    def _entry_for(self, idx):
        """The saved JSON entry of one item (None for a still without a focal)."""
        img_file = self.image_files[idx]
        is_vid = is_video_path(img_file)
        focal = self.focal_points.get(idx)
        if focal is None and not is_vid and idx not in self.framing:
            return None
        dims = self.image_dimensions.get(idx, (0, 0))
        entry = {
            "timestamp": datetime.now().isoformat(),
        }
        if focal is not None:
            entry.update({
                "focal_x": focal[0],
                "focal_y": focal[1],
                "original_width": dims[0],
                "original_height": dims[1],
                "auto_center": self.auto_center_flags.get(idx, False),
                "crop_scale": clamp_place_scale(self.crop_scales.get(idx, DEFAULT_CROP_SCALE)),
                "flip_h": bool(self.flip_h.get(idx, False)),
                "flip_v": bool(self.flip_v.get(idx, False)),
            })
        elif dims[0] and dims[1]:
            entry["original_width"] = dims[0]
            entry["original_height"] = dims[1]
        if any(k in self.framing.get(idx, {}) for k in FRAMING_KEYS):
            fr = self.framing_for(idx)
            entry["framing"] = fr["framing"]
            if fr["framing"] == "place":
                entry["place_x"] = round(fr["place_x"], 5)
                entry["place_y"] = round(fr["place_y"], 5)
            if fr["trim"]:
                entry["trim"] = fr["trim"]
        hold = self.hold_of(idx)
        if hold and not is_vid:
            entry["hold_frames"] = hold
        entry.update((run_origin if is_vid else still_origin)(self.framing.get(idx)))
        if is_vid:
            n = int(self.video_meta.get(idx, {}).get("frame_count") or 1)
            din, dout, dwork = default_video_range(n)
            entry["media_kind"] = "video"
            entry["in_frame"] = int(self.in_frames.get(idx, din))
            entry["out_frame"] = int(self.out_frames.get(idx, dout))
            entry["work_frame"] = int(self.work_frames.get(idx, dwork))
            entry["fps"] = float(self.video_meta.get(idx, {}).get("fps") or 30.0)
            entry["frame_count"] = n
            kfs = self.keyframes_for(idx)
            if kfs:
                entry["keyframes"] = kfs
        return entry

    def save_focal_points(self):
        with self._save_lock:
            self._save_focal_points_locked()

    def _note_file_version(self, data) -> bool:
        """Look at focal_points.json's format version (read from disk); False when this app must
        not write over that file (another major version: ``write_refused`` says why)."""
        status, text = file_versions.check("fpa.focal", data)
        if status == file_versions.UNKNOWN:
            if self.write_refused != text:
                logger.warning(f"{self.json_path}: {text}")
            self.write_refused = text
            return False
        if status == file_versions.NEWER:
            if self.version_note != text:
                logger.warning(f"{self.json_path}: {text}")
            self.version_note = text
            self._file_version = data["_meta"]["version"]
        return True

    def _save_focal_points_locked(self):
        if self.write_refused:
            logger.info(f"Not saving {self.json_path}: {self.write_refused}")
            return
        stale_indices = [idx for idx in self.focal_points.keys() if idx >= len(self.image_files)]
        for idx in stale_indices:
            del self.focal_points[idx]
            self.completed.discard(idx)
            if idx in self.auto_center_flags:
                del self.auto_center_flags[idx]
            if idx in self.crop_scales:
                del self.crop_scales[idx]
            self.keyframes.pop(idx, None)
            self.flip_h.pop(idx, None)
            self.flip_v.pop(idx, None)
        
        data = {"_meta": {
            "version": JSON_VERSION,
            "target_width": self.target_width,
            "target_height": self.target_height
        },
            "current_idx": self.current_idx,
        }
        data["_meta"].update(provenance.written_meta())
        if self.virtual_media:
            # Focal data lives apart from the media: say where the media are (absolute, relative
            # to this file's folder, and dropbox:// when inside Dropbox).
            provenance.add_portable(
                data["_meta"], "source_folder", self.input_folder.resolve(), self.state_folder.resolve())
        if self.default_framing != DEFAULT_FRAMING:
            data["_meta"]["default_framing"] = self.default_framing
        if self.in_place_exported:
            data["_meta"]["in_place_exported"] = self.in_place_exported
        if self._file_version is not None:
            data["_meta"]["version"] = self._file_version   # a newer minor version: keep it
        data["_meta"] = {**self.foreign_meta, **data["_meta"]}
        for key, value in self.foreign_top.items():
            data.setdefault(key, value)
        
        data["order"] = [self.image_files[i].name for i in range(len(self.image_files))]
        
        for idx, img_file in enumerate(self.image_files):
            entry = self._entry_for(idx)
            extra = self.foreign_entry.get(img_file.name)
            if extra:
                entry = {**extra, **(entry or {})}
            if entry is not None:
                data[img_file.name] = entry
        live = {f.name for f in self.image_files}
        for name, entry in self.discarded_entries.items():
            if name in self.discarded and name not in live:
                data[name] = entry
        for name, entry in self.foreign_orphans.items():
            if name not in live and name not in data:
                data[name] = entry

        absent = {k: v for k, v in self.absent_places.items() if k == "order" or k in self.arrangements}
        if absent:
            data["_absent"] = absent

        if self.alignment_mode:
            data["alignment_mode"] = self.alignment_mode
        
        if self.preview_state:
            data["preview_state"] = self.preview_state
        
        if self.discarded:
            data["discarded"] = list(self.discarded)

        keep = {f.name for f in self.image_files} | set(self.discarded) | set(self.foreign_orphans)
        names = {k: v for k, v in self.original_names.items() if k in keep}
        if names:
            data["original_names"] = names

        if self.arrangements:
            data["arrangements"] = self.arrangements
        if self.arrangement_active:
            data["arrangement_active"] = self.arrangement_active
        if self.arrangement_reversed:
            data["arrangement_reversed"] = {
                k: bool(v) for k, v in self.arrangement_reversed.items() if v
            }
        if self.arrangement_methods:
            data["arrangement_methods"] = {
                k: str(v) for k, v in self.arrangement_methods.items() if v
            }
        if self.arrangement_modified:
            data["arrangement_modified"] = {
                k: bool(v) for k, v in self.arrangement_modified.items() if v
            }
        
        for wait in (*WAITS, None):
            with WRITE_LOCK:
                # Every time: whoever had the file open may have changed it.
                data = self._merge_external_change(data)
                if data is None:   # another program wrote a version this app must not write over
                    return
                if self._write_focal_file(data, last=wait is None):
                    return
            time.sleep(wait)

    def _write_focal_file(self, data: dict, last: bool) -> bool:
        """Write focal_points.json whole or not at all. False: it is open elsewhere, try again. (On the
        ``last`` try, and after any other error, that is logged and the save given up.)"""
        try:
            # Own temp name per writer, so a save from another process never loses its file.
            tmp_path = self.json_path.with_name(
                f".{self.json_path.name}.tmp{os.getpid()}-{threading.get_ident()}"
            )
            with open(tmp_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=2)
            # The rename keeps the temp file's inode and mtime: this is the stamp of our write.
            stamp = file_stamp(tmp_path)
            try:
                tmp_path.replace(self.json_path)
            except PermissionError:
                if last:
                    raise
                return False
            self._disk_stamp = stamp
            self._disk_data = data
            return True
        except Exception as e:
            logger.warning(f"Warning: Could not save focal points: {e}")
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            return True

    # ---------------------------------------------------------------- another writer

    def _merge_external_change(self, data: dict) -> dict:
        """``data`` merged with focal_points.json when another program (DepthSeg, a second Aligner
        window) wrote it since this session read or last wrote it; ``data`` itself otherwise.
        Entries this session did not edit take the other writer's version (and are applied to the
        session), this session's edits win for entries it edited, other tools' keys are kept.
        A file that cannot be read is copied aside before it is replaced. Logged and reported in
        ``external_merge`` (the snapshot carries it to the UI)."""
        stamp = file_stamp(self.json_path)
        if stamp is None or stamp == self._disk_stamp:
            return data
        try:
            theirs = json.loads(read_when_free(self.json_path).decode("utf-8"))
            if not isinstance(theirs, dict):
                raise ValueError("not a JSON object")
            theirs = match_names(theirs, self._names_here())
        except (OSError, ValueError) as e:
            backup = self.json_path.with_name(
                f"{self.json_path.name}.external-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
            try:
                shutil.copy2(self.json_path, backup)
                kept = f"a copy was kept as {backup.name}"
            except OSError:
                kept = "it could not be copied aside"
            logger.warning(f"focal_points.json changed on disk and could not be read ({e}); {kept}")
            self._note_external_merge(
                f"focal_points.json was changed by another program and could not be read; {kept}.", {})
            return data
        meta = theirs.get("_meta") if isinstance(theirs.get("_meta"), dict) else {}
        writer = meta.get("written_by") if isinstance(meta.get("written_by"), str) else None
        if not self._note_file_version(theirs):
            self._note_external_merge(f"{self.write_refused}. Your changes here are not saved.", {}, writer)
            return None
        if self._file_version is not None:
            data["_meta"]["version"] = self._file_version
        merged, report = merge_focal_data(self._disk_data, data, theirs)
        self._apply_external(merged, report)
        text = describe_merge(report, writer)
        if text:
            logger.warning(f"[external change] {self.json_path}: {text}")
            self._note_external_merge(text, report, writer)
        else:
            logger.info(f"[external change] {self.json_path}: merged, nothing of the other writer's changed")
        return merged

    def _note_external_merge(self, text, report, writer=None):
        n = (self.external_merge or {}).get("n", 0) + 1
        self.external_merge = {
            "n": n,
            "at": provenance.now_local_iso(),
            "text": text,
            "writer": writer,
            "taken": list(report.get("taken", [])),
            "conflicts": list(report.get("conflicts", [])),
            "kept": list(report.get("kept", [])),
        }

    def _clear_item_state(self, idx):
        for d in (self.focal_points, self.auto_center_flags, self.crop_scales, self.flip_h, self.flip_v,
                  self.framing, self.in_frames, self.out_frames, self.work_frames, self.keyframes):
            d.pop(idx, None)
        self.completed.discard(idx)

    def _apply_external(self, merged: dict, report: dict):
        """Bring entries / keys taken from another writer into this session."""
        meta = merged.get("_meta") if isinstance(merged.get("_meta"), dict) else {}
        self.foreign_meta = {k: v for k, v in meta.items() if k not in OWN_META_KEYS}
        self.foreign_top = {
            k: v for k, v in merged.items() if k.startswith("_") and k not in OWN_TOP_KEYS
        }
        index = {f.name: i for i, f in enumerate(self.image_files)}
        for name in list(report.get("taken", [])) + list(report.get("conflicts", [])):
            if name.startswith("_") or name in OWN_TOP_KEYS:
                continue
            entry = merged.get(name)
            extra = {k: v for k, v in entry.items() if k not in OWN_ENTRY_KEYS} if isinstance(entry, dict) else {}
            if extra:
                self.foreign_entry[name] = extra
            else:
                self.foreign_entry.pop(name, None)
            if name not in report.get("taken", []):
                continue  # a conflict: this session's own keys stay
            idx = index.get(name)
            if idx is not None:
                self._clear_item_state(idx)
                if isinstance(entry, dict) and self._apply_saved_entry(idx, entry, self.image_files[idx]):
                    self.completed.add(idx)
                self.preview_dirty.add(idx)
            elif name in self.discarded:
                if isinstance(entry, dict):
                    self.discarded_entries[name] = entry
                else:
                    self.discarded_entries.pop(name, None)
            elif isinstance(entry, dict):
                self.foreign_orphans[name] = entry
            else:
                self.foreign_orphans.pop(name, None)
    
    def set_target_size(self, width, height):
        """Update export/crop target size and mark all previews dirty."""
        self.target_width = max(1, int(width))
        self.target_height = max(1, int(height))
        self.preview_dirty = set(range(len(self.image_files)))
        # Drop cached preview JPEGs so next ensure regenerates at new size
        try:
            if self.preview_cache_folder and self.preview_cache_folder.exists():
                for f in self.preview_cache_folder.glob("*.jpg"):
                    try:
                        f.unlink()
                    except Exception:
                        pass
        except Exception:
            pass
        self.save_focal_points()
        return True

    def current_order_names(self):
        return [f.name for f in self.image_files]

    def _names_to_order(self, names):
        """Map filename list → display_order (new_pos → old_index)."""
        by_name = {f.name: i for i, f in enumerate(self.image_files)}
        if set(names) != set(by_name):
            # Allow partial: keep only known names, append missing at end
            ordered_idx = [by_name[n] for n in names if n in by_name]
            missing = [i for i in range(len(self.image_files)) if self.image_files[i].name not in set(names)]
            return ordered_idx + missing
        return [by_name[n] for n in names]

    def recall_arrangement(self, slot: str):
        slot = str(slot)
        if slot == "0":
            slot = "original"
        names = self.arrangements.get(slot)
        if not names:
            return False
        order = self._names_to_order(names)
        ok = self.apply_arrange_order(order, mark_draft=False)
        if ok:
            self.arrangement_active = slot
            self._arrange_draft = None
            self.save_focal_points()
        return ok

    def _numeric_arrangement_slots(self):
        return [str(i) for i in range(1, ARRANGEMENT_SLOT_MAX + 1)]

    def _allocate_arrangement_slot(self):
        """Pick a numeric slot for AutoArrange / leave-commit from Original.

        1. Prefer the first free slot among 1…N.
        2. If every numeric slot is filled, overwrite the active numeric slot.
        3. If Original is active (or the active slot is invalid) and all are full,
           overwrite slot ``1``. Original itself is never allocated.
        """
        valid = self._numeric_arrangement_slots()
        free = next((s for s in valid if s not in self.arrangements), None)
        if free is not None:
            return free
        active = str(self.arrangement_active or "original")
        if active in set(valid):
            return active
        return "1"

    def save_arrangement_slot(self, slot: str, names=None, method=None, modified=None):
        slot = str(slot)
        if slot == "0":
            slot = "original"
        valid_numeric = set(self._numeric_arrangement_slots())
        if slot != "original" and slot not in valid_numeric:
            return False
        here = self.current_order_names()
        self.arrangements[slot] = list(map(spelled_as(here), here if names is None else names))
        self.arrangement_active = slot
        self.arrangement_reversed[slot] = False
        if method:
            self.arrangement_methods[slot] = str(method)
        elif method is None and slot != "original" and slot not in self.arrangement_methods:
            self.arrangement_methods[slot] = "manual"
        if modified is None:
            # Fresh AutoArrange / explicit save clears the dirty bit; manual leave keeps dirty false.
            if method and method != "manual":
                self.arrangement_modified[slot] = False
            elif method == "manual":
                self.arrangement_modified[slot] = False
        else:
            self.arrangement_modified[slot] = bool(modified)
        if slot != "original" and not self.arrangement_modified.get(slot):
            self.arrangement_modified.pop(slot, None)
        self._arrange_draft = None
        self.save_focal_points()
        return True

    def mark_arrange_draft(self):
        """Record that manual arrange edits are pending (committed on leave)."""
        self._arrange_draft = self.current_order_names()
        active = str(self.arrangement_active or "original")
        if active != "original" and active in self.arrangements:
            method = self.arrangement_methods.get(active)
            if method and method != "manual":
                self.arrangement_modified[active] = True

    def reverse_arrangement_in_place(self):
        """Reverse current order and update the active slot; do not create a new preset."""
        n = len(self.image_files)
        if n < 2:
            return True
        order = list(range(n - 1, -1, -1))
        if not self.apply_arrange_order(order, mark_draft=False):
            return False
        active = self.arrangement_active or "original"
        self.arrangements[active] = self.current_order_names()
        self.arrangement_reversed[active] = not bool(self.arrangement_reversed.get(active, False))
        if active != "original":
            method = self.arrangement_methods.get(active)
            if method and method != "manual":
                self.arrangement_modified[active] = True
        self._arrange_draft = None
        self.save_focal_points()
        return True

    def commit_arrange_draft_to_next_slot(self):
        """When leaving Arrange, batch manual edits into the next free 1–N slot."""
        if not self._arrange_draft:
            return None
        names = self.current_order_names()
        if names == self.arrangements.get(self.arrangement_active):
            self._arrange_draft = None
            return None
        valid_numeric = set(self._numeric_arrangement_slots())
        active = self.arrangement_active
        if active in valid_numeric:
            method = self.arrangement_methods.get(active) or "manual"
            if method != "manual":
                self.save_arrangement_slot(active, names, method=method, modified=True)
            else:
                self.save_arrangement_slot(active, names, method="manual", modified=False)
            return active
        slot = self._allocate_arrangement_slot()
        self.save_arrangement_slot(slot, names, method="manual", modified=False)
        return slot

    def keep_arrange_draft(self):
        """Put an order made by hand into its slot at once: another slot, a sort or Reverse would replace it.
        Not on Original with every slot full: that takes slot 1's order, so it waits for leaving Arrange."""
        slots = self._numeric_arrangement_slots()
        if self.arrangement_active in slots or any(s not in self.arrangements for s in slots):
            self.commit_arrange_draft_to_next_slot()

    def clear_arrangement_slot(self, slot: Optional[str] = None):
        """Remove a numeric slot and recall Original. Original cannot be cleared."""
        slot = str(slot or self.arrangement_active or "original")
        if slot == "0":
            slot = "original"
        if slot == "original":
            return False, "Cannot clear the Original slot"
        if slot not in self._numeric_arrangement_slots():
            return False, f"Invalid slot: {slot}"
        if slot not in self.arrangements:
            return False, f"No arrangement in slot {slot}"
        self.arrangements.pop(slot, None)
        self.arrangement_methods.pop(slot, None)
        self.arrangement_modified.pop(slot, None)
        self.arrangement_reversed.pop(slot, None)
        self._arrange_draft = None
        if not self.recall_arrangement("original"):
            self.arrangement_active = "original"
            self.save_focal_points()
        return True, None

    def auto_arrange(self, mode: str, options: Optional[dict] = None, progress_callback=None):
        """Run an AutoArrange mode and save into a slot. Returns (ok, slot|error)."""
        options = options or {}
        paths = list(self.image_files)
        # AutoArrange samples the trim start (in_frame), not the work playhead.
        frame_indices = [
            int(self.in_frames.get(i, 0)) if self.is_video(i) else None
            for i in range(len(paths))
        ]
        from arrange_auto import (
            sort_indices_by_color,
            sort_indices_by_depth,
            lead_match_sort,
            sort_indices_by_faces,
        )
        labels = None
        if mode == "color":
            order, labels = sort_indices_by_color(
                paths, progress=progress_callback, frame_indices=frame_indices,
            )
        elif mode == "depth":
            order = sort_indices_by_depth(
                paths,
                near_to_far=bool(options.get("near_to_far", True)),
                progress=progress_callback,
                frame_indices=frame_indices,
            )
        elif mode == "lead":
            order = lead_match_sort(
                paths,
                lead_index=int(options.get("lead_index", self.current_idx)),
                roi=options.get("roi"),
                axis=str(options.get("axis", "x")),
                progress=progress_callback,
                frame_indices=frame_indices,
            )
        elif mode == "faces":
            order = sort_indices_by_faces(
                paths, progress=progress_callback, frame_indices=frame_indices,
            )
        else:
            return False, f"Unknown mode: {mode}"
        # Positions of when the sort began: a drag or a discard since then has moved them.
        order = self._names_to_order([paths[i].name for i in order])
        if not self.apply_arrange_order(order, mark_draft=False):
            return False, "apply_arrange_order failed"
        slot = str(options.get("slot") or self._allocate_arrangement_slot())
        self.save_arrangement_slot(slot, method=mode, modified=False)
        return True, {"slot": slot, "labels": labels, "method": mode}
    
    def delete_focal_points_file(self):
        """Delete the focal points JSON file."""
        if self.json_path.exists():
            try:
                self.json_path.unlink()
            except Exception as e:
                logger.warning(f"Warning: Could not delete focal points file: {e}")

    def _unique_duplicate_path(self, src: Path) -> Path:
        """'{stem}__dup{n?}{suffix}' next to the media (or in the state folder when virtual)."""
        return self._unique_extra_path(src, "dup", 1)

    def duplicate_current(self):
        """Copy current image on disk and insert it after current_idx with the same settings.

        Returns (ok, error_message|None).
        """
        if not (0 <= self.current_idx < len(self.image_files)):
            return False, "No current image"
        src = self.image_files[self.current_idx]
        if not src.is_file():
            return False, f"Missing file: {src.name}"
        try:
            dest = self._unique_duplicate_path(src)
            if self.virtual_media:
                # A link in the state folder: the original folder is left untouched.
                try:
                    os.symlink(src.resolve(), dest)
                except OSError:
                    shutil.copy2(src, dest)
            else:
                shutil.copy2(src, dest)
        except Exception as e:
            return False, f"Could not copy image: {e}"
        # Montage sidecar: the copy gets the source's tags (Resolve sync state excluded).
        try:
            montage_tags.copy_key(self.tag_folder(src), src.name, dest.name,
                                  dst_folder=self.tag_folder(dest))
        except montage_tags.SidecarError as e:
            logger.warning(f"montage.json tags not copied to {dest.name}: {e}")

        insert_at = self.current_idx + 1
        self._insert_files(insert_at, [dest], [self._copied_entry(self.current_idx)])

        # Copy header meta under the new filename if known
        if src.name in self.image_meta:
            self.image_meta[dest.name] = dict(self.image_meta[src.name])
        else:
            meta = probe_media_meta(dest)
            if meta:
                self.image_meta[dest.name] = meta
                self.image_dimensions[insert_at] = (meta["width"], meta["height"])
                if meta.get("media_kind") == "video":
                    self.video_meta[insert_at] = {
                        "fps": float(meta.get("fps") or 30.0),
                        "frame_count": int(meta.get("frame_count") or 1),
                        "duration_ms": int(meta.get("duration_ms") or 0),
                    }

        # Insert into arrangement filename lists after the source name
        self._insert_in_slots(src.name, [dest.name])

        self.current_idx = insert_at
        self.save_focal_points()
        return True, None

    def _ensure_dims(self, idx):
        """Return (w, h) for idx, probing the file header if unknown."""
        dims = self.image_dimensions.get(idx)
        if dims and dims[0] > 0 and dims[1] > 0:
            return dims
        if 0 <= idx < len(self.image_files):
            meta = probe_media_meta(self.image_files[idx])
            if meta:
                size = (meta["width"], meta["height"])
                self.image_dimensions[idx] = size
                self.image_meta[self.image_files[idx].name] = meta
                if meta.get("media_kind") == "video":
                    self.video_meta[idx] = {
                        "fps": float(meta.get("fps") or 30.0),
                        "frame_count": int(meta.get("frame_count") or 1),
                        "duration_ms": int(meta.get("duration_ms") or 0),
                    }
                return size
        return None

    @staticmethod
    def _cache_name(img_file) -> str:
        """What a file's cached pictures are named after: its whole name (a.jpg and a.png are two
        pictures), shortened when long, and its date and size (a replaced file is drawn again)."""
        path = Path(img_file)
        name = path.name
        if len(name.encode("utf-8")) > 120:
            name = f"{name[:30]}~{hashlib.sha256(name.encode('utf-8')).hexdigest()[:12]}"
        try:
            st = path.stat()
            stamp = f"{int(st.st_mtime)}-{st.st_size}"
        except OSError:
            stamp = ""
        return f"{name}_{hashlib.sha256(stamp.encode()).hexdigest()[:8]}"

    def thumb_path(self, img_file, work_frame=None):
        stem = self._cache_name(img_file)
        if is_video_path(img_file):
            # Include work frame in the name so scrubbing regenerates thumbs.
            wf = self._work_frame_of(img_file) if work_frame is None else work_frame
            return self.thumb_folder / f"{stem}_ve{wf}.jpg"
        return self.thumb_folder / f"{stem}.jpg"

    def preview_path(self, img_file, orientation="landscape"):
        # Everything the picture is made from is part of the name: a preview made before an edit (in
        # the other orientation, before another program changed the file, at another size) is never shown.
        placed = False
        made_from = [int(self.target_width), int(self.target_height)]
        name = Path(img_file).name
        for i, f in enumerate(self.image_files):
            if f.name == name:
                placed = self.framing_for(i)["framing"] == "place"
                made_from += [self.focal_points.get(i), self.crop_scales.get(i, DEFAULT_CROP_SCALE),
                              bool(self.flip_h.get(i)), bool(self.flip_v.get(i)), self.framing_for(i)]
                if is_video_path(f):
                    frame = self.work_frame_for(i)
                    made_from += [frame, self.place_at(i, frame), "exact colours"]   # (from 0.8.3)
                break
        key = hashlib.sha256(json.dumps(made_from, default=str).encode("utf-8")).hexdigest()[:12]
        # Place previews keep transparency.
        return self.preview_cache_folder / (
            f"{self._cache_name(img_file)}_{orientation}_{key}{'.png' if placed else '.jpg'}")

    def _render_preview(self, idx, orientation) -> bool:
        """Draw item ``idx``'s preview into the cache, in place of the ones made before."""
        img_file = self.image_files[idx]
        dest = self.preview_path(img_file, orientation)
        focal = self.focal_points.get(idx)
        if self.image_files[idx:idx + 1] != [img_file]:
            return False   # items moved: that may be another one's focal point (preview_of asks again)
        if focal is None:   # display-only centre; do not persist a focal the user never set
            dims = self._ensure_dims(idx)
            if not dims:
                return False
            focal = (dims[0] / 2, dims[1] / 2)
        if not self.align_single_image(idx, img_file, focal, self.preview_cache_folder, orientation,
                                       output_name=dest.name):
            return False
        # (up to 0.8.1 they were named <stem>_<orientation>_u8…)
        prefix = (f"{self._cache_name(img_file)}_{orientation}_", f"{img_file.stem}_{orientation}_u8")
        for old in os.listdir(self.preview_cache_folder):   # (names only: this runs for every preview)
            if old.startswith(prefix) and old != dest.name:
                try:
                    (self.preview_cache_folder / old).unlink()
                except OSError:
                    pass
        return True

    def ensure_thumbnail(self, idx):
        """Write a ~512px JPEG thumb for idx if missing. Returns path or None."""
        if not (0 <= idx < len(self.image_files)):
            return None
        return self.thumbnail_of(self.image_files[idx])

    def thumbnail_of(self, img_file):
        """``ensure_thumbnail`` for a file. Nothing here goes by position: items can move meanwhile (a drag in
        Arrange), and another clip's picture would stay in the cache under this one's name."""
        work = self._work_frame_of(img_file) if is_video_path(img_file) else None
        path = self.thumb_path(img_file, work)
        if path.exists():
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        if is_video_path(img_file):
            img = extract_video_frame(img_file, work)
            if img is None:
                return None
            h, w = img.shape[:2]
            scale = min(THUMB_MAX / max(w, 1), THUMB_MAX / max(h, 1), 1.0)
            nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
            small = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA)
            write_image(path, small, [cv2.IMWRITE_JPEG_QUALITY, 75])
            return path
        if PIL_AVAILABLE:
            try:
                with Image.open(str(img_file)) as im:
                    oriented = ImageOps.exif_transpose(im)
                    if oriented is not None:
                        im = oriented
                    im = im.convert("RGB")
                    im.thumbnail((THUMB_MAX, THUMB_MAX), Image.Resampling.LANCZOS)
                    im.save(str(path), "JPEG", quality=75, optimize=True)
                return path
            except Exception as e:
                logger.warning(f"[THUMB] PIL failed for {img_file.name}: {e}")
        img, _ = load_image_safely(img_file)
        if img is None:
            return None
        h, w = img.shape[:2]
        scale = min(THUMB_MAX / max(w, 1), THUMB_MAX / max(h, 1), 1.0)
        nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
        small = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA)
        write_image(path, small, [cv2.IMWRITE_JPEG_QUALITY, 75])
        return path

    def ensure_thumbnails(self, progress_callback=None):
        """Generate missing thumbs for every image (sequential, cheap)."""
        total = len(self.image_files)
        for idx in range(total):
            self.ensure_thumbnail(idx)
            if progress_callback:
                progress_callback(idx + 1, total, self.image_files[idx].name)

    def session_snapshot(self):
        """JSON-serializable session state for the web API."""
        images = []
        for i, f in enumerate(self.image_files):
            w, h = self.image_dimensions.get(i, (0, 0))
            focal = self.focal_points.get(i)
            meta = self.image_meta.get(f.name)
            if not meta:
                meta = probe_media_meta(f) or {}
                if meta:
                    self.image_meta[f.name] = meta
                    w, h = meta.get("width") or w, meta.get("height") or h
                    if meta.get("media_kind") == "video":
                        self.video_meta[i] = {
                            "fps": float(meta.get("fps") or 30.0),
                            "frame_count": int(meta.get("frame_count") or 1),
                            "duration_ms": int(meta.get("duration_ms") or 0),
                        }
            kind = "video" if is_video_path(f) else "image"
            entry = {
                "id": i,
                "filename": f.name,
                "path": str(f.resolve()),
                "width": w,
                "height": h,
                "bytes": meta.get("bytes") or 0,
                "format": meta.get("format"),
                "mode": meta.get("mode"),
                "dpi": meta.get("dpi"),
                "orientation": meta.get("orientation") or 1,
                "megapixels": round((w * h) / 1_000_000, 2) if w and h else 0,
                "original_name": self.original_name(i),
                "focal": [focal[0], focal[1]] if focal else None,
                "completed": i in self.completed,
                "auto_center": bool(self.auto_center_flags.get(i, False)),
                "focal_at_center": self.is_focal_at_center_idx(i),
                # Place goes further out than Fill (up to 64): shown as it is saved and exported.
                "crop_scale": (clamp_place_scale if self.framing_for(i)["framing"] == "place" else clamp_crop_scale)(
                    self.crop_scales.get(i, DEFAULT_CROP_SCALE)) if focal else DEFAULT_CROP_SCALE,
                "flip_h": bool(self.flip_h.get(i, False)),
                "flip_v": bool(self.flip_v.get(i, False)),
                **self.framing_for(i),
                "hold_frames": self.hold_of(i),
                "media_kind": kind,
            }
            if kind == "video":
                vmeta = self.video_meta.get(i) or {}
                n = int(vmeta.get("frame_count") or meta.get("frame_count") or 1)
                din, dout, dwork = default_video_range(n)
                entry.update({
                    "fps": float(vmeta.get("fps") or meta.get("fps") or 30.0),
                    "frame_count": n,
                    "duration_ms": int(vmeta.get("duration_ms") or meta.get("duration_ms") or 0),
                    "in_frame": int(self.in_frames.get(i, din)),
                    "out_frame": int(self.out_frames.get(i, dout)),
                    "work_frame": int(self.work_frames.get(i, dwork)),
                    "keyframes": self.keyframes_for(i),
                })
            images.append(entry)
        return {
            "images": images,
            "current_idx": self.current_idx,
            "target_width": self.target_width,
            "target_height": self.target_height,
            "max_zoom": self.max_zoom,
            "alignment_mode": self.alignment_mode or "landscape",
            "input_folder": str(self.input_folder.resolve()),
            "output_folder": str(self.output_folder.resolve()),
            "state_folder": str(self.state_folder.resolve()),
            "default_framing": self.default_framing,
            "virtual_media": self.virtual_media,
            "export_mode": self.export_mode,
            "in_place_exported": self.in_place_exported,
            "discarded": self.discarded_names(),
            "stats": self.get_stats(),
            "total": self.total_images,
            "completed_count": self.completed_count,
            "arrangements": {
                k: list(v) for k, v in (self.arrangements or {}).items()
            },
            "arrangement_active": self.arrangement_active or "original",
            "arrangement_reversed": bool(
                (self.arrangement_reversed or {}).get(self.arrangement_active or "original", False)
            ),
            "arrangement_methods": {
                k: str(v) for k, v in (self.arrangement_methods or {}).items() if v
            },
            "arrangement_modified": {
                k: bool(v) for k, v in (self.arrangement_modified or {}).items() if v
            },
            "arrangement_slots": ["original"] + [str(i) for i in range(1, ARRANGEMENT_SLOT_MAX + 1)],
            "ffmpeg_available": ffmpeg_available(),
            "external_merge": self.external_merge,
            "write_refused": self.write_refused,
            "version_note": self.version_note,
        }

    def crop_for(self, idx, orientation=None):
        """Return compute_crop rect for an image index, or None."""
        dims = self._ensure_dims(idx)
        if not dims:
            return None
        w, h = dims
        focal = self.focal_points.get(idx) or (w / 2, h / 2)
        orientation = orientation or self.alignment_mode or "landscape"
        if orientation == "portrait":
            tw, th = self.target_height, self.target_width
        else:
            tw, th = self.target_width, self.target_height
        x, y, cw, ch = compute_crop(
            focal[0], focal[1], w, h, tw, th, self.max_zoom,
            crop_scale=self.crop_scales.get(idx, DEFAULT_CROP_SCALE),
        )
        return {"x": x, "y": y, "w": cw, "h": ch, "orig_w": w, "orig_h": h,
                "target_w": tw, "target_h": th, "focal": [focal[0], focal[1]],
                "crop_scale": clamp_crop_scale(self.crop_scales.get(idx, DEFAULT_CROP_SCALE))}

    def export_aligned(self, output_folder, orientation="landscape", progress_callback=None):
        """Write aligned media to output_folder: images as {idx:04d}.jpg (.png when placed),
        videos as .mp4 (HAP Alpha .mov when placed)."""
        output_folder = Path(output_folder)
        if output_folder.exists() and output_folder.samefile(self.input_folder):   # however the path is written
            raise ValueError("The export folder is the folder of the originals: choose another one")
        output_folder.mkdir(parents=True, exist_ok=True)
        staging = output_folder / in_place.EXPORT_STAGING
        with in_place.folder_lock(output_folder) as free:
            if not free:
                raise RuntimeError("This set is being exported already. Wait until that export is done.")
            try:
                in_place.clear_export(output_folder)
            except OSError as e:
                raise RuntimeError(f"An export that was stopped still has a file open: {e}. Export again in a moment.") from e
            staging.mkdir(exist_ok=True)
            try:
                return self._export_into(output_folder, staging, orientation, progress_callback)
            finally:   # (after a whole export the folder is gone already)
                try:
                    in_place.clear_export(output_folder)
                except OSError as e:
                    logger.warning(f"Renders left in {staging}: {e}")

    def _export_into(self, output_folder, staging, orientation, progress_callback) -> int:
        """Render every item into ``staging``, then move the files into place: until then the export of
        before stays as it is."""
        removable = self._own_exports(output_folder)
        self.set_alignment_mode(orientation)
        total = len(self.image_files)
        written = {}  # idx -> file name in output_folder
        failed = 0

        def not_written(i, error):
            nonlocal failed
            failed += 1
            if progress_callback:
                self._emit_export_progress(progress_callback, i + 1, total, self.image_files[i].name, error=error)

        for i, img_file in enumerate(self.image_files):
            focal = self.focal_points.get(i)
            if focal is not None:
                # By name: an item that switched Fill <-> Place changes extension.
                placed = self.framing_for(i)["framing"] == "place"
                name = f"{i:04d}{('.mov' if placed else '.mp4') if self.is_video(i) else '.png' if placed else '.jpg'}"
                errors = []
                if self.is_video(i):
                    ok, err = self.align_single_video(
                        i, img_file, focal, staging, orientation, output_name=name,
                        progress_callback=progress_callback, file_index=i, file_total=total,
                    )
                else:
                    ok = self.align_single_image(
                        i, img_file, focal, staging, orientation, output_name=name, placeholder=False, errors=errors,
                    )
                    err = None
                if ok and (staging / name).is_file():
                    written[i] = name
                elif any(getattr(e, "errno", None) == errno.ENOSPC for e in errors) or "No space left" in (err or ""):
                    raise RuntimeError(f"The disk is full: {img_file.name} could not be written. Nothing was exported, "
                                       "and an earlier export is still as it was. Make room and export again.")
                else:
                    not_written(i, err or "Could not be read or written")
            if progress_callback:
                self._emit_export_progress(progress_callback, i + 1, total, img_file.name)
        if failed and not written:   # nothing to put in the place of an earlier export
            return 0

        (staging / in_place.PLACING).touch()
        keep = set()
        for i, name in list(written.items()):
            keep.add(name)
            try:
                replace_when_free(staging / name, output_folder / name)
            except OSError as e:
                logger.warning(f"[export] {name}: {e}")
                del written[i]
                not_written(i, f"{name} is open in another program (Montage?), so the earlier one stayed. "
                               "Close it there and export again")
        # Numbered files from an earlier export that this one did not write (an item that lost its
        # focal or changed its extension, a shorter list) would show the wrong picture at that place.
        for f in list(output_folder.iterdir()):
            if f.is_file() and removable(f.name) and f.name not in keep:
                try:
                    when_free(lambda: f.unlink(missing_ok=True))
                except OSError as e:
                    logger.warning(f"[export] {f.name}: {e}")
                    failed += 1
                    if progress_callback:
                        self._emit_export_progress(
                            progress_callback, total, total, f.name,
                            error=f"{f.name} of an earlier export is open in another program (Montage?) and could not "
                                  "be removed. Close it there and export again")
        self.write_export_record(output_folder, orientation, written)
        if not failed:
            in_place.clear_export(output_folder, whole=True)
        return len(written)

    def _own_exports(self, output_folder):
        """Which files in the folder an export may remove, as ``name -> bool``: numbered ones in this
        set's own export folder; in any other folder only those its fpa_export.json lists."""
        if output_folder.resolve() == self.output_folder.resolve():
            return lambda name: bool(_EXPORT_NAME.match(name))
        try:
            files = json.loads(read_when_free(output_folder / EXPORT_RECORD).decode("utf-8"))["files"]
            listed = {f["file"] for f in files}
        except (OSError, ValueError, KeyError, TypeError):
            listed = set()
        return lambda name: bool(_EXPORT_NAME.match(name)) and name in listed

    def write_export_record(self, output_folder, orientation, written: dict) -> Path:
        """``fpa_export.json`` beside the exports: for each numbered file its original, so a
        reader (Montage) never has to guess from the current order, which may have changed
        since. ``written``: index -> file name."""
        tw, th = self._export_target(orientation)
        base = Path(output_folder).resolve()
        files = []
        for i in sorted(written):
            src = self.image_files[i]
            item = {
                "file": written[i],
                "index": i,
                "source": src.name,
            }
            provenance.add_portable(item, "source_path", src.resolve(), base)
            item.update({
                "kind": "video" if self.is_video(i) else "image",
                "framing": self.framing_for(i)["framing"],
            })
            if self.hold_of(i) and not self.is_video(i):
                item["hold_frames"] = self.hold_of(i)
            if self.is_video(i):
                n = int(self.video_meta.get(i, {}).get("frame_count") or 1)
                din, dout, _ = default_video_range(n)
                item["in_frame"] = int(self.in_frames.get(i, din))
                item["out_frame"] = int(self.out_frames.get(i, dout))
                item["fps"] = float(self.video_meta.get(i, {}).get("fps") or 30.0)
            files.append(item)
        record = {
            "_meta": {
                "format": EXPORT_FORMAT,
                "version": 1,
                "exported": datetime.now().isoformat(timespec="seconds"),
                **provenance.written_meta(),
            },
        }
        provenance.add_portable(record, "source_folder", self.input_folder.resolve(), base)
        provenance.add_portable(record, "focal_points", self.json_path.resolve(), base)
        record.update({
            "target_width": tw,
            "target_height": th,
            "orientation": orientation,
            "arrangement": self.arrangement_active or "original",
            "order": [f.name for f in self.image_files],
            # What the exports were made from (focal points, framing, trims, size): an export whose
            # hash no longer matches the session is stale even when the order still matches.
            "content_hash": self.export_content_hash(orientation),
            "files": files,
        })
        path = Path(output_folder) / EXPORT_RECORD
        tmp = path.with_name(f".{EXPORT_RECORD}.tmp")   # (one left by a stopped export is written over)
        tmp.write_text(json.dumps(record, indent=1), encoding="utf-8")
        replace_when_free(tmp, path)
        return path

    def has_export(self) -> bool:
        """Whether the export folder holds numbered exports."""
        try:
            return any(_EXPORT_NAME.match(p.name) for p in self.output_folder.iterdir())
        except OSError:
            return False

    def _export_target(self, orientation):
        if orientation == "portrait":
            return self.target_height, self.target_width
        return self.target_width, self.target_height

    def export_content_hash(self, orientation="landscape", names=None) -> str:
        """sha256 over what an export is made from: the target size (as exported) and, for every
        item with a focal (the ones exported), its position, name and saved entry without the
        fields that do not change the pixels (timestamp, picture size, auto_center, work_frame).
        ``names``: the items' names as the record to compare with spells them."""
        tw, th = self._export_target(orientation)
        items = []
        for i, f in enumerate(self.image_files):
            if self.focal_points.get(i) is None:
                continue
            entry = {k: v for k, v in (self._entry_for(i) or {}).items() if k not in _EXPORT_HASH_SKIP}
            items.append([i, names[i] if names else f.name, entry])
        blob = json.dumps(
            {"target": [int(tw), int(th)], "default_framing": self.default_framing, "items": items},
            sort_keys=True, separators=(",", ":"), default=str,
        )
        return "sha256:" + hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def export_status(self) -> dict:
        """``{current, reason}`` for the last export: reason ``missing`` (no readable record, or not whole),
        ``order`` (other files or order), ``content`` (focal points / settings changed since; only
        records from 0.6.2 on carry ``content_hash``, older ones are judged by order alone) or None."""
        try:
            rec = json.loads((self.output_folder / EXPORT_RECORD).read_text(encoding="utf-8"))
            if not isinstance(rec, dict) or in_place.export_unfinished(self.output_folder):
                raise ValueError("not a JSON object, or files are missing")
        except (OSError, ValueError):
            return {"current": False, "reason": "missing"}
        order, here = rec.get("order"), [f.name for f in self.image_files]
        if not isinstance(order, list) or list(map(spelled_as(here), order)) != here:
            return {"current": False, "reason": "order"}
        saved = rec.get("content_hash")
        if saved and saved != self.export_content_hash(rec.get("orientation") or "landscape", order):
            return {"current": False, "reason": "content"}
        return {"current": True, "reason": None}

    def export_matches_order(self) -> bool:
        """Whether the last export still matches the session: same files in the same order and
        (records with ``content_hash``) the same focal points and settings."""
        return self.export_status()["current"]

    # ---------------------------------------------------------------- in place

    def original_name(self, idx) -> str:
        """The file name an item had before any in-place export (number prefix removed)."""
        name = self.image_files[idx].name
        if name in self.original_names:
            return self.original_names[name]
        if self.in_place_exported:
            # A file this tool numbered whose record went missing (duplicate, renamed).
            stripped = _IN_PLACE_PREFIX.sub("", name, count=1)
            if stripped:
                return stripped
        return name

    def in_place_names(self, orientation=None) -> list:
        """Planned names after an in-place export: ``{i:04d}_{original stem}{ext}``.

        Items with a focal get the extension of their export (.jpg / .png / .mp4 / .mov);
        items without one are kept as they are and keep their extension.
        """
        width = max(4, len(str(max(0, len(self.image_files) - 1))))
        out = []
        for i in range(len(self.image_files)):
            stem = Path(self.original_name(i)).stem
            if self.focal_points.get(i) is None:
                ext = self.image_files[i].suffix
            else:
                place = self.framing_for(i)["framing"] == "place"
                if self.is_video(i):
                    ext = ".mov" if place else ".mp4"
                else:
                    ext = ".png" if place else ".jpg"
            out.append(f"{i:0{width}d}_{stem}{ext}")
        return out

    def _is_own_media(self, path: Path) -> bool:
        """Files in the state folder's media/ (duplicates, split parts) belong to this tool."""
        if not self.virtual_media:
            return False
        try:
            path.parent.resolve().relative_to(self.extra_media_folder.resolve())
            return True
        except (OSError, ValueError):
            return False

    def tag_folder(self, path: Path) -> Path:
        """Where a file's Montage tags live: the sidecar beside the file. Duplicates and split
        parts in the state folder's media/ have their own; everything else uses the media
        folder's (``sidecar_folder``)."""
        return self.extra_media_folder if self._is_own_media(Path(path)) else self.sidecar_folder

    def tag_groups(self, names) -> dict:
        """``{tag folder: [names]}`` for session file names, the media folder first."""
        by_name = {p.name: p for p in self.image_files}
        groups = {self.sidecar_folder: []}
        for n in names:
            path = by_name.get(n)
            folder = self.tag_folder(path) if path is not None else self.sidecar_folder
            groups.setdefault(folder, []).append(n)
        return groups

    def _link_runs(self):
        """Runs without a file: a set from the phone added by 0.8.5 or older, or one whose links did not come along
        from another computer."""
        try:
            data = json.loads(read_when_free(self.state_folder / "focal_points.json").decode("utf-8"))
            linked = link_runs(self.input_folder, self.extra_media_folder, data)["linked"]
        except FileNotFoundError:
            return
        except (OSError, ValueError) as e:
            logger.warning(f"Runs not linked to their clips: {e}")
            return
        if linked:
            logger.info(f"{len(linked)} run(s) linked to their clips in {self.extra_media_folder}")

    def _move_stray_tags(self):
        """Up to v0.7 a duplicate's tags were written into the media folder's montage.json
        although the file is in the state folder's media/: move those entries beside it."""
        folder = self.extra_media_folder
        if not folder.is_dir():
            return
        names = [f.name for f in folder.iterdir()
                 if f.suffix.lower() in MEDIA_EXTENSIONS
                 and not (self.input_folder / f.name).exists()]
        try:
            moved = montage_tags.move_keys(self.sidecar_folder, folder, names)
        except (montage_tags.SidecarError, OSError) as e:
            logger.warning(f"Duplicate tags not moved to {folder}: {e}")
            return
        if moved:
            logger.info(f"Tags of {len(moved)} duplicate(s) moved to {folder}/montage.json")

    def export_in_place(self, orientation="landscape", progress_callback=None, trash=None):
        """Replace the media in input_folder with their aligned export, in the current order.

        Each item becomes ``{i:04d}_{original stem}{ext}`` in input_folder. Items without a
        focal keep their pixels and are only renamed. Replaced originals and discarded
        files go to the Trash (``trash``, default ``move_to_trash``). Everything is
        rendered into ``input_folder/.fpa_in_place`` first; an original is only touched
        after every render finished, and one that cannot be trashed is kept (renamed).
        Focal data of replaced items is reset, tags follow the new names, and the session
        reloads. Returns a report dict.
        """
        trash = trash or move_to_trash
        if self.write_refused:   # renaming the files needs a focal_points.json this app may write
            raise RuntimeError(f"Work in place is not possible here: {self.write_refused}.")
        settled = self._settle_in_place(trash)
        if settled and settled["report"]:   # that was this export, stopped earlier: not a second one on top
            self.__init__(self._config)
            self._note_external_merge(settled["note"], {})
            return settled["report"]
        try:
            montage_tags.check_sidecar(self.sidecar_folder)
        except montage_tags.SidecarError as e:
            raise RuntimeError(f"{e}. Nothing was changed: the tags could not follow the new names.") from e
        self.set_alignment_mode(orientation)
        folder = self.input_folder
        staging = folder / IN_PLACE_STAGING
        with in_place.folder_lock(folder) as free:
            if not free:
                raise in_place.InPlaceStopped("An in-place export of this folder is still running.")
            marker = in_place.read_marker(staging)
            other = in_place.other_computer(marker)
            if marker is not None and not other and not marker.get("moving"):
                raise in_place.InPlaceStopped(
                    f"The renders of a stopped export could not be deleted. Delete {staging} and export again: "
                    "no original was changed.")
            if other:
                then = "and open the set again" if marker.get("moving") else f"then put {staging} in the Trash"
                raise in_place.InPlaceStopped(
                    f"Work in place was started in this folder on {other}. Nothing was changed. When it is not "
                    f"running there any more, open the set there once. If that is not possible, wait until Dropbox is "
                    f"up to date, {then}.")
            if staging.exists() and any(staging.iterdir()):
                raise in_place.InPlaceStopped(in_place.by_hand(staging))
            in_place.forget_answer(folder)
            staging.mkdir(parents=True, exist_ok=True)
            in_place.write_marker(staging)
            try:
                montage_tags.unpark_keys(self.sidecar_folder)   # of a run whose files were moved back by hand
                record = self._render_in_place(staging, orientation, progress_callback)
                in_place.write_record(staging, record)
            except BaseException:
                try:
                    in_place.throw_away(staging)
                except OSError as e:
                    logger.warning(f"Renders left in {staging}: {e}")
                raise
            try:
                in_place.write_marker(staging, moving=True)
            except OSError as e:
                raise in_place.InPlaceStopped(
                    f"Work in place could not go on: {e}. No picture was changed. Open the set again to finish it.") from e
            report = self._finish_in_place(staging, record, trash)
            # Reload: files, dimensions and every index dict come from the new state.
            self.__init__(self._config)
        return report

    def _settle_in_place(self, trash=None):
        """Bring a folder whose Work in place run was stopped to a clean state: as before when nothing had
        been replaced yet, finished otherwise. Returns None when there was nothing to do, else ``{note,
        report}`` (report None: as before). Raises InPlaceStopped, with nothing changed, when it is another
        computer's, still running, or not clear; a run of 0.8.1 or older (no record) is left alone."""
        folder = self.input_folder
        staging = folder / IN_PLACE_STAGING
        if not staging.is_dir():
            return None
        with in_place.folder_lock(folder) as free:
            record = in_place.read_record(staging)
            if record is None:
                marker = in_place.read_marker(staging)
                if not free or in_place.other_computer(marker) or (marker and marker.get("moving")):
                    return None
                try:
                    if marker is None:
                        staging.rmdir()   # only when empty
                        return None
                    in_place.throw_away(staging)
                except OSError:
                    return None
                return {"note": "Work in place was stopped before it changed anything: the set is as it was.",
                        "report": None}
            if not free:
                raise in_place.InPlaceStopped(
                    "Work in place is still running on this folder in another window. Open the set when it is done.")
            other = in_place.other_computer(record.get("computer"))
            anyway = in_place.may_finish(folder)
            if other and not anyway:
                raise in_place.InPlaceStopped(
                    f"Work in place was started in this folder on {other} and is not done, or Dropbox has not "
                    f"caught up yet. Nothing was changed here. Open the set on {other}: it is finished there. If that "
                    f"is not possible, wait until Dropbox is up to date, then {in_place.ask_to_finish(folder)}")
            if other:   # from now on it is this computer's (with files missing, that is asked on its own)
                record["computer"] = in_place.computer()
                anyway = False
                try:
                    in_place.forget_answer(folder)
                    in_place.write_record(staging, record)
                except OSError as e:
                    raise in_place.InPlaceStopped(
                        f"Work in place could not be finished: {e}. Nothing was changed. Open the set again.") from e
            report = self._finish_in_place(staging, record, trash or move_to_trash, anyway)
        done = f"{report['exported']} replaced, {report['kept']} renamed"
        failed = f" {len(report['errors'])} could not be replaced and stayed." if report["errors"] else ""
        return {"note": f"Work in place had been stopped before it was done. It is finished now: {done}.{failed}",
                "report": report}

    def _render_in_place(self, staging, orientation, progress_callback) -> dict:
        """Render every item with a focal into ``staging``. Returns the record ``_finish_in_place`` works from."""
        folder = self.input_folder
        total = len(self.image_files)
        names = self.in_place_names(orientation)
        old_files = list(self.image_files)
        rendered = {}  # idx -> staged path
        errors = []
        for i, src in enumerate(old_files):
            focal = self.focal_points.get(i)
            if focal is not None:
                out_name = names[i]
                if self.is_video(i):
                    ok, err = self.align_single_video(
                        i, src, focal, staging, orientation, output_name=out_name,
                        progress_callback=progress_callback, file_index=i, file_total=total,
                    )
                else:
                    ok = self.align_single_image(
                        i, src, focal, staging, orientation, output_name=out_name, placeholder=False,
                    )
                    err = None if ok else "Could not render"
                staged = staging / out_name
                if ok and staged.is_file() and staged.stat().st_size > 0:
                    rendered[i] = staged
                else:
                    try:
                        staged.unlink(missing_ok=True)
                    except OSError:   # the name is too long to exist
                        pass
                    names[i] = f"{Path(out_name).stem}{src.suffix}"   # kept as it is: not the export's ending
                    errors.append({"filename": src.name, "error": err or "Could not render"})
                    if progress_callback and err:
                        self._emit_export_progress(progress_callback, i + 1, total, src.name, error=err)
            if progress_callback:
                self._emit_export_progress(progress_callback, i + 1, total, src.name)

        # A duplicate without a focal is a link to its original: give it its own copy of the picture
        # while the original is still there.
        copied = set()
        try:
            for i, src in enumerate(old_files):   # (or it is on another drive, where moving is not one step)
                if i not in rendered and (src.is_symlink() or src.stat().st_dev != staging.stat().st_dev):
                    shutil.copy2(src, staging / names[i])
                    copied.add(i)
        except OSError as e:
            raise RuntimeError(f"{old_files[i].name} could not be copied ({e}); nothing was changed.") from e

        # Written last by the session: what the finished folder's focal_points.json is made from.
        self.save_focal_points()
        try:
            data = json.loads(read_when_free(self.json_path).decode("utf-8"))
        except ValueError:
            data = {}
        at = datetime.now()
        before = data.get("_meta", {}).get("in_place_exported")
        if at.isoformat(timespec="seconds") == before:   # (tells the new file from the old one)
            at += timedelta(seconds=1)
        items = [{"old": src.name, "own": self._is_own_media(src), "new": names[i], "title": self.original_name(i),
                  "was": in_place.stamp(src), "focal": i in rendered,
                  "ready": in_place.stamp(staging / names[i]) if i in rendered or i in copied else None}
                 for i, src in enumerate(old_files)]
        gone = [item["old"] for item in items if not item["was"]]
        if gone:
            raise RuntimeError(f"{gone[0]} is not in the folder any more. Nothing was changed: open the set again.")
        discarded = [(name, self._discarded_file(name)) for name in sorted(self.discarded)]
        return {
            "version": in_place.VERSION, "computer": in_place.computer(), "at": at.isoformat(timespec="seconds"),
            "state": str(self.state_folder.resolve()) if self.virtual_media else None,
            "items": items, "errors": errors, "data": data, "orphans": list(self.foreign_orphans),
            "discarded": [{"name": name, "own": self._is_own_media(path),
                           "path": path.relative_to(self.extra_media_folder if self._is_own_media(path) else folder).as_posix(),
                           "was": in_place.stamp(path)} for name, path in discarded if path],
        }

    def _finish_in_place(self, staging, record, trash, anyway=False) -> dict:
        """The second half of ``export_in_place``, from its record alone: also run when a stopped export is
        opened again, whatever part of it was done. The record goes last."""
        folder = self.input_folder
        state = Path(record["state"]) if record["state"] else folder
        if not state.is_dir():
            state = self.state_folder
        try:
            if "final" not in record:
                self._place_in_place(staging, state / "media" if record["state"] else folder, record, trash, anyway)
                in_place.write_record(staging, record)
            self._rewrite_state_after_in_place(state, record)
            shutil.rmtree(state / CACHE_DIR_NAME, ignore_errors=True)
            for sub in (folder / "discarded" / "invalid", folder / "discarded"):
                try:
                    sub.rmdir()  # only when empty
                except OSError:
                    pass
            in_place.close(staging)
        except montage_tags.SidecarError as e:
            raise in_place.InPlaceStopped(
                f"Work in place could not be finished: {e}. No picture is lost. Put that file right, or move it out of "
                "the folder (its tags go with it), and open the set again.") from e
        except OSError as e:
            raise in_place.InPlaceStopped(
                f"Work in place could not be finished: {e}. No picture is lost. Open the set again to finish it.") from e
        return {
            "exported": len(record["rendered"]),
            "kept": len(record["items"]) - len(record["rendered"]),
            "trashed": len(record["rendered"]) + len(record["discarded"]) - len(record["still_discarded"]),
            "errors": record["errors"],
            "folder": str(folder.resolve()),
            "total": len(record["items"]),
        }

    def _place_in_place(self, staging, media, record, trash, anyway=False):
        """Originals out, renders in. Looks for every file first: with one missing or changed since, nothing is
        touched, unless the person said to go on ``anyway``: then a changed file is taken as it is, and a missing
        one leaves the set (what was saved for it stays under its old name). Adds ``final`` (the names in the
        folder), ``rendered`` and ``still_discarded`` to the record."""
        folder = self.input_folder
        items = record["items"]
        on_disk = disk_paths()   # the record may be the other computer's, which spells "ü" its own way
        known = {}   # size -> the run's own files of that size
        for own in [*(s for item in items for s in (item["was"], item["ready"]) if s), *(d["was"] for d in record["discarded"])]:
            known.setdefault(own[0], []).append(own)
        odd, gone = {}, []   # (a dict: each once, in order)

        def unknown(path):
            """``path`` when a file is there that is none of this run's: one of them, changed since."""
            path = on_disk(path)
            there = in_place.stamp(path)
            return path if there and not any(in_place.same_file(there, k) for k in known.get(there[0], ())) else None

        def kept_name(item):
            return f"{Path(item['new']).stem}{Path(item['old']).suffix}"

        def source(item):
            """Where the file was before the run, None when it is not there. (Another item's can be, by now.)"""
            path = on_disk((media if item["own"] else folder) / item.get("path", item["old"]))
            if unknown(path):
                odd[f"{path.name} has changed"] = path
            return path if in_place.same_file(in_place.stamp(path), item["was"]) else None

        ready, kept = {}, {}   # index -> where the new file is / where the file that keeps its pixels is
        for i, item in enumerate(items):
            old = source(item)
            if item["ready"]:
                new = in_place.find(staging, item["new"], item["ready"], on_disk) \
                    or in_place.find(folder, item["new"], item["ready"], on_disk)
                if new:
                    ready[i] = (new, old)
                    continue
                new = unknown(staging / item["new"])
                if new:   # not to be written over by the original
                    odd[f"{new.name} has changed"] = new
                    ready[i] = (new, old)
                    continue
            name = kept_name(item)   # in staging first: its old name can be another one's new name by now
            old = in_place.find(staging, name, item["was"], on_disk) or old \
                or in_place.find(folder, name, item["was"], on_disk)
            # (its render went when the Trash refused it; a duplicate that is a link is no picture without its original)
            if old and (item["focal"] or not item["ready"]) and not old.is_symlink():
                kept[i] = old
                continue
            now = item["new"] if item["ready"] else name
            changed = unknown(staging / now) or unknown(folder / now) \
                or (None if item["ready"] else unknown((media if item["own"] else folder) / item["old"]))
            if not changed:
                gone.append(i)
                odd[f"{item['old']} is missing"] = None
                continue
            odd[f"{changed.name} has changed"] = changed
            if item["ready"]:
                ready[i] = (changed, old)
            else:
                kept[i] = changed
        out = [(d["name"], source({**d, "old": d["name"]}), d["own"]) for d in record["discarded"]]
        if odd and not anyway:
            more = f" and {len(odd) - 3} more" if len(odd) > 3 else ""
            raise in_place.InPlaceStopped(
                f"Work in place was stopped in this folder and the files are not as it left them: "
                f"{', '.join(list(odd)[:3])}{more}. Nothing was changed now. Put them back (from the Trash), or wait "
                f"until Dropbox is up to date, and open the set again. To finish without the missing ones and with the "
                f"changed ones as they are, {in_place.ask_to_finish(folder)}")
        if gone:
            record["gone"] = [items[i]["old"] for i in gone]
            record["items"] = [item for i, item in enumerate(items) if i not in gone]
            return self._place_in_place(staging, media, record, trash, anyway)

        def discard_file(path: Path, own) -> bool:
            try:
                if own or path.is_symlink():
                    path.unlink(missing_ok=True)
                else:
                    trash(path)
                return True
            except OSError as e:
                record["errors"].append({"filename": path.name, "error": str(e)})
                return False

        for i, (new, old) in list(ready.items()):
            if old and not discard_file(old, items[i]["own"]) and items[i]["focal"]:
                # The original stays: drop its render, keep the file (renamed).
                new.unlink(missing_ok=True)
                del ready[i]
                kept[i] = old
        record["still_discarded"] = [name for name, path, own in out if path and not discard_file(path, own)]

        # Items kept as they are: move into staging under their new name. One that cannot be moved
        # (open in another program, gone, name too long) stays where it is; the rest goes on.
        for i, old in kept.items():
            name = kept_name(items[i])
            if old.parent == staging or old == on_disk(folder / name):
                continue
            try:
                replace_when_free(old, staging / name)
                kept[i] = staging / name
            except OSError as e:
                record["errors"].append({"filename": old.name, "error": f"Kept under its old name: {e}"})

        # Staged files into the folder.
        final = []
        for i in range(len(items)):
            path = kept[i] if i in kept else ready[i][0]
            if path.parent == staging:
                dest, n = folder / path.name, 2
                while dest.exists() or dest.is_symlink():
                    dest = folder / f"{path.stem}_{n}{path.suffix}"
                    n += 1
                replace_when_free(path, dest)
                path = dest
            final.append(path.name)
        record["final"] = final
        record["rendered"] = [i for i in ready if items[i]["focal"]]

    def _rewrite_state_after_in_place(self, state, record):
        """Write focal_points.json for the renamed folder and move tags to the new names. Both can be stopped
        and run again: the file says which run wrote it (``in_place_exported``), and the tags wait under
        names of their own until it is written."""
        json_path = state / "focal_points.json"
        items, final_names = record["items"], record["final"]
        try:
            now = json.loads(read_when_free(json_path).decode("utf-8"))
            known = [*(item["old"] for item in items), *(d["name"] for d in record["discarded"]),
                     *record["orphans"], *record.get("gone", [])]
            now = match_names(now, known) if isinstance(now, dict) else {}
        except (FileNotFoundError, ValueError):
            now = {}
        if file_versions.check("fpa.focal", now)[0] == file_versions.UNKNOWN:
            raise OSError(f"{json_path} was written by a newer version of this app, which can finish it")
        meta = now.get("_meta") if isinstance(now.get("_meta"), dict) else {}
        if meta.get("in_place_exported") != record["at"]:
            gone = record.get("gone", [])
            montage_tags.drop_keys(self.sidecar_folder, [name for name in gone if name in final_names])
            own = [item["old"] for item in items if item["own"]]   # these now live in the media folder
            montage_tags.park_keys(self.sidecar_folder, state / "media", own,
                                   {item["old"]: new for item, new in zip(items, final_names)})
            data = {**record["data"], **now}   # another program may have written since; nothing gets lost
            meta = {**(record["data"].get("_meta") or {}), **meta}
            meta["in_place_exported"] = record["at"]
            meta.update(provenance.written_meta())
            provenance.drop_portable(meta, "source_folder")
            out = {"_meta": meta}
            if record["state"]:
                provenance.add_portable(meta, "source_folder", self.input_folder.resolve(), state.resolve())
            for key, value in data.items():  # other tools' top-level keys (DepthSeg's _depthseg_focus)
                if key.startswith("_") and key not in OWN_TOP_KEYS:
                    out[key] = value
            for key in ("alignment_mode", "current_idx"):
                if key in data:
                    out[key] = data[key]
            for i, item in enumerate(items):
                if i not in record["rendered"] and isinstance(data.get(item["old"]), dict):
                    out[final_names[i]] = data[item["old"]]  # same pixels: focal data still fits
            seen = {*record["data"], *gone, *(d["name"] for d in record["discarded"]), *(item["old"] for item in items)}
            new_since = [name for name in now if is_entry_key(name) and name not in seen]   # added in another window
            for name in [*record["still_discarded"], *record["orphans"], *gone, *new_since]:
                if isinstance(data.get(name), dict) and name not in final_names:   # (else another picture's now)
                    out[name] = data[name]
            out["order"] = list(final_names)
            out["original_names"] = {new: item["title"] for item, new in zip(items, final_names)}
            if record["still_discarded"]:
                out["discarded"] = sorted(record["still_discarded"])
            out["arrangements"] = {"original": list(final_names)}
            out["arrangement_active"] = "original"
            tmp = json_path.with_name(f".{json_path.name}.in_place")
            try:
                tmp.write_text(json.dumps(out, indent=2), encoding="utf-8")
                with WRITE_LOCK:
                    replace_when_free(tmp, json_path)
            finally:
                tmp.unlink(missing_ok=True)
        montage_tags.unpark_keys(self.sidecar_folder)

    @staticmethod
    def _emit_export_progress(callback, done, total, name, error=None):
        if not callback:
            return
        try:
            callback(done, total, name, error=error)
        except TypeError:
            if error:
                callback(done, total, f"ERROR: {name}: {error}")
            else:
                callback(done, total, name)
    
    def get_current_image(self):
        """Load and return the current original image / work frame."""
        if 0 <= self.current_idx < len(self.image_files):
            img = self.load_media_bgr(self.current_idx)
            if img is not None:
                h, w = img.shape[:2]
                self.image_dimensions[self.current_idx] = (w, h)
            return img
        return None
    
    def get_current_focal(self):
        """Get focal point for current image."""
        return self.focal_points.get(self.current_idx)
    
    def get_prev_image(self, count=1):
        """Load previous image(s) for thumbnail."""
        prev_idx = self.current_idx - count
        if prev_idx >= 0:
            img = read_image(self.image_files[prev_idx], cv2.IMREAD_COLOR)
            if img is not None:
                return img, self.focal_points.get(prev_idx)
        return None, None
    
    def get_next_image(self, count=1):
        """Load next image(s) for thumbnail."""
        next_idx = self.current_idx + count
        if next_idx < len(self.image_files):
            img = read_image(self.image_files[next_idx], cv2.IMREAD_COLOR)
            if img is not None:
                return img, self.focal_points.get(next_idx)
        return None, None
    
    def get_prev_focal(self):
        """Get focal point coordinates for previous image."""
        prev_idx = self.current_idx - 1
        if prev_idx >= 0:
            return self.focal_points.get(prev_idx)
        return None
    
    def get_next_focal(self):
        """Get focal point coordinates for next image."""
        next_idx = self.current_idx + 1
        if next_idx < len(self.image_files):
            return self.focal_points.get(next_idx)
        return None
    
    def get_preview_image(self, orientation="landscape"):
        """Load preview image for current index (filename-keyed cache)."""
        if not (0 <= self.current_idx < len(self.image_files)):
            return None
        preview_path = self.preview_path(self.image_files[self.current_idx], orientation)
        logger.info(f"[get_preview_image] Looking for: {preview_path}, exists={preview_path.exists()}")
        if preview_path.exists():
            return read_image(preview_path, cv2.IMREAD_COLOR)
        return None
    
    # ---------------------------------------------------------------- framing

    def framing_for(self, idx) -> dict:
        """Effective framing of one item: framing, place_x/y and trim (None = whole image)."""
        e = self.framing.get(idx) or {}
        dims = self.image_dimensions.get(idx) or (None, None)
        return {
            "framing": normalize_framing(e.get("framing", self.default_framing)),
            "place_x": clamp_place(e.get("place_x", 0.5)),
            "place_y": clamp_place(e.get("place_y", 0.5)),
            "trim": normalize_trim(e.get("trim"), dims[0], dims[1]),
        }

    def set_framing(self, idx, framing=None, place_x=None, place_y=None, trim=False, save=True):
        """Update framing fields that are given (trim=False leaves trim alone, None clears it)."""
        if framing is None and place_x is None and place_y is None and trim is False:
            return False
        e = dict(self.framing.get(idx) or {})
        if framing is not None:
            e["framing"] = normalize_framing(framing)
        if place_x is not None:
            e["place_x"] = clamp_place(place_x)
        if place_y is not None:
            e["place_y"] = clamp_place(place_y)
        if trim is not False:
            self._ensure_dims(idx)
            dims = self.image_dimensions.get(idx) or (None, None)
            t = normalize_trim(trim, dims[0], dims[1])
            if t:
                e["trim"] = t
            else:
                e.pop("trim", None)
        self.framing[idx] = e
        with self._preview_generation_lock:
            self.preview_dirty.add(idx)
        if save:
            self.save_focal_points()
        return True

    def hold_of(self, idx):
        """Frames this still holds in a sequence, or None (the player's pace)."""
        return normalize_hold((self.framing.get(idx) or {}).get("hold_frames"))

    def set_hold(self, idx, frames, save=True):
        """Set (or with None clear) how many frames one still holds. Previews stay as they are."""
        e = dict(self.framing.get(idx) or {})
        hold = normalize_hold(frames)
        if hold:
            e["hold_frames"] = hold
        else:
            e.pop("hold_frames", None)
        if e:
            self.framing[idx] = e
        else:
            self.framing.pop(idx, None)
        if save:
            self.save_focal_points()

    def set_default_framing(self, framing):
        self.default_framing = normalize_framing(framing)
        self.preview_dirty.update(range(len(self.image_files)))
        self.save_focal_points()

    def apply_keyframe_place(self, idx, frame, place):
        """Write place_x/y on the keyframe at frame, and on keys that have none yet."""
        kfs = self.keyframes.get(idx) or []
        px, py = clamp_place(place[0]), clamp_place(place[1])
        for k in kfs:
            if k["frame"] == int(frame) or "place_x" not in k:
                k["place_x"], k["place_y"] = px, py

    def place_at(self, idx, frame=None):
        """(place_x, place_y) for an item, interpolated from keyframes for videos."""
        fr = self.framing_for(idx)
        default = (fr["place_x"], fr["place_y"])
        if frame is not None and self.is_video(idx):
            kfs = self.keyframes_for(idx)
            if kfs:
                return interpolate_place_from_keyframes(kfs, frame, default)
        return default

    def set_focal_point(self, x, y, auto_center=False, crop_scale=None, flip_h=None, flip_v=None,
                        keyframe_frame=None, framing=None, place_x=None, place_y=None, trim=False):
        """Set focal point for current image (in original image coordinates).

        For videos, also upserts a keyframe at keyframe_frame (or work_frame) and
        ensures In/Out endpoints exist on first set.
        """
        self._ensure_dims(self.current_idx)
        idx = self.current_idx
        
        self.focal_points[idx] = (float(x), float(y))
        self.auto_center_flags[idx] = auto_center
        if crop_scale is not None:
            self.crop_scales[idx] = clamp_place_scale(crop_scale)
        elif idx not in self.crop_scales:
            self.crop_scales[idx] = DEFAULT_CROP_SCALE
        # trim=False means "unchanged"; None clears it.
        self.set_framing(idx, framing=framing, place_x=place_x, place_y=place_y, trim=trim, save=False)
        if flip_h is not None:
            if flip_h:
                self.flip_h[idx] = True
            else:
                self.flip_h.pop(idx, None)
        if flip_v is not None:
            if flip_v:
                self.flip_v[idx] = True
            else:
                self.flip_v.pop(idx, None)
        self.completed.add(idx)
        if self.is_video(idx):
            frame = self.work_frame_for(idx) if keyframe_frame is None else int(keyframe_frame)
            # Any focal edit writes/updates the keyframe at this frame.
            self.add_or_update_keyframe(
                idx, frame, float(x), float(y),
                crop_scale=self.crop_scales.get(idx, DEFAULT_CROP_SCALE),
                create=True,
            )
            if place_x is not None or place_y is not None:
                fr = self.framing_for(idx)
                self.apply_keyframe_place(idx, frame, (fr["place_x"], fr["place_y"]))
        
        with self._preview_generation_lock:
            self.preview_dirty.add(self.current_idx)
        
        focal = (float(x), float(y))
        orientation = self.alignment_mode or "landscape"
        thread = threading.Thread(
            target=self._generate_previews_for_image,
            args=(self.current_idx, focal, orientation)
        )
        thread.daemon = True
        thread.start()
    
    def clear_focal_point(self):
        """Clear focal point for current image.

        For videos, also removes all keyframes (In/Out mid markers alike).
        """
        idx = self.current_idx
        if idx in self.focal_points:
            del self.focal_points[idx]
        if idx in self.auto_center_flags:
            del self.auto_center_flags[idx]
        if idx in self.crop_scales:
            del self.crop_scales[idx]
        self.keyframes.pop(idx, None)
        if idx in self.completed:
            self.completed.remove(idx)
        with self._preview_generation_lock:
            self.preview_dirty.add(idx)
        self.save_focal_points()
    
    def _generate_previews_for_image(self, idx, focal, orientation=None):
        """Background preview generation for a single image (current orientation only)."""
        orientation = orientation or self.alignment_mode or "landscape"
        if not (0 <= idx < len(self.image_files)):
            return
        self._render_preview(idx, orientation)
        with self._preview_generation_lock:
            self.preview_dirty.discard(idx)
        self.save_focal_points()
    
    def get_preview_generation_status(self):
        """Returns (total, dirty_or_missing_count)."""
        total = len(self.image_files)
        orientation = self.alignment_mode or "landscape"
        
        with self._preview_generation_lock:
            dirty = set(self.preview_dirty)
        
        missing = 0
        for idx, img_file in enumerate(self.image_files):
            if not self.preview_path(img_file, orientation).exists():
                missing += 1
        
        need_count = len(dirty | {i for i in range(total) if not self.preview_path(self.image_files[i], orientation).exists()})
        logger.info(f"[PREVIEW_STATUS] total={total}, dirty={len(dirty)}, missing={missing}, need_count={need_count}")
        return (total, need_count)
    
    def prepare_all_previews_async(self, progress_callback=None):
        """Generate all missing previews in background thread. Thread-safe."""
        def create_placeholder(folder, idx):
            output_name = f"{idx:04d}.jpg"
            output_path = folder / output_name
            placeholder = np.zeros((100, 100, 3), dtype=np.uint8)
            write_image(output_path, placeholder, [cv2.IMWRITE_JPEG_QUALITY, 50])
        
        def background_task():
            total = len(self.image_files)
            processed = 0
            consecutive_failures = 0
            max_consecutive_failures = 3
            
            logger.info(f"[PREVIEW] Starting background_task for {total} images")
            
            for idx in range(total):
                img_name = self.image_files[idx].name if idx < len(self.image_files) else "?"
                
                # Skip if preview file already exists
                orientation = self.alignment_mode or "landscape"
                dest = self.preview_path(self.image_files[idx], orientation)
                if dest.exists() and idx not in self.preview_dirty:
                    logger.info(f"[PREVIEW] [{idx+1}/{total}] {img_name}: Skipping - preview exists")
                    processed += 1
                    if progress_callback:
                        progress_callback(processed, total, img_name)
                    continue
                
                logger.info(f"[PREVIEW] [{idx+1}/{total}] Processing: {img_name}")
                
                # Safety: skip if too many consecutive failures
                if consecutive_failures >= max_consecutive_failures:
                    logger.warning(f"[PREVIEW] Warning: Too many consecutive failures, stopping at image {idx + 1}")
                    break
                
                if self._cancel_preview_generation:
                    logger.info(f"[PREVIEW] {img_name}: cancelled, skipping")
                    with self._preview_generation_lock:
                        self.preview_dirty.discard(idx)
                    continue
                
                focal = None
                with self._preview_generation_lock:
                    focal = self.focal_points.get(idx)
                
                logger.info(f"[PREVIEW] {img_name}: focal={focal}")
                
                if focal is None:
                    logger.info(f"[PREVIEW] {img_name}: No focal, loading image...")
                    img, load_method = load_image_safely(self.image_files[idx])
                    if img is not None:
                        h, w = img.shape[:2]
                        focal = (w / 2, h / 2)
                        consecutive_failures = 0
                        logger.info(f"[PREVIEW] {img_name}: Using display-only center at {focal}")
                    else:
                        logger.warning(f"[PREVIEW] {img_name}: Failed to load, skipping")
                        with self._preview_generation_lock:
                            self.preview_dirty.discard(idx)
                        consecutive_failures += 1
                        continue
                
                if focal is None:
                    logger.info(f"[PREVIEW] {img_name}: Still no focal, skipping")
                    with self._preview_generation_lock:
                        self.preview_dirty.discard(idx)
                    consecutive_failures += 1
                    continue
                
                if self._cancel_preview_generation:
                    logger.info(f"[PREVIEW] {img_name}: cancelled before alignment, skipping")
                    with self._preview_generation_lock:
                        self.preview_dirty.discard(idx)
                    continue
                
                consecutive_failures = 0
                
                orientation = self.alignment_mode or "landscape"
                dest = self.preview_path(self.image_files[idx], orientation)
                logger.info(f"[PREVIEW] {img_name}: Aligning {orientation}...")
                try:
                    success = self.align_single_image(
                        idx, self.image_files[idx], focal,
                        self.preview_cache_folder, orientation,
                        output_name=dest.name)
                    if not success:
                        logger.info(f"[PREVIEW] {img_name}: {orientation} skipped due to error")
                except Exception as e:
                    logger.warning(f"[PREVIEW] {img_name}: {orientation} error: {e}")
                
                logger.info(f"[PREVIEW] {img_name}: Marking complete...")
                with self._preview_generation_lock:
                    self.preview_dirty.discard(idx)
                
                processed += 1
                logger.info(f"[PREVIEW] {img_name}: Done, processed={processed}")
                
                if progress_callback:
                    img_name = self.image_files[idx].name if idx < len(self.image_files) else ""
                    progress_callback(processed, total, img_name)
            
            logger.info(f"[PREVIEW] Loop complete, saving focal points...")
            self.save_focal_points()
            logger.info(f"[PREVIEW] Saving complete, calling final callback...")
            if progress_callback:
                progress_callback(-1, total, "")
            logger.info(f"[PREVIEW] Finished")
        
        self._cancel_preview_generation = False
        thread = threading.Thread(target=background_task)
        thread.daemon = True
        thread.start()
    
    def cancel_preview_generation(self):
        """Cancel ongoing preview generation."""
        self._cancel_preview_generation = True
    
    def confirm_and_save(self):
        """Save current focal point (JSON only) and advance. No full-res write."""
        if self.current_idx not in self.focal_points:
            dims = self._ensure_dims(self.current_idx)
            if dims:
                w, h = dims
                self.focal_points[self.current_idx] = (w / 2, h / 2)
                self.auto_center_flags[self.current_idx] = True
            else:
                return False
        
        self._ensure_dims(self.current_idx)
        
        if self.current_idx not in self.completed:
            self.completed.add(self.current_idx)
        
        orientation = self.alignment_mode or "landscape"
        focal = self.focal_points[self.current_idx]
        thread = threading.Thread(
            target=self._generate_previews_for_image,
            args=(self.current_idx, focal, orientation),
        )
        thread.daemon = True
        thread.start()
        
        self.save_focal_points()
        
        if self.current_idx < len(self.image_files) - 1:
            self.current_idx += 1
        
        return True
    
    def save_aligned_image(self):
        """Save centered (non-cropped) image to output folder."""
        img = self.get_current_image()
        if img is None:
            return
        
        h, w = img.shape[:2]
        fx, fy = self.focal_points.get(self.current_idx, (w/2, h/2))
        
        center = np.array([w / 2, h / 2])
        focal = np.array([fx, fy])
        translation = center - focal
        
        M = np.float32([[1, 0, translation[0]], [0, 1, translation[1]]])
        aligned = cv2.warpAffine(img, M, (w, h), borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))
        
        output_name = f"{self.current_idx:04d}.jpg"
        output_path = self.output_folder / output_name
        write_image(output_path, aligned, [cv2.IMWRITE_JPEG_QUALITY, 95])
    
    def align_single_image(self, idx, img_file, focal, output_folder, orientation, output_name=None,
                           placeholder=True, errors=None):
        """Align a single image (or video work-frame) with given focal point.
        
        Returns True if successful, False otherwise. For videos this writes a
        preview JPEG of the work frame; use align_single_video for MP4 export.
        ``errors``: a list that gets the exception behind a False.
        """
        # Use swapped dimensions for portrait orientation
        if orientation == "portrait":
            target_w = self.target_height
            target_h = self.target_width
        else:
            target_w = self.target_width
            target_h = self.target_height
        
        if output_name is None:
            output_name = f"{idx:04d}.jpg"
        
        try:
            # Before the slow load: items can move meanwhile (a drag in Arrange, a discard), and
            # ``idx`` would then give another picture's settings. Again if they moved while these were read.
            for _ in range(5):
                now = self.position_of(img_file.name)
                idx = idx if now is None else now
                fh = bool(self.flip_h.get(idx, False))
                fv = bool(self.flip_v.get(idx, False))
                fr = self.framing_for(idx)
                crop_scale = self.crop_scales.get(idx, DEFAULT_CROP_SCALE)
                work = self.work_frame_for(idx) if is_video_path(img_file) else None
                px, py = self.place_at(idx, work)
                if now is None or self.position_of(img_file.name) == now:
                    break
            if is_video_path(img_file):
                img = extract_video_frame(img_file, work)
                load_method = "video"
            else:
                img, load_method = load_image_safely(img_file)
            if img is None and not placeholder:
                return False
            if img is None:
                logger.warning(f"[align_single_image] Failed to load {img_file.name}, creating placeholder")
                output_folder.mkdir(parents=True, exist_ok=True)
                output_path = Path(output_folder) / output_name
                placeholder = np.full((target_h, target_w, 3), 128, dtype=np.uint8)
                write_image(output_path, placeholder, [cv2.IMWRITE_JPEG_QUALITY, 50])
                return True

            h0, w0 = img.shape[:2]
            if focal is None:
                focal = (w0 / 2, h0 / 2)
            fx, fy = transform_focal_for_flips(focal[0], focal[1], w0, h0, fh, fv)
            img = apply_user_flips(img, fh, fv)
            
            if idx < len(self.image_files) and self.image_files[idx] == img_file:
                self.image_dimensions[idx] = (w0, h0)
            
            if fr["framing"] == "place":
                aligned = render_placed(
                    img, (fx, fy), target_w, target_h,
                    crop_scale=crop_scale,
                    place_x=px, place_y=py,
                    trim=flip_trim(fr["trim"], w0, h0, fh, fv),
                )
                output_name = str(Path(output_name).with_suffix(".png"))
            else:
                aligned, _ = render_aligned(
                    img, (fx, fy), target_w, target_h,
                    max_zoom=self.max_zoom,
                    crop_scale=crop_scale,
                )
            
            output_folder = Path(output_folder)
            output_folder.mkdir(parents=True, exist_ok=True)
            output_path = output_folder / output_name
            if output_path.suffix.lower() == ".png":
                write_image(output_path, aligned, [cv2.IMWRITE_PNG_COMPRESSION, 3])
            else:
                write_image(output_path, aligned, [cv2.IMWRITE_JPEG_QUALITY, 90])
            return True
        except Exception as e:
            logger.warning(f"[align_single_image] {img_file.name}: {e}")
            if errors is not None:
                errors.append(e)
            return False

    def align_single_video(self, idx, img_file, focal, output_folder, orientation,
                           output_name=None, progress_callback=None,
                           file_index=0, file_total=1):
        """Export an aligned MP4 for frames in_frame..out_frame inclusive.

        Returns (ok, error_message|None).
        """
        if orientation == "portrait":
            target_w = self.target_height
            target_h = self.target_width
        else:
            target_w = self.target_width
            target_h = self.target_height

        if output_name is None:
            output_name = f"{idx:04d}.mp4"
        output_folder = Path(output_folder)
        output_folder.mkdir(parents=True, exist_ok=True)
        output_path = output_folder / output_name

        if not ffmpeg_available():
            msg = f"ffmpeg is missing, so {img_file.name} was not exported. {ffmpeg_help()}"
            logger.warning(msg)
            return False, msg

        self._ensure_video_ranges()
        vmeta = self.video_meta.get(idx) or {}
        fps = float(vmeta.get("fps") or 30.0)
        n = max(1, int(vmeta.get("frame_count") or 1))
        in_f = int(self.in_frames.get(idx, 0))
        out_f = int(self.out_frames.get(idx, n - 1))
        in_f = max(0, min(in_f, n - 1))
        out_f = max(in_f, min(out_f, n - 1))
        frame_total = out_f - in_f + 1

        fh = bool(self.flip_h.get(idx, False))
        fv = bool(self.flip_v.get(idx, False))
        fr = self.framing_for(idx)
        placed = fr["framing"] == "place"

        if placed:
            # Transparent canvas: HAP Alpha in a .mov (TouchDesigner-native). HAP needs
            # dimensions divisible by 4; the padding stays transparent.
            output_path = output_path.with_suffix(".mov")
            enc_w = target_w + (-target_w % 4)
            enc_h = target_h + (-target_h % 4)
            cmd = [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "rawvideo",
                "-pix_fmt", "bgra",
                "-s", f"{enc_w}x{enc_h}",
                "-r", f"{fps:.6f}",
                "-i", "pipe:0",
                "-an",
                "-c:v", "hap",
                "-format", "hap_alpha",
                str(output_path),
            ]
        else:
            # Even dimensions required for yuv420p
            enc_w = target_w if target_w % 2 == 0 else target_w + 1
            enc_h = target_h if target_h % 2 == 0 else target_h + 1
            matrix = _yuv_matrix(enc_w, enc_h)
            cmd = [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "rawvideo",
                "-pix_fmt", "bgr24",
                "-s", f"{enc_w}x{enc_h}",
                "-r", f"{fps:.6f}",
                "-i", "pipe:0",
                "-an",
                # setparams: the frames say their primaries and transfer; ffmpeg 7 takes these from the frames
                # and drops the options below.
                "-vf", f"scale=out_color_matrix={matrix}:out_range=tv:{_EXACT},format=yuv420p,"
                       "setparams=color_primaries=bt709:color_trc=bt709",
                "-c:v", "libx264",
                "-pix_fmt", "yuv420p",
                "-colorspace", matrix, "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
                "-preset", "veryfast",
                "-crf", "18",
                str(output_path),
            ]
        channels = 4 if placed else 3
        done = False
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except OSError as e:
            return False, str(e)

        try:
            # Decode in..out in order with one reader: frame k of the export is decoded
            # frame in_f + k, also on variable-frame-rate files.
            read = 0
            for fi, (frame_idx, frame) in enumerate(iter_video_frames(img_file, in_f, out_f)):
                if frame is None:   # the clip ended before that frame
                    break
                read += 1
                h0, w0 = frame.shape[:2]
                interp = self.interpolate_focal_at(idx, frame_idx)
                use_focal = (interp[0], interp[1])
                use_scale = interp[2]
                fx, fy = transform_focal_for_flips(use_focal[0], use_focal[1], w0, h0, fh, fv)
                flipped = apply_user_flips(frame, fh, fv)
                if placed:
                    px, py = self.place_at(idx, frame_idx)
                    aligned = render_placed(
                        flipped, (fx, fy), target_w, target_h,
                        crop_scale=use_scale, place_x=px, place_y=py,
                        trim=flip_trim(fr["trim"], w0, h0, fh, fv),
                    )
                else:
                    aligned, _ = render_aligned(
                        flipped, (fx, fy), target_w, target_h,
                        max_zoom=self.max_zoom,
                        crop_scale=use_scale,
                    )
                if enc_w != target_w or enc_h != target_h:
                    canvas = np.zeros((enc_h, enc_w, channels), dtype=np.uint8)
                    canvas[:target_h, :target_w] = aligned
                    aligned = canvas
                try:
                    proc.stdin.write(aligned.tobytes())
                except OSError:   # ffmpeg has ended (Windows does not call it a broken pipe)
                    err = (proc.stderr.read() if proc.stderr else b"").decode("utf-8", errors="replace")
                    return False, err or "ffmpeg pipe broken"
                if progress_callback:
                    FocalPointAlignerCore._emit_export_progress(
                        progress_callback,
                        file_index, file_total,
                        f"{img_file.name} [{fi + 1}/{frame_total}]",
                    )
            try:
                proc.stdin.close()
            except OSError:   # ffmpeg has ended: it says why
                pass
            stderr = proc.stderr.read() if proc.stderr else b""
            rc = proc.wait(timeout=600)
            if read < frame_total - max(2, frame_total // 20):
                return False, f"Only {read} of {frame_total} frames of {img_file.name} could be read"
            if rc != 0:
                err = stderr.decode("utf-8", errors="replace").strip()
                return False, err or f"ffmpeg exited {rc}"
            if not output_path.is_file() or output_path.stat().st_size <= 0:
                return False, "ffmpeg produced an empty file"
            done = True
            return True, None
        except Exception as e:
            try:
                proc.kill()
            except Exception:
                pass
            return False, str(e)
        finally:
            try:
                if proc.stdin and not proc.stdin.closed:
                    proc.stdin.close()
            except Exception:
                pass
            if not done:   # half a clip must not count as this item's export
                try:
                    proc.kill()
                    proc.wait()
                    output_path.unlink(missing_ok=True)
                except OSError:
                    pass
    
    def _align_single_image_threaded(self, idx, img_file, focal, output_folder, orientation, timeout=30):
        """Wrapper to run align_single_image with timeout in a background thread."""
        result = {'success': True, 'error': None}
        
        def target():
            try:
                logger.info(f"[THREAD] Starting align_single_image for {img_file.name} ({orientation})")
                self.align_single_image(idx, img_file, focal, output_folder, orientation)
                logger.info(f"[THREAD] Completed align_single_image for {img_file.name} ({orientation})")
            except Exception as e:
                result['error'] = str(e)
                logger.warning(f"[THREAD] Exception in align_single_image for {img_file.name}: {e}")
        
        logger.info(f"[THREAD] Starting thread for {img_file.name} ({orientation})...")
        thread = threading.Thread(target=target)
        thread.daemon = True
        thread.start()
        logger.info(f"[THREAD] Waiting for thread to complete (timeout={timeout}s)...")
        thread.join(timeout)
        
        if thread.is_alive():
            logger.warning(f"[THREAD] WARNING: Thread timed out for {img_file.name} ({orientation})")
            result['success'] = False
        elif result['error']:
            logger.warning(f"[THREAD] Error in thread for {img_file.name}: {result['error']}")
            result['success'] = False
        else:
            logger.info(f"[THREAD] Thread succeeded for {img_file.name} ({orientation})")
        
        return result['success']
    
    def prepare_aligned_previews(self, orientation="landscape"):
        """Pre-generate all preview images for the given orientation (filename-keyed)."""
        self.preview_cache_folder.mkdir(parents=True, exist_ok=True)
        self.set_alignment_mode(orientation)
        
        for idx, img_file in enumerate(self.image_files):
            dest = self.preview_path(img_file, orientation)
            if dest.exists() and idx not in self.preview_dirty:
                continue
            self._render_preview(idx, orientation)
            self.preview_dirty.discard(idx)
        
        self.save_focal_points()
    
    def ensure_preview_for_current(self, orientation="landscape"):
        """Ensure preview exists for current image, generating if needed."""
        return self.ensure_preview(self.current_idx, orientation)

    def ensure_preview(self, idx, orientation="landscape"):
        """Ensure item ``idx``'s preview exists, generating it if needed (current_idx stays)."""
        if not (0 <= idx < len(self.image_files)):
            return False
        with self._preview_generation_lock:
            is_dirty = idx in self.preview_dirty
        if self.preview_path(self.image_files[idx], orientation).exists() and not is_dirty:
            return True
        success = self._render_preview(idx, orientation)
        with self._preview_generation_lock:
            self.preview_dirty.discard(idx)
        return success

    def preview_of(self, img_file, orientation="landscape"):
        """The path of a file's preview, drawn if needed; None when the file left the set or cannot be drawn."""
        for _ in range(5):   # again when its place or settings changed while it was drawn
            idx = self.position_of(img_file.name)
            if idx is None:
                return None
            asked = self.preview_path(img_file, orientation)
            drawn = self.ensure_preview(idx, orientation)
            path = self.preview_path(img_file, orientation)
            if drawn and path.exists():
                return path
            if (idx, asked) == (self.position_of(img_file.name), path):
                return None
        return None
    
    def navigate(self, direction):
        """Navigate to previous/next image."""
        new_idx = self.current_idx + direction
        logger.info(f"[navigate] direction={direction}, current_idx={self.current_idx}, new_idx={new_idx}, total={len(self.image_files)}")
        if 0 <= new_idx < len(self.image_files):
            self.current_idx = new_idx
            logger.info(f"[navigate] setting current_idx={self.current_idx}")
            return True
        logger.info(f"[navigate] navigation failed - out of bounds")
        return False
    
    def navigate_wrap(self, direction):
        """Navigate with wrapping (for preview mode)."""
        if not self.image_files:
            return False
        old_idx = self.current_idx
        self.current_idx = (self.current_idx + direction) % len(self.image_files)
        logger.info(f"[navigate_wrap] direction={direction}, old_idx={old_idx}, new_idx={self.current_idx}")
        return True
    
    def navigate_to(self, idx):
        """Navigate to specific index."""
        if 0 <= idx < len(self.image_files):
            self.current_idx = idx
            return True
        return False
    
    def page_jump(self, count):
        """Jump by specified number of images."""
        new_idx = max(0, min(len(self.image_files) - 1, self.current_idx + count))
        self.current_idx = new_idx
    
    def shift_current(self, direction):
        """Reorder current image with neighbor."""
        if direction == -1:
            if self.current_idx > 0:
                self._swap_indices(self.current_idx, self.current_idx - 1)
                return True
        else:
            if self.current_idx < len(self.image_files) - 1:
                self._swap_indices(self.current_idx, self.current_idx + 1)
                return True
        return False

    def move_image(self, from_index, to_index):
        """Move image from from_index to to_index, shifting other images accordingly."""
        if from_index == to_index or not (0 <= from_index < len(self.image_files)) or not (0 <= to_index < len(self.image_files)):
            return False
        
        old_files = list(self.image_files)
        old_to_new = {}
        
        new_files = list(old_files)
        file_moved = new_files.pop(from_index)
        new_files.insert(to_index, file_moved)
        
        for new_idx, path in enumerate(new_files):
            for old_idx, old_path in enumerate(old_files):
                if old_path == path:
                    old_to_new[old_idx] = new_idx
                    break
        
        self.image_files = new_files
        
        new_focal = {}
        new_completed = set()
        new_auto_center = {}
        new_dimensions = {}
        new_crop_scales = {}
        
        for old_idx, focal in self.focal_points.items():
            new_idx = old_to_new.get(old_idx, old_idx)
            new_focal[new_idx] = focal
        
        for old_idx in self.completed:
            new_idx = old_to_new.get(old_idx, old_idx)
            new_completed.add(new_idx)
        
        for old_idx, flag in self.auto_center_flags.items():
            new_idx = old_to_new.get(old_idx, old_idx)
            new_auto_center[new_idx] = flag
        
        for old_idx, dims in self.image_dimensions.items():
            new_idx = old_to_new.get(old_idx, old_idx)
            new_dimensions[new_idx] = dims

        for old_idx, scale in self.crop_scales.items():
            new_idx = old_to_new.get(old_idx, old_idx)
            new_crop_scales[new_idx] = scale

        new_flip_h = {}
        new_flip_v = {}
        for old_idx, flag in self.flip_h.items():
            if flag:
                new_flip_h[old_to_new.get(old_idx, old_idx)] = True
        for old_idx, flag in self.flip_v.items():
            if flag:
                new_flip_v[old_to_new.get(old_idx, old_idx)] = True
        
        self.focal_points = new_focal
        self.completed = new_completed
        self.auto_center_flags = new_auto_center
        self.image_dimensions = new_dimensions
        self.crop_scales = new_crop_scales
        self.flip_h = new_flip_h
        self.flip_v = new_flip_v
        for name in ("framing", *self._VIDEO_DICTS):
            setattr(self, name, {old_to_new.get(k, k): v for k, v in getattr(self, name).items()})
        
        old_current = self.current_idx
        self.current_idx = old_to_new.get(old_current, old_current)
        
        self.save_focal_points()
        return True

    def _swap_indices(self, i, j):
        """Swap images at indices i and j."""
        self.image_files[i], self.image_files[j] = self.image_files[j], self.image_files[i]
        
        new_focal = {}
        for idx, focal in self.focal_points.items():
            if idx == i:
                new_focal[j] = focal
            elif idx == j:
                new_focal[i] = focal
            else:
                new_focal[idx] = focal
        self.focal_points = new_focal
        
        new_auto = {}
        for idx, flag in self.auto_center_flags.items():
            if idx == i:
                new_auto[j] = flag
            elif idx == j:
                new_auto[i] = flag
            else:
                new_auto[idx] = flag
        self.auto_center_flags = new_auto

        new_scales = {}
        for idx, scale in self.crop_scales.items():
            if idx == i:
                new_scales[j] = scale
            elif idx == j:
                new_scales[i] = scale
            else:
                new_scales[idx] = scale
        self.crop_scales = new_scales

        def _swap_flag_map(d):
            out = {}
            for idx, flag in d.items():
                if not flag:
                    continue
                if idx == i:
                    out[j] = True
                elif idx == j:
                    out[i] = True
                else:
                    out[idx] = True
            return out
        self.flip_h = _swap_flag_map(self.flip_h)
        self.flip_v = _swap_flag_map(self.flip_v)
        for name in ("framing", *self._VIDEO_DICTS):
            setattr(self, name, {
                (j if k == i else i if k == j else k): v for k, v in getattr(self, name).items()
            })
        
        new_completed = set()
        for idx in self.completed:
            if idx == i:
                new_completed.add(j)
            elif idx == j:
                new_completed.add(i)
            else:
                new_completed.add(idx)
        self.completed = new_completed
        
        self.save_focal_points()
    
    def discarded_names(self):
        """Discarded file names that can still be restored (file still present)."""
        out = []
        for name in sorted(self.discarded):
            if self._discarded_file(name) is not None:
                out.append(name)
        return out

    def _discarded_file(self, name: str):
        if self.virtual_media:
            for folder in (self.input_folder, self.extra_media_folder):
                f = folder / name
                if f.is_file():
                    return f
            return None
        for f in (self.input_folder / "discarded" / name,
                  self.input_folder / "discarded" / "invalid" / name):
            if f.is_file():
                return f
        return None

    def restore_discarded(self, name: str):
        """Bring a discarded file back at the end of the list. Returns (ok, error|None)."""
        name = spelled_as(self.discarded)(name)
        if name not in self.discarded:
            return False, f"Not discarded: {name}"
        src = self._discarded_file(name)
        if src is None:
            return False, f"File is gone: {name}"
        meta = probe_media_meta(src)
        if meta is None:
            return False, f"Cannot read {name}"
        if self.virtual_media:
            path = src
        else:
            path = self.input_folder / name
            if path.exists():
                return False, f"{name} already exists in the folder"
            shutil.move(str(src), str(path))
        self.discarded.discard(name)
        idx = len(self.image_files)
        self.image_files.append(path)
        self.image_dimensions[idx] = (meta["width"], meta["height"])
        self.image_meta[name] = meta
        if meta.get("media_kind") == "video":
            self.video_meta[idx] = {
                "fps": float(meta.get("fps") or 30.0),
                "frame_count": int(meta.get("frame_count") or 1),
                "duration_ms": int(meta.get("duration_ms") or 0),
            }
        entry = self.discarded_entries.pop(name, None)
        if entry and self._apply_saved_entry(idx, entry, path):
            self.completed.add(idx)
        self.preview_dirty.add(idx)
        self.save_focal_points()
        return True, None

    def _drop_cached(self, img_file):
        """Delete a file's thumbnail and previews. One that Windows refuses to delete (the page is loading it)
        stays: it is never shown for another picture, and what is going on must not stop halfway for it."""
        for path in (self.thumb_path(img_file), self.preview_path(img_file, "landscape"),
                     self.preview_path(img_file, "portrait")):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    def _free_name(self, name: str, folders) -> str:
        """``name``, or '{stem}_{n}{suffix}' when a file in ``folders`` has it (however it is spelled)."""
        taken = set()
        for folder in folders:
            try:
                taken.update(map(folded, os.listdir(folder)))
            except OSError:
                pass
        if folded(name) not in taken:
            return name
        taken.update(map(folded, [*self._names_here(), *self.discarded, *self.foreign_orphans]))
        stem, suffix = Path(name).stem, Path(name).suffix
        n = 2
        while folded(f"{stem}_{n}{suffix}") in taken:
            n += 1
        return f"{stem}_{n}{suffix}"

    def _make_room_in_discarded(self, name: str) -> None:
        """A file set aside before under ``name`` gets a free one ('a_2.jpg'), in the list too, with its entry and
        tags: the one that is set aside now keeps the name, which stills, slots and Undo know it by. The new name
        is saved before the file gets it and the old one goes after, so a stop in between leaves it in the list."""
        discard_folder = self.input_folder / "discarded"
        for folder in (discard_folder, discard_folder / "invalid"):
            try:
                there = [n for n in os.listdir(folder) if folded(n) == folded(name) and (folder / n).is_file()]
            except OSError:
                continue
            for old in there:
                listed = next((n for n in self.discarded if self._discarded_file(n) == folder / old), None)
                if listed is None and folder != discard_folder:
                    continue   # nothing goes over a damaged file here
                new = self._free_name(old, [folder])
                if listed is not None:
                    self._list_discarded_as(listed, new)
                    self.save_focal_points()
                try:
                    when_free(lambda: os.replace(folder / old, folder / new))
                except OSError:
                    if listed is not None:
                        self._unlist_discarded(new)
                        self.save_focal_points()
                    raise
                logger.info(f"[ALIGNER discard] {old} was set aside before: now {new}")
                if listed is not None:
                    self.discarded.discard(listed)
                    self.discarded_entries.pop(listed, None)
                    self.save_focal_points()

    def _list_discarded_as(self, listed: str, new: str) -> None:
        """Put ``new`` in the list of discarded files with what is known of ``listed``."""
        self.discarded.add(new)
        entry = self.discarded_entries.get(listed)
        if entry is not None:
            self.discarded_entries[new] = entry
            extra = {k: v for k, v in entry.items() if k not in OWN_ENTRY_KEYS}
            if extra:
                self.foreign_entry[new] = extra
        if listed in self.original_names:
            self.original_names[new] = self.original_names[listed]
        try:
            montage_tags.copy_key(self.input_folder, listed, new)
        except (montage_tags.SidecarError, OSError) as e:
            logger.warning(f"montage.json tags not copied to {new}: {e}")

    def _unlist_discarded(self, name: str) -> None:
        self.discarded.discard(name)
        for d in (self.discarded_entries, self.foreign_entry, self.original_names):
            d.pop(name, None)
        try:
            montage_tags.drop_keys(self.input_folder, [name])
        except (montage_tags.SidecarError, OSError) as e:
            logger.warning(f"montage.json tags of {name} kept: {e}")

    def _part_from_discarded(self) -> None:
        """On opening: a picture that came in under the name of a discarded one shares its entry and tags, and what
        is set for it from now on would be the discarded one's too. So that one gets its own name now."""
        if self.virtual_media or self.write_refused or self._disk_stamp is None:
            return
        here = {folded(f.name): f for f in self.image_files}
        for name in sorted(self.discarded):
            live, aside = here.get(folded(name)), self._discarded_file(name)
            if live is None or aside is None:
                continue
            try:
                # The same picture twice: a discard on another computer that is still being synced.
                if not filecmp.cmp(live, aside, shallow=False):
                    self._make_room_in_discarded(name)
            except OSError as e:
                logger.warning(f"{name} in discarded keeps the name of a picture in the set: {e}")

    def discard_current(self, save=True):
        """Move current image to discarded folder, preserving arrange order."""
        if not (0 <= self.current_idx < len(self.image_files)):
            return
        current_file = self.image_files[self.current_idx]
        discarded_idx = self.current_idx
        stem = current_file.stem
        logger.info(f"[ALIGNER discard_current] START: current_idx={self.current_idx}, total_images={len(self.image_files)}, file={current_file.name}")
        
        if not self.virtual_media:
            discard_folder = self.input_folder / "discarded"
            discard_folder.mkdir(exist_ok=True)
            dest = discard_folder / current_file.name
            # Windows: a file just read is let go a moment later. (shutil.move would copy it first, and leave that
            # copy behind when the file stays in use.)
            self._make_room_in_discarded(current_file.name)
            when_free(lambda: os.replace(current_file, dest))
        self.discarded.add(current_file.name)
        entry = self._entry_for(discarded_idx)
        extra = self.foreign_entry.get(current_file.name)   # another tool's keys stay with it
        if extra:
            entry = {**extra, **(entry or {})}
        if entry is not None:
            self.discarded_entries[current_file.name] = entry
        else:
            self.discarded_entries.pop(current_file.name, None)
        
        self._drop_cached(current_file)
        self._drop_index(discarded_idx)
        
        if save:
            self.save_focal_points()
        logger.info(f"[ALIGNER discard_current] DONE: current_idx={self.current_idx}, total_images={len(self.image_files)}")
    
    def apply_arrange_order(self, display_order, mark_draft=True):
        """Apply display order (list mapping new position -> original index) to image_files and all dictionaries."""
        if len(display_order) != len(self.image_files):
            logger.warning(f"[ALIGNER apply_arrange_order] Length mismatch: {len(display_order)} vs {len(self.image_files)}")
            return False
        if sorted(display_order) != list(range(len(self.image_files))):
            logger.warning("[ALIGNER apply_arrange_order] Not every item once")   # one would be lost
            return False
        
        logger.info(f"[ALIGNER apply_arrange_order] Applying order: first 5={display_order[:5]}")
        
        new_files = [self.image_files[i] for i in display_order]
        new_framing = {}
        new_focal = {}
        new_completed = set()
        new_auto_center = {}
        new_dimensions = {}
        new_crop_scales = {}
        new_flip_h = {}
        new_flip_v = {}
        new_in = {}
        new_out = {}
        new_work = {}
        new_keyframes = {}
        new_vmeta = {}
        
        for new_pos, orig_idx in enumerate(display_order):
            if orig_idx in self.focal_points:
                new_focal[new_pos] = self.focal_points[orig_idx]
            if orig_idx in self.completed:
                new_completed.add(new_pos)
            if orig_idx in self.auto_center_flags:
                new_auto_center[new_pos] = self.auto_center_flags[orig_idx]
            if orig_idx in self.image_dimensions:
                new_dimensions[new_pos] = self.image_dimensions[orig_idx]
            if orig_idx in self.crop_scales:
                new_crop_scales[new_pos] = self.crop_scales[orig_idx]
            if self.flip_h.get(orig_idx):
                new_flip_h[new_pos] = True
            if self.flip_v.get(orig_idx):
                new_flip_v[new_pos] = True
            if orig_idx in self.framing:
                new_framing[new_pos] = self.framing[orig_idx]
            if orig_idx in self.in_frames:
                new_in[new_pos] = self.in_frames[orig_idx]
            if orig_idx in self.out_frames:
                new_out[new_pos] = self.out_frames[orig_idx]
            if orig_idx in self.work_frames:
                new_work[new_pos] = self.work_frames[orig_idx]
            if orig_idx in self.keyframes:
                new_keyframes[new_pos] = list(self.keyframes[orig_idx])
            if orig_idx in self.video_meta:
                new_vmeta[new_pos] = self.video_meta[orig_idx]
        
        old_order = [i for i in range(len(self.image_files))]
        if display_order != old_order:
            old_to_new = {orig_idx: new_pos for new_pos, orig_idx in enumerate(display_order)}
            self.image_files = new_files
            self.focal_points = new_focal
            self.completed = new_completed
            self.auto_center_flags = new_auto_center
            self.image_dimensions = new_dimensions
            self.crop_scales = new_crop_scales
            self.flip_h = new_flip_h
            self.flip_v = new_flip_v
            self.framing = new_framing
            self.in_frames = new_in
            self.out_frames = new_out
            self.work_frames = new_work
            self.keyframes = new_keyframes
            self.video_meta = new_vmeta
            self.current_idx = old_to_new.get(self.current_idx, 0)
            self.preview_dirty = {
                old_to_new[idx] for idx in self.preview_dirty if idx in old_to_new
            }
            if mark_draft:
                self.mark_arrange_draft()
            
            logger.info(f"[ALIGNER apply_arrange_order] DONE, new order: {[f.name[:20] for f in self.image_files[:5]]}")
            return True
        else:
            logger.info("[ALIGNER apply_arrange_order] No change needed")
            return True
    
    def verify_and_fix_preview_integrity(self):
        """Ensure preview files are incrementally named 0, 1, 2, ... without gaps."""
        logger.info(f"[ALIGNER verify_and_fix] Starting integrity check for {len(self.image_files)} images")
        
        for orientation in ["landscape", "portrait"]:
            folder = self.preview_landscape_folder if orientation == "landscape" else self.preview_portrait_folder
            if not folder or not folder.exists():
                continue
            
            # First, clean up any stray temp files from previous failed renames
            for f in folder.glob("__temp_*.jpg"):
                logger.warning(f"[ALIGNER verify_and_fix] Deleting stray temp file: {f.name}")
                f.unlink()
            
            # Get all preview files and their indices
            existing_files = {}
            for f in folder.glob("*.jpg"):
                try:
                    idx = int(f.stem)
                    existing_files[idx] = f
                except ValueError:
                    pass
            
            logger.info(f"[ALIGNER verify_and_fix] {orientation}: found indices {sorted(existing_files.keys())}")
            
            # Check for gaps and renumber
            expected_count = len(self.image_files)
            if len(existing_files) != expected_count:
                logger.warning(f"[ALIGNER verify_and_fix] {orientation}: mismatch! have {len(existing_files)}, expected {expected_count}")
            
            # Now verify and fix: indices should be 0, 1, 2, ... up to expected_count-1
            needs_fix = False
            for expected_idx in range(expected_count):
                if expected_idx not in existing_files:
                    logger.warning(f"[ALIGNER verify_and_fix] {orientation}: missing index {expected_idx}")
                    needs_fix = True
                    break
            
            if not needs_fix:
                # Also check if any index is >= expected_count (out of bounds)
                max_idx = max(existing_files.keys()) if existing_files else -1
                if max_idx >= expected_count:
                    logger.warning(f"[ALIGNER verify_and_fix] {orientation}: has index {max_idx} >= {expected_count}")
                    needs_fix = True
            
            if not needs_fix:
                continue
            
            # Fix: rebuild preview files in correct order
            logger.info(f"[ALIGNER verify_and_fix] {orientation}: rebuilding previews...")
            
            # First, collect what's valid
            valid_originals = {}
            for idx, f in existing_files.items():
                if 0 <= idx < expected_count:
                    valid_originals[idx] = f
            
            # Rename to temporary names first (to avoid collisions)
            temp_files = {}
            for idx, f in valid_originals.items():
                temp_name = f"__temp_{idx:04d}.jpg"
                temp_path = folder / temp_name
                f.rename(temp_path)
                temp_files[idx] = temp_path
            
            # Now rename to final correct names
            for idx, temp_path in sorted(temp_files.items()):
                final_name = f"{idx:04d}.jpg"
                final_path = folder / final_name
                logger.info(f"[ALIGNER verify_and_fix] {orientation}: {temp_path.name} -> {final_name}")
                temp_path.rename(final_path)
            
            logger.info(f"[ALIGNER verify_and_fix] {orientation}: done")
    
    def reset_all(self):
        """Reset all focal points and preview images."""
        for idx in list(self.focal_points.keys()):
            del self.focal_points[idx]
        self.completed.clear()
        self.auto_center_flags.clear()
        self.crop_scales.clear()
        self.keyframes.clear()
        self.flip_h.clear()
        self.flip_v.clear()
        self.framing.clear()
        
        if self.json_path.exists():
            self.json_path.unlink()
        
        self.cleanup_preview_folders()
        
        self.current_idx = 0
        self.alignment_mode = None
        self.save_focal_points()
    
    def cleanup_preview_folders(self):
        """Remove cache/preview folders after export (a picture being loaded stays: see ``_drop_cached``)."""
        shutil.rmtree(self.cache_root, ignore_errors=True)
    
    def _migrate_preview_naming(self):
        """Migrate from 1-based to 0-based preview naming."""
        for orientation in ["landscape", "portrait"]:
            folder = self.preview_landscape_folder if orientation == "landscape" else self.preview_portrait_folder
            if not folder or not folder.exists():
                continue
            
            files = list(folder.iterdir())
            has_1based = any(f.stem.isdigit() and int(f.stem) > 0 for f in files if f.is_file() and f.suffix.lower() == '.jpg')
            
            if not has_1based:
                continue
            
            logger.info(f"[ALIGNER _migrate_preview_naming] Migrating {orientation} folder from 1-based to 0-based naming")
            
            for f in list(folder.iterdir()):
                if f.is_file() and f.suffix.lower() == '.jpg':
                    try:
                        old_num = int(f.stem)
                        new_num = old_num - 1
                        if new_num >= 0:
                            new_name = f"{new_num:04d}.jpg"
                            new_path = folder / new_name
                            logger.info(f"[ALIGNER _migrate_preview_naming] {f.name} -> {new_name}")
                            f.rename(new_path)
                    except ValueError:
                        pass
        
        logger.info(f"[ALIGNER _migrate_preview_naming] DONE")
    
    def _renumber_previews(self, from_index, old_image_count):
        """Shift preview indices down by 1 for all indices >= from_index (0-based)."""
        logger.info(f"[ALIGNER _renumber_previews] from_index={from_index}, old_image_count={old_image_count}")
        
        for orientation in ["landscape", "portrait"]:
            folder = self.preview_landscape_folder if orientation == "landscape" else self.preview_portrait_folder
            if not folder or not folder.exists():
                continue
            
            files_to_rename = []
            for i in range(from_index, old_image_count):
                old_name = f"{i:04d}.jpg"
                old_path = folder / old_name
                if old_path.exists():
                    files_to_rename.append((old_path, i))
            
            files_to_rename.sort(key=lambda x: x[1], reverse=True)
            
            for old_path, idx in files_to_rename:
                new_name = f"{idx:04d}.jpg"
                new_path = folder / new_name
                logger.info(f"[ALIGNER _renumber_previews] {orientation}: {old_path.name} -> {new_name}")
                old_path.rename(new_path)
        
        logger.info(f"[ALIGNER _renumber_previews] DONE")
    
    def get_preview_folder(self, orientation="landscape"):
        """Get the preview cache folder (filename-keyed files live here)."""
        return self.preview_cache_folder
    
    def is_preview_ready(self, orientation="landscape"):
        """Check if preview files exist for every image."""
        if not self.image_files:
            return False
        return all(self.preview_path(f, orientation).exists() for f in self.image_files)
    
    def get_preview_image_count(self, orientation="landscape"):
        """Get count of existing preview images for orientation."""
        return sum(1 for f in self.image_files if self.preview_path(f, orientation).exists())
    
    def set_alignment_mode(self, mode):
        """Set the alignment mode (landscape/portrait/None for original)."""
        self.alignment_mode = mode
        self.save_focal_points()
    
    def get_stats(self):
        """Return statistics about the current session."""
        total = len(self.image_files)
        with_focal = len(self.focal_points)
        
        center_count = 0
        for idx, focal in self.focal_points.items():
            dims = self.image_dimensions.get(idx)
            if dims:
                center_x = dims[0] / 2
                center_y = dims[1] / 2
                if abs(focal[0] - center_x) <= 1 and abs(focal[1] - center_y) <= 1:
                    center_count += 1
        
        return {
            'total': total,
            'with_focal': with_focal,
            'center_focal': center_count,
            'without_focal': total - with_focal,
            'input_folder': str(self.input_folder),
            'output_folder': str(self.output_folder),
            'target_width': self.target_width,
            'target_height': self.target_height,
        }
    
    def is_complete(self):
        """Check if all images have focal points."""
        return len(self.completed) == len(self.image_files)
    
    def get_current_filename(self):
        """Get filename of current image."""
        if 0 <= self.current_idx < len(self.image_files):
            return self.image_files[self.current_idx].name
        return ""
    
    def is_current_completed(self):
        """Check if current image has a focal point."""
        return self.current_idx in self.completed
    
    def is_focal_at_center(self):
        """Check if current focal point is at image center."""
        return self.is_focal_at_center_idx(self.current_idx)
    
    def is_focal_at_center_idx(self, idx):
        """Check if focal point at given index is at image center."""
        focal = self.focal_points.get(idx)
        dims = self.image_dimensions.get(idx)
        if focal and dims:
            center_x = dims[0] / 2
            center_y = dims[1] / 2
            return abs(focal[0] - center_x) <= 1 and abs(focal[1] - center_y) <= 1
        return False