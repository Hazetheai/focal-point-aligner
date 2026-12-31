"""/media/play: a clip's frames in one go, the same ones as asked for one by one."""
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.request

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from api import app as api_app

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")     # not the settings of whoever runs this
    folder = tmp_path / "set"
    folder.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30", "-frames:v", "20",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(folder / "clip.mp4")], check=True)
    cv2.imwrite(str(folder / "still.jpg"), np.zeros((40, 60, 3), np.uint8))
    with TestClient(api_app.app) as c:
        assert c.post("/session", json={"input_folder": str(folder)}).status_code == 200
        yield c
        c.delete("/session")


def frames(body: bytes):
    out = []
    while body:
        at, size = struct.unpack(">dI", body[:12])
        out.append((at, cv2.imdecode(np.frombuffer(body[12:12 + size], np.uint8), cv2.IMREAD_COLOR)))
        body = body[12 + size:]
    return out


def index_of(client, name):
    return next(im["id"] for im in client.get("/session").json()["images"] if im["filename"] == name)


def test_frames_in_order_and_smaller(client):
    clip = index_of(client, "clip.mp4")
    got = frames(client.get(f"/media/play/{clip}?start=5&end=11").content)
    assert len(got) == 7
    assert [round(at * 30) for at, _ in got] == list(range(5, 12))
    for n, (_, frame) in enumerate(got, 5):
        assert frame.shape == (720, 1280, 3)
        one = cv2.imdecode(np.frombuffer(client.get(f"/media/frame/{clip}?frame={n}").content, np.uint8), cv2.IMREAD_COLOR)
        assert np.abs(cv2.resize(one, (1280, 720), interpolation=cv2.INTER_AREA).astype(int) - frame).mean() < 4, n


def test_stops_at_the_end_of_the_clip(client):
    clip = index_of(client, "clip.mp4")
    assert len(frames(client.get(f"/media/play/{clip}?start=15&end=99").content)) == 5
    assert len(frames(client.get(f"/media/play/{clip}").content)) == 20


def test_the_tests_leave_the_settings_alone(client, tmp_path):
    assert str(tmp_path / "set") in json.loads((tmp_path / "prefs.json").read_text(encoding="utf-8"))["last_input_dir"]


def test_a_picture_does_not_play(client):
    assert client.get(f"/media/play/{index_of(client, 'still.jpg')}").status_code == 404


class Engine:
    """The engine as the app runs it (a process of its own) with one set of a long and a short clip open."""

    def __init__(self, tmp_path):
        self.folder = tmp_path / "set"
        self.folder.mkdir()
        for name, count in (("long.mp4", 900), ("other.mp4", 20)):
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30", "-frames:v",
                            str(count), "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                            str(self.folder / name)], check=True)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        env = {**os.environ, "FPA_PREFS": str(tmp_path / "prefs.json"), "FPA_API_PORT": str(port),
               "FPA_MONTAGE_ROOT": "", "FPA_MONTAGE_INDEX": "", "INTEROP_DROPBOX": str(tmp_path / "none")}
        self.base = f"http://127.0.0.1:{port}"
        self.process = subprocess.Popen([sys.executable, "-m", "api.app"], env=env, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL)
        for _ in range(200):
            try:
                self.pid = json.loads(self.ask("/health"))["pid"]  # (on Windows the venv's python.exe starts another)
                break
            except OSError:
                time.sleep(0.1)
        self.ask("/session", {"input_folder": str(self.folder)})

    def ask(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        with urllib.request.urlopen(urllib.request.Request(self.base + path, data, {"Content-Type": "application/json"}),
                                    timeout=60) as reply:
            return reply.read()

    def play(self, name="long.mp4"):
        """Start playing, as a page does that has frames enough for now: ffmpeg waits with the clip open."""
        clip = next(im["id"] for im in json.loads(self.ask("/session"))["images"] if im["filename"] == name)
        page = urllib.request.urlopen(f"{self.base}/media/play/{clip}", timeout=60)
        page.read(100_000)
        return page

    def readers(self):
        if os.name == "nt":
            ask = f"@(Get-CimInstance Win32_Process -Filter \"ParentProcessId={self.pid} and Name='ffmpeg.exe'\").Count"
            return int(subprocess.run(["powershell", "-NoProfile", "-Command", ask], capture_output=True, text=True).stdout)
        return subprocess.run(["ps", "-axo", "ppid,comm"], capture_output=True, text=True).stdout.count(f"{self.pid} ffmpeg")

    def no_readers(self):
        end = time.time() + 5
        while (n := self.readers()) and time.time() < end:
            time.sleep(0.05)
        return n == 0


@pytest.fixture
def engine(tmp_path):
    e = Engine(tmp_path)
    yield e
    e.process.terminate()
    e.process.wait(10)


def test_pause_ends_ffmpeg(engine):
    for _ in range(3):
        page = engine.play()
        assert engine.readers() == 1
        page.close()
        assert engine.no_readers()


def test_a_clip_that_plays_can_be_discarded(engine):
    """Windows moves no file that is open: the clip was copied to discarded/ and stayed in the set as well."""
    page = engine.play()
    left = json.loads(engine.ask("/discard?index=0", {}))
    assert [im["filename"] for im in left["images"]] == ["other.mp4"]
    assert not (engine.folder / "long.mp4").exists()
    assert (engine.folder / "discarded" / "long.mp4").exists()
    assert engine.no_readers()
    page.close()


def test_a_clip_that_plays_and_one_of_its_name_set_aside_before_are_both_kept(engine):
    before = engine.folder / "discarded" / "long.mp4"
    before.parent.mkdir()
    shutil.copy(engine.folder / "other.mp4", before)
    first, second = before.read_bytes(), (engine.folder / "long.mp4").read_bytes()
    page = engine.play()
    engine.ask("/discard?index=0", {})
    assert sorted(p.read_bytes() for p in before.parent.glob("*.mp4")) == sorted([first, second])
    assert not (engine.folder / "long.mp4").exists() and engine.no_readers()
    page.close()


def test_a_set_whose_clip_plays_is_exported_in_place(engine):
    page = engine.play()
    done = engine.ask("/export", {"mode": "in_place"}).decode()
    assert "item_error" not in done and '"errors": []' in done, done[-600:]
    assert sorted(p.name for p in engine.folder.glob("*.mp4")) == ["0000_long.mp4", "0001_other.mp4"], done[-600:]
    page.close()
