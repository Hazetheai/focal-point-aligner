"""HTTP contract tests for the FastAPI session layer."""

import json
import os
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from api.app import app
import api.app as api_app


def _imgs(tmp_path, n=3):
    d = tmp_path / "in"
    d.mkdir()
    for i in range(n):
        img = np.zeros((240, 320, 3), dtype=np.uint8)
        img[:] = (i * 20, 40, 80)
        cv2.imwrite(str(d / f"im{i:02d}.jpg"), img)
    return d


@pytest.fixture
def client(tmp_path, monkeypatch):
    api_app._session = None
    api_app._batch = None
    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "config.json")
    return TestClient(app)


def test_session_roundtrip(client, tmp_path):
    src = _imgs(tmp_path)
    r = client.post("/session", json={
        "input_folder": str(src),
        "output_folder": str(tmp_path / "out"),
        "target_width": 320,
        "target_height": 180,
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["total"] == 3
    assert data["images"][0]["width"] == 320

    r = client.post("/focal", json={"x": 10, "y": 20, "index": 0})
    assert r.status_code == 200
    assert r.json()["images"][0]["focal"] == [10.0, 20.0]

    r = client.post("/confirm")
    assert r.status_code == 200
    assert r.json()["current_idx"] == 1
    assert list((tmp_path / "out").glob("*.jpg")) == []

    r = client.post("/order", json={"order": [2, 0, 1]})
    assert r.status_code == 200
    names = [im["filename"] for im in r.json()["images"]]
    assert names == ["im02.jpg", "im00.jpg", "im01.jpg"]

    r = client.get("/crop/0")
    assert r.status_code == 200
    assert {"x", "y", "w", "h"} <= r.json().keys()

    r = client.get("/media/original/0")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/")

    r = client.get("/media/thumb/0")
    assert r.status_code == 200

    r = client.post("/navigate", json={"direction": -1, "wrap": False})
    assert r.status_code == 200

    r = client.post("/navigate", json={"index": 2})
    assert r.status_code == 200
    r = client.post("/navigate", json={"direction": 1, "wrap": False})
    assert r.status_code == 200
    assert r.json()["current_idx"] == 2


def test_folder_dialog_returns_directory(client, tmp_path, monkeypatch):
    folder = tmp_path / "picked"
    folder.mkdir()
    monkeypatch.setattr(api_app, "pick_folder_dialog", lambda title="Select folder": str(folder))
    r = client.post("/dialog/folder", json={"title": "Select input folder"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["cancelled"] is False
    assert body["path"] == str(folder.resolve())


def test_folder_dialog_cancel(client, monkeypatch):
    monkeypatch.setattr(api_app, "pick_folder_dialog", lambda title="Select folder": None)
    r = client.post("/dialog/folder", json={})
    assert r.status_code == 200
    assert r.json()["cancelled"] is True
    assert r.json()["path"] is None


def test_set_focal_auto_center_flag(client, tmp_path):
    src = _imgs(tmp_path)
    client.post("/session", json={
        "input_folder": str(src),
        "output_folder": str(tmp_path / "out"),
        "target_width": 320,
        "target_height": 180,
    })
    r = client.post("/focal", json={"x": 160, "y": 120, "index": 0, "auto_center": True})
    assert r.status_code == 200
    im = r.json()["images"][0]
    assert im["auto_center"] is True
    assert im["focal_at_center"] is True
    assert im["width"] == 320
    assert im["megapixels"] > 0


def test_preview_without_focal_does_not_set_focal(client, tmp_path):
    src = _imgs(tmp_path)
    client.post("/session", json={
        "input_folder": str(src),
        "output_folder": str(tmp_path / "out"),
        "target_width": 320,
        "target_height": 180,
    })
    assert client.get("/session").json()["images"][0]["focal"] is None
    r = client.get("/media/preview/0")
    assert r.status_code == 200
    snap = client.get("/session").json()["images"][0]
    assert snap["focal"] is None
    assert snap["completed"] is False
    assert snap["auto_center"] is False


def test_set_focal_with_crop_scale(client, tmp_path):
    src = _imgs(tmp_path)
    client.post("/session", json={
        "input_folder": str(src),
        "output_folder": str(tmp_path / "out"),
        "target_width": 160,
        "target_height": 90,
    })
    # Centered focal so zoom-out can grow while staying locked on the point.
    r = client.post("/focal", json={"x": 160, "y": 120, "index": 0, "crop_scale": 1.5})
    assert r.status_code == 200
    im = r.json()["images"][0]
    assert im["focal"] == [160.0, 120.0]
    assert abs(im["crop_scale"] - 1.5) < 1e-6
    crop = client.get("/crop/0").json()
    assert abs(crop["crop_scale"] - 1.5) < 1e-6
    assert crop["w"] > 160 or crop["h"] > 90
    assert abs((crop["x"] + crop["w"] / 2) - 160) < 2
    assert abs((crop["y"] + crop["h"] / 2) - 120) < 2


def test_set_focal_with_flips(client, tmp_path):
    src = _imgs(tmp_path)
    client.post("/session", json={
        "input_folder": str(src),
        "output_folder": str(tmp_path / "out"),
        "target_width": 160,
        "target_height": 90,
    })
    r = client.post("/focal", json={
        "x": 100, "y": 80, "index": 0, "crop_scale": 1.0,
        "flip_h": True, "flip_v": False,
    })
    assert r.status_code == 200
    im = r.json()["images"][0]
    assert im["flip_h"] is True
    assert im["flip_v"] is False
    data = json.loads((src / "focal_points.json").read_text())
    assert data["im00.jpg"]["flip_h"] is True
    assert data["im00.jpg"]["flip_v"] is False


def test_crop_scale_is_per_image(client, tmp_path):
    src = _imgs(tmp_path, 2)
    client.post("/session", json={
        "input_folder": str(src),
        "output_folder": str(tmp_path / "out"),
        "target_width": 160,
        "target_height": 90,
    })
    client.post("/focal", json={"x": 80, "y": 60, "index": 0, "crop_scale": 2.0})
    client.post("/focal", json={"x": 40, "y": 30, "index": 1, "crop_scale": 0.75})
    snap = client.get("/session").json()["images"]
    assert abs(snap[0]["crop_scale"] - 2.0) < 1e-6
    assert abs(snap[1]["crop_scale"] - 0.75) < 1e-6
    # New / unset images stay at default scale until altered.
    client.delete("/focal", params={"index": 1})
    snap = client.get("/session").json()["images"]
    assert abs(snap[0]["crop_scale"] - 2.0) < 1e-6
    assert abs(snap[1]["crop_scale"] - 1.0) < 1e-6


def test_export_writes_numbered_jpegs(client, tmp_path):
    src = _imgs(tmp_path, 2)
    client.post("/session", json={
        "input_folder": str(src),
        "output_folder": str(tmp_path / "out"),
        "target_width": 160,
        "target_height": 90,
    })
    client.post("/focal", json={"x": 40, "y": 30, "index": 0})
    client.post("/focal", json={"x": 80, "y": 40, "index": 1})
    dest = tmp_path / "export"
    r = client.post("/export", json={"output_folder": str(dest), "orientation": "landscape", "cleanup": False})
    assert r.status_code == 200
    body = r.text
    assert "complete" in body
    assert (dest / "0000.jpg").exists()
    assert (dest / "0001.jpg").exists()


def test_focal_points_json_lives_in_input(client, tmp_path):
    src = _imgs(tmp_path, 2)
    out = tmp_path / "out"
    client.post("/session", json={
        "input_folder": str(src),
        "output_folder": str(out),
        "target_width": 160,
        "target_height": 90,
    })
    client.post("/focal", json={"x": 10, "y": 10, "index": 0})
    assert (src / "focal_points.json").exists()
    assert not (out / "focal_points.json").exists()


def test_export_cleanup_keeps_input_json(client, tmp_path):
    src = _imgs(tmp_path, 1)
    out = tmp_path / "out"
    client.post("/session", json={
        "input_folder": str(src),
        "output_folder": str(out),
        "target_width": 160,
        "target_height": 90,
    })
    client.post("/focal", json={"x": 20, "y": 20, "index": 0})
    assert (src / "focal_points.json").exists()
    dest = tmp_path / "export"
    r = client.post("/export", json={"output_folder": str(dest), "orientation": "landscape", "cleanup": True})
    assert r.status_code == 200
    assert "complete" in r.text
    assert (src / "focal_points.json").exists()


def test_duplicate_inserts_after_current(client, tmp_path):
    src = _imgs(tmp_path, 2)
    client.post("/session", json={
        "input_folder": str(src),
        "output_folder": str(tmp_path / "out"),
        "target_width": 160,
        "target_height": 90,
    })
    client.post("/focal", json={"x": 55, "y": 44, "auto_center": False, "crop_scale": 1.5, "index": 0})
    before = client.get("/session").json()
    assert before["total"] == 2
    assert before["current_idx"] == 0
    name0 = before["images"][0]["filename"]
    r = client.post("/duplicate")
    assert r.status_code == 200
    data = r.json()
    assert data["total"] == 3
    assert data["current_idx"] == 1
    assert data["images"][0]["filename"] == name0
    dup = data["images"][1]
    assert "__dup" in dup["filename"]
    assert (src / dup["filename"]).exists()
    assert abs(dup["crop_scale"] - 1.5) < 1e-6
    assert dup["focal"][0] == 55
    assert dup["focal"][1] == 44
    assert data["images"][2]["filename"] == before["images"][1]["filename"]
    assert (src / "focal_points.json").exists()


def test_diagnostics_reports_checks(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as api_app

    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")
    data = TestClient(api_app.app).get("/diagnostics").json()
    ids = {c["id"] for c in data["checks"]}
    assert {"engine", "cv2", "numpy", "PIL", "ffmpeg", "workdir"} <= ids
    assert data["status"] in {"ok", "warn", "error"}
    assert all(c["status"] in {"ok", "warn", "error"} for c in data["checks"])
    assert "Focal Point Aligner" in data["report"]


def test_health_identifies_the_engine(monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as api_app

    monkeypatch.delenv("FPA_PARENT_PID", raising=False)
    data = TestClient(api_app.app).get("/health").json()
    assert data["ok"] is True
    assert data["pid"] == os.getpid()
    assert Path(data["root"]) == Path(__file__).resolve().parent.parent
    assert data["version"]
    assert data["parent"] is None
    monkeypatch.setenv("FPA_PARENT_PID", "4711")   # the desktop app's page works with the engine of its own app only
    assert TestClient(api_app.app).get("/health").json()["parent"] == 4711


def test_engine_exits_when_its_parent_ends(tmp_path):
    """FPA_PARENT_PID: a leftover engine must not keep running after the app is gone."""
    import sys
    import time

    root = Path(__file__).resolve().parent.parent
    pid_file = tmp_path / "child.pid"
    child_code = (
        "import os, sys, time; sys.path.insert(0, %r);"
        "import api.app as a; a.PARENT_POLL_S = 0.1;"
        "assert a.exit_with_parent();"
        "open(%r, 'w').write(str(os.getpid())); time.sleep(30)"
    ) % (str(root), str(pid_file))
    # The middle process starts the engine-like child with its own pid, then ends.
    middle_code = (
        "import os, subprocess, sys, time;"
        "env = dict(os.environ, FPA_PARENT_PID=str(os.getpid()));"
        "subprocess.Popen([sys.executable, '-c', %r], env=env);"
        "deadline = time.time() + 20\n"
        "while not os.path.exists(%r) and time.time() < deadline: time.sleep(0.05)"
    ) % (child_code, str(pid_file))
    subprocess.run([sys.executable, "-c", middle_code], check=True, timeout=30)
    child = int(pid_file.read_text())

    def alive(pid):
        if os.name == "nt":
            # os.kill(pid, 0) is not a probe on Windows (signal 0 is CTRL_C_EVENT): ask the process.
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                return False
            code = ctypes.c_ulong()
            try:
                return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
            finally:
                kernel32.CloseHandle(handle)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True

    deadline = time.time() + 10
    while alive(child) and time.time() < deadline:
        time.sleep(0.1)
    if alive(child):
        os.kill(child, 9)
    assert not alive(child)


def test_a_web_page_from_elsewhere_cannot_use_the_engine(client, tmp_path):
    """Any site open in a browser can send requests to 127.0.0.1: it could read the pictures' paths and
    start an export that moves originals to the Trash."""
    folder = _imgs(tmp_path)
    assert client.post("/session", json={"input_folder": str(folder)}).status_code == 200
    foreign = [{"origin": "https://evil.example"}, {"origin": "null"}, {"origin": "http://localhost.evil.example"},
               {"host": "evil.example:8765"}]
    for headers in foreign:
        assert client.get("/session", headers=headers).status_code == 403, headers
        r = client.post("/export", content=json.dumps({"mode": "in_place"}), headers=headers)
        assert r.status_code == 403, headers
    preflight = client.options("/export", headers={"origin": "https://evil.example",
                                                   "access-control-request-method": "POST"})
    assert "access-control-allow-origin" not in preflight.headers
    for origin in ("http://localhost:5173", "http://127.0.0.1:5183", "tauri://localhost", "http://tauri.localhost",
                   "https://tauri.localhost"):
        r = client.get("/session", headers={"origin": origin, "host": "127.0.0.1:8765"})
        assert r.status_code == 200 and r.headers["access-control-allow-origin"] == origin
        assert client.options("/export", headers={"origin": origin, "access-control-request-method": "POST",
                                                  "access-control-request-headers": "content-type"}).status_code == 200
    assert client.get("/health", headers={"host": "localhost:5173"}).status_code == 200


def test_a_web_page_from_elsewhere_cannot_show_the_pictures(client, tmp_path):
    """<img src="http://127.0.0.1:8765/media/original/0"> on any site showed the open picture and told its size: a
    browser sends no Origin with it, only where it comes from (Sec-Fetch-Site)."""
    folder = _imgs(tmp_path)
    assert client.post("/session", json={"input_folder": str(folder)}).status_code == 200
    host = {"host": "127.0.0.1:8765"}
    addresses = [r.path.replace("{idx}", "0") for r in app.routes if "GET" in getattr(r, "methods", ())]
    assert {"/media/original/0", "/media/preview/0", "/session", "/workdir/phone", "/openapi.json"} <= set(addresses)
    for address in addresses:   # as a picture, a script, a frame, a download link
        for dest, mode in (("image", "no-cors"), ("script", "no-cors"), ("iframe", "navigate"), ("document", "navigate")):
            r = client.get(address, headers={**host, "sec-fetch-site": "cross-site", "sec-fetch-dest": dest, "sec-fetch-mode": mode})
            assert r.status_code == 403, (address, dest)
            assert r.headers["cross-origin-resource-policy"] == "same-origin"

    def picture(**headers):
        r = client.get("/media/original/0", headers={**host, **headers})
        assert r.status_code in (200, 206), headers
        assert r.headers["cross-origin-resource-policy"] == "same-origin", "for browsers without Sec-Fetch-Site"
        return r

    for origin in ("tauri://localhost", "http://tauri.localhost"):   # the desktop window: another site, with its Origin
        r = picture(**{"origin": origin, "sec-fetch-site": "cross-site", "sec-fetch-dest": "image", "sec-fetch-mode": "cors"})
        assert r.headers["access-control-allow-origin"] == origin
    picture(**{"sec-fetch-site": "same-origin", "sec-fetch-dest": "image"})   # the development page
    picture(**{"sec-fetch-site": "none", "sec-fetch-dest": "document"})       # typed into the address bar
    whole = picture()                                                         # a program that is no browser
    part = picture(range="bytes=2-9")
    assert part.status_code == 206 and part.content == whole.content[2:10]


def test_dialog_text_stays_text(client, monkeypatch):
    """The title and file types went into an AppleScript as they came."""
    scripts = []

    def run(cmd, **kwargs):
        scripts.append(cmd[-1])
        return subprocess.CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(api_app.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(api_app.subprocess, "run", run)
    client.post("/dialog/file", json={"title": 'Pick\\" & (do shell script "x")', "label": "",
                                      "types": ['txt"}) & (do shell script "x', "zip"]})
    client.post("/dialog/folder", json={"title": "Pick\\", "multiple": True})
    assert scripts[0] == ('POSIX path of (choose file with prompt "Pick & (do shell script x)"'
                          ' of type {"txt}) & (do shell script x", "zip"})')
    assert scripts[1].splitlines()[0] == \
        'set fs to (choose folder with prompt "Pick" with multiple selections allowed)'


def test_prefs_survive_requests_side_by_side(client, tmp_path):
    """A request that read the file while another wrote it saw no preferences and saved that: working
    directory and recent folders were gone."""
    from concurrent.futures import ThreadPoolExecutor

    api_app.save_prefs({"workdir": "/somewhere", "recent_workdirs": [f"/folder/{i}" * 40 for i in range(200)]})
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: api_app.save_prefs({f"key{i % 40}": i}), range(400)))
    prefs = api_app.load_prefs()
    assert prefs["workdir"] == "/somewhere" and {f"key{i}" for i in range(40)} <= set(prefs)
    assert [p.name for p in tmp_path.iterdir()] == ["config.json"]


def test_missing_ffmpeg_is_said_with_where_to_get_it(monkeypatch):
    from fastapi.testclient import TestClient
    import aligner_core
    import api.app as api_app

    client = TestClient(api_app.app)
    monkeypatch.setenv("PATH", "")
    assert client.get("/health").json()["missing_video_tools"] == ["ffmpeg", "ffprobe"]
    checks = {c["id"]: c for c in client.get("/diagnostics").json()["checks"]}
    assert checks["ffmpeg"]["status"] == "error" and checks["ffmpeg"]["fix"] == aligner_core.ffmpeg_help()
    for system, where in (("win32", "winget install Gyan.FFmpeg"), ("darwin", "brew install ffmpeg"), ("linux", "ffmpeg.org")):
        monkeypatch.setattr(aligner_core.sys, "platform", system)
        assert where in aligner_core.ffmpeg_help()
