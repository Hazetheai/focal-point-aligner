"""The desktop and phone pages in a real browser: what is saved after fast keys, leaving in the
middle of an edit, and failed requests. Runs on made-up media with its own server, preferences
and working directory. Skipped without node, web/node_modules or Chrome (CHROME=<path> to say which)."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "tests" / "pages"
VITE = ROOT / "web" / "node_modules" / "vite" / "bin" / "vite.js"
CHROMES = [
    os.environ.get("CHROME", ""),
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    *(shutil.which(n) or "" for n in ("google-chrome", "chromium", "chrome")),
]
CHROME = next((c for c in CHROMES if c and Path(c).exists()), None)

pytestmark = pytest.mark.skipif(
    not (shutil.which("node") and VITE.exists() and CHROME),
    reason="needs node, web/node_modules and Chrome")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(url: str, proc: subprocess.Popen, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        assert proc.poll() is None, f"{url}: the server stopped"
        try:
            urllib.request.urlopen(url, timeout=2).close()
            return
        except OSError:
            time.sleep(0.1)
    raise AssertionError(f"{url} did not answer")


def picture(path: Path, size, color):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, quality=85)


def clip(path: Path, frames=30, size=(320, 180)):
    if not shutil.which("ffmpeg"):
        return
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"testsrc=size={size[0]}x{size[1]}:rate=30", "-frames:v", str(frames),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)


def start(cmd, env, log):
    return subprocess.Popen(cmd, cwd=ROOT / "web" if "vite" in str(cmd[1]) else ROOT,
                            env={**os.environ, **env}, stdout=log, stderr=log)


def stop(*procs):
    for p in procs:
        p.terminate()
    for p in procs:
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()


@pytest.fixture(scope="module")
def web(tmp_path_factory):
    """The page on a free port, talking to an engine address given per test through the proxy."""
    api, port = free_port(), free_port()
    log = open(tmp_path_factory.mktemp("web") / "vite.log", "w")
    proc = start(["node", str(VITE), "--host", "127.0.0.1"], {"FPA_API_PORT": str(api), "FPA_WEB_PORT": str(port)}, log)
    try:
        wait_for(f"http://127.0.0.1:{port}/", proc)
        yield {"api": api, "url": f"http://127.0.0.1:{port}"}
    finally:
        stop(proc)
        log.close()


@pytest.fixture
def desktop(web, tmp_path):
    """A fresh engine on a fresh working directory with the sets one, two and film."""
    for name in ("one", "two"):
        for i, color in enumerate([(200, 60, 60), (60, 200, 60), (60, 60, 200), (200, 200, 60), (60, 200, 200)], 1):
            picture(tmp_path / "work" / name / f"{'a' if name == 'one' else 'b'}{i}.jpg", (600, 400), color)
    film = tmp_path / "work" / "film"
    film.mkdir()
    clip(film / "c1.mp4")
    clip(film / "c2.mp4")
    picture(film / "c3.jpg", (600, 400), (120, 120, 120))
    prefs = tmp_path / "prefs.json"
    prefs.write_text(json.dumps({"workdir": str(tmp_path / "work"), "recent_workdirs": [str(tmp_path / "work")],
                                 "target_width": 1280, "target_height": 720}), encoding="utf-8")
    env = {"FPA_PREFS": str(prefs), "FPA_API_PORT": str(web["api"]), "FPA_DOWNLOADS": str(tmp_path),
           "FPA_MONTAGE_ROOT": "", "FPA_MONTAGE_INDEX": "", "INTEROP_DROPBOX": str(tmp_path / "none")}
    with open(tmp_path / "api.log", "w") as log:
        proc = start([sys.executable, "-m", "api.app"], env, log)
        try:
            wait_for(f"http://127.0.0.1:{web['api']}/health", proc)
            yield {**web, "dir": tmp_path}
        finally:
            stop(proc)


def drive(script: str, scenario: str, *args, timeout=90):
    r = subprocess.run(["node", str(PAGES / script), scenario, *args], capture_output=True, encoding="utf-8",
                       timeout=timeout, env={**os.environ, "CHROME": CHROME})
    assert r.returncode == 0, r.stderr[-20000:] + r.stdout[-1000:]


def scenarios(script: str) -> list[str]:
    return re.findall(r"^  async (\w+)\(", (PAGES / script).read_text(encoding="utf-8"), re.M)


@pytest.mark.parametrize("scenario", scenarios("desktop.mjs"))
def test_desktop(desktop, scenario):
    drive("desktop.mjs", scenario, desktop["url"], f"http://127.0.0.1:{desktop['api']}")


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    out = tmp_path_factory.mktemp("media")
    for i, color in enumerate([(200, 60, 60), (60, 200, 60), (60, 60, 200), (200, 200, 60)], 1):
        picture(out / f"p{i}.jpg", (600, 400), color)
    clip(out / "c1.mp4")
    (out / "broken.jpg").write_bytes(b"not a picture")
    return out


@pytest.mark.parametrize("scenario", scenarios("phone.mjs"))
def test_phone(web, media, scenario):
    drive("phone.mjs", scenario, web["url"], str(media))


def test_phone_page_offline_after_half_an_update(tmp_path):
    """The service worker: a new version whose files did not all arrive must not replace the one that works."""
    site = tmp_path / "site"
    (site / "assets").mkdir(parents=True)
    shutil.copy(ROOT / "web" / "src" / "phone" / "static" / "sw.js", site)

    def version(name, script=True):
        (site / "index.html").write_text(f'<!doctype html><body><div id="root"><i></i></div><script src="./assets/{name}.js"></script>', encoding="utf-8")
        if script:
            (site / "assets" / f"{name}.js").write_text(
                f"document.body.dataset.version = '{name}'; navigator.serviceWorker.register('./sw.js')", encoding="utf-8")

    version("one")
    port = free_port()
    with open(tmp_path / "site.log", "w") as log:
        proc = start([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(site)], {}, log)
        try:
            wait_for(f"http://127.0.0.1:{port}/", proc)
            drive("offline.mjs", "half_update", f"http://127.0.0.1:{port}/", str(site), str(proc.pid))
        finally:
            stop(proc)
