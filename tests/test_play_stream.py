"""/media/play: a clip's frames in one go, the same ones as asked for one by one."""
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
def client(tmp_path):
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


def test_a_picture_does_not_play(client):
    assert client.get(f"/media/play/{index_of(client, 'still.jpg')}").status_code == 404


@pytest.mark.skipif(os.name == "nt", reason="counts processes with ps")
def test_pause_ends_ffmpeg(tmp_path):
    folder = tmp_path / "set"
    folder.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30", "-frames:v", "900",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(folder / "long.mp4")], check=True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "FPA_PREFS": str(tmp_path / "prefs.json"), "FPA_API_PORT": str(port),
           "FPA_MONTAGE_ROOT": "", "FPA_MONTAGE_INDEX": "", "INTEROP_DROPBOX": str(tmp_path / "none")}
    engine = subprocess.Popen([sys.executable, "-m", "api.app"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def readers():
        return subprocess.run(["ps", "-axo", "ppid,comm"], capture_output=True, text=True).stdout.count(f"{engine.pid} ffmpeg")

    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(200):
            try:
                urllib.request.urlopen(f"{base}/health", timeout=2).close()
                break
            except OSError:
                time.sleep(0.1)
        body = b'{"input_folder": "%s"}' % str(folder).encode()
        urllib.request.urlopen(urllib.request.Request(f"{base}/session", body, {"Content-Type": "application/json"})).close()
        for _ in range(3):
            page = urllib.request.urlopen(f"{base}/media/play/0")
            page.read(100_000)
            assert readers() == 1
            page.close()
            end = time.time() + 5
            while readers() and time.time() < end:
                time.sleep(0.05)
            assert readers() == 0
    finally:
        engine.terminate()
        engine.wait(10)
