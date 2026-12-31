"""A picture is asked for by its name: a new order between the page and the engine (a drag, a sort, another
window) must never put another picture in its place, or save another order than the one shown."""
import shutil
import struct
import subprocess
import threading

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

import aligner_core
import api.app as api_app

COLORS = {"a.jpg": (200, 60, 60), "b.jpg": (60, 200, 60), "c.jpg": (60, 60, 200), "d.jpg": (200, 200, 60)}   # BGR
CLIPS = {"e.mp4": (60, 200, 200), "f.mp4": (200, 60, 200)}
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg to make a clip")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")
    folder = tmp_path / "set"
    folder.mkdir()
    for name, color in COLORS.items():
        cv2.imwrite(str(folder / name), np.full((240, 320, 3), color, np.uint8))
    if shutil.which("ffmpeg"):
        for name, (b, g, r) in CLIPS.items():
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=0x{r:02x}{g:02x}{b:02x}:size=320x240:rate=10",
                            "-frames:v", "5", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(folder / name)], check=True)
    with TestClient(api_app.app) as c:
        assert c.post("/session", json={"input_folder": str(folder), "target_width": 320, "target_height": 240}).status_code == 200
        yield c
        c.delete("/session")


def names(session):
    return [im["filename"] for im in session["images"]]


def shown(jpeg: bytes) -> str:
    """Which of the pictures this is."""
    b = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    middle = b[b.shape[0] // 2, b.shape[1] // 2].astype(int)
    return min({**COLORS, **CLIPS}.items(), key=lambda kv: np.abs(middle - kv[1]).sum())[0]


def test_a_picture_is_the_one_named_whatever_its_place(client):
    before = client.get("/session").json()["images"]
    client.post("/order", json={"order": [*range(1, len(before)), 0]})
    for im in before:
        kinds = ["thumb", "preview", "original", "frame"] if im["filename"] in COLORS or shutil.which("ffmpeg") else []
        for kind in kinds:
            r = client.get(f"/media/{kind}/{im['id']}", params={"n": im["filename"]})
            assert r.status_code == 200 and shown(r.content) == im["filename"], (kind, im["filename"])


@needs_ffmpeg
def test_a_clip_that_plays_is_the_one_named(client):
    before = client.get("/session").json()["images"]
    client.post("/order", json={"order": [*range(len(before) - 1, -1, -1)]})
    for im in before:
        r = client.get(f"/media/play/{im['id']}", params={"n": im["filename"]})
        if im["filename"] in COLORS:
            assert r.status_code == 404
        else:
            size = struct.unpack(">dI", r.content[:12])[1]
            assert shown(r.content[12:12 + size]) == im["filename"]


def test_a_name_that_is_gone_shows_nothing(client):
    client.post("/discard?index=1")
    for kind in ("thumb", "preview", "original", "frame", "play"):
        assert client.get(f"/media/{kind}/1", params={"n": "b.jpg"}).status_code == 404, kind
    assert shown(client.get("/media/thumb/1").content) == "c.jpg"   # without a name: by its place, as before
    assert client.get("/media/original/99").status_code == 404
    assert client.get("/media/original/99", params={"n": "a.jpg"}).status_code == 200


def test_an_order_by_names_holds_whatever_the_engine_had(client):
    first = names(client.get("/session").json())
    client.post("/order", json={"order": [*range(len(first) - 1, -1, -1)]})   # another window
    want = [first[2], first[0], *first[3:], first[1]]
    r = client.post("/order", json={"names": want})
    assert r.status_code == 200 and names(r.json()) == want
    folder = r.json()["input_folder"]
    client.delete("/session")
    assert names(client.post("/session", json={"input_folder": folder}).json()) == want


def test_an_order_of_other_pictures(client):
    first = names(client.get("/session").json())
    client.post("/discard?index=0")
    r = client.post("/order", json={"names": first[::-1]})   # one was discarded meanwhile: the others as asked
    assert r.status_code == 200 and names(r.json()) == first[:0:-1]
    r = client.post("/order", json={"names": first[1:3]})   # pictures the page does not know of
    assert r.status_code == 409 and names(client.get("/session").json()) == first[:0:-1]
    assert client.post("/order", json={"names": [first[1]] * (len(first) - 1)}).status_code == 409
    assert client.post("/order", json={}).status_code == 400


def test_a_sort_that_ends_after_a_drag(client, monkeypatch):
    """The sort's positions are those of the order it began with."""
    import arrange_auto
    core = api_app._session
    sort = arrange_auto.sort_indices_by_color
    want = [core.image_files[i].name for i in sort(list(core.image_files), frame_indices=[None] * 6)[0]]

    def slow(paths, **kw):
        order = sort(paths, **kw)
        core.apply_arrange_order([*range(1, len(paths)), 0])
        return order
    monkeypatch.setattr(arrange_auto, "sort_indices_by_color", slow)
    ok, _ = core.auto_arrange("color")
    assert ok and core.current_order_names() == want


def moved_during(monkeypatch, name, core):
    """The order changes, once, while the core is in ``name``."""
    real, once = getattr(aligner_core, name), threading.Event()

    def moving(*a, **kw):
        if not once.is_set():
            once.set()
            core.apply_arrange_order([*range(1, len(core.image_files)), 0])
        return real(*a, **kw)
    monkeypatch.setattr(aligner_core, name, moving)
    return once


@needs_ffmpeg
def test_a_new_order_while_a_thumbnail_is_made(client, monkeypatch):
    core = api_app._session
    for old in core.thumb_folder.glob("*"):
        old.unlink()
    once = moved_during(monkeypatch, "is_video_path", core)
    clip = next(i for i, f in enumerate(core.image_files) if f.name == "e.mp4")
    for _ in range(2):   # the second time from the cache
        assert shown(client.get(f"/media/thumb/{clip}", params={"n": "e.mp4"}).content) == "e.mp4"
    assert once.is_set()


@pytest.mark.parametrize("moment", ["align_single_image", "place_at", "_render_preview"])
def test_a_new_order_while_a_preview_is_drawn(client, tmp_path, monkeypatch, moment):
    """It is there, with this picture's own flip, size and focal point."""
    half = np.zeros((240, 320, 3), np.uint8)
    half[:, :160], half[:, 160:] = COLORS["a.jpg"], COLORS["b.jpg"]
    for name in COLORS:
        cv2.imwrite(str(tmp_path / "set" / name), half)
    client.post("/focal", json={"index": 0, "x": 120, "y": 90, "crop_scale": 2, "flip_h": True})
    client.post("/focal", json={"index": 1, "x": 200, "y": 150})
    core = api_app._session
    ask = lambda: client.get("/media/preview/0", params={"n": "a.jpg"})  # noqa: E731
    want = ask().content
    for old in core.preview_cache_folder.glob("*"):
        old.unlink()
    real, moved = getattr(core, moment), []

    def moving(*a, **kw):
        if not moved:
            moved.append(core.apply_arrange_order([*range(1, len(core.image_files)), 0]))
        return real(*a, **kw)
    monkeypatch.setattr(core, moment, moving)
    r = ask()
    assert moved and r.status_code == 200 and r.content == want
    assert ask().content == want
