"""The desktop and phone pages in a real browser: what is saved after fast keys, leaving in the
middle of an edit, and failed requests. Runs on made-up media with its own engines, preferences
and working directories; ``tests/pages/run.mjs`` runs the scenarios side by side in one browser,
once for all tests here. Skipped without node, web/node_modules or Chrome / Edge
(CHROME=<path> to say which; SHOTS=<folder> keeps a picture of every scenario that fails; SLOW=6 runs
the pages as on a computer six times slower)."""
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
WEB = ROOT / "web"
NODE = shutil.which("node")
LIMIT = 420  # seconds for all scenarios together, on a slow computer


def find_browser():
    places = [os.environ.get("CHROME", "")]
    for app, exe in (("Google Chrome", "Google Chrome"), ("Microsoft Edge", "Microsoft Edge"), ("Chromium", "Chromium")):
        places += [f"{home}/Applications/{app}.app/Contents/MacOS/{exe}" for home in ("", str(Path.home()))]
    for base in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        if os.environ.get(base):
            places += [os.path.join(os.environ[base], *parts) for parts in
                       (("Google", "Chrome", "Application", "chrome.exe"), ("Microsoft", "Edge", "Application", "msedge.exe"))]
    places += [shutil.which(n) or "" for n in ("google-chrome", "chromium", "chromium-browser", "chrome", "microsoft-edge")]
    return next((p for p in places if p and Path(p).is_file()), None)


BROWSER = find_browser()

pytestmark = pytest.mark.skipif(
    not (NODE and (WEB / "node_modules" / "vite").exists() and BROWSER),
    reason="needs node, web/node_modules and Chrome or Edge")


def scenarios(kind: str) -> list[str]:
    return re.findall(r"^  async (\w+)\(", (PAGES / f"{kind}.mjs").read_text(encoding="utf-8"), re.M)


def needs_clip(kind: str, name: str) -> bool:
    text = (PAGES / f"{kind}.mjs").read_text(encoding="utf-8")
    body = re.search(rf"^  async {name}\(.*?^  }},", text, re.M | re.S).group(0)
    return "'film'" in body or "c1.mp4" in body or "long.mp4" in body


ALL = [(kind, name) for kind in ("desktop", "phone", "offline") for name in scenarios(kind)]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def picture(path: Path, size, color):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, quality=85)


def make_media(out: Path):
    """The phone's files in ``out``, the desktop's sets in ``out/sets``."""
    colors = [(200, 60, 60), (60, 200, 60), (60, 60, 200), (200, 200, 60), (60, 200, 200)]
    for i, color in enumerate(colors, 1):
        picture(out / f"p{i}.jpg", (600, 400), color)
        picture(out / "sets" / "one" / f"a{i}.jpg", (600, 400), color)
        picture(out / "sets" / "two" / f"b{i}.jpg", (600, 400), color)
    picture(out / "sets" / "film" / "c3.jpg", (600, 400), (120, 120, 120))
    picture(out / "sets" / "zed" / "b1.jpg", (600, 400), (90, 90, 90))  # a name that "two" has as well
    (out / "broken.jpg").write_bytes(b"not a picture")
    if shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30",
                        "-frames:v", "30", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out / "c1.mp4")], check=True)
        # Ten minutes, 18000 frames, small and quick to make.
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=30",
                        "-frames:v", "18000", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "40",
                        "-pix_fmt", "yuv420p", str(out / "long.mp4")], check=True)
        for name in ("c1.mp4", "c2.mp4"):
            shutil.copy(out / "c1.mp4", out / "sets" / "film" / name)


def start_engine(folder: Path) -> dict:
    """An engine with preferences of its own; it also ends when this process does (FPA_PARENT_PID)."""
    folder.mkdir()
    (folder / "prefs.json").write_text(json.dumps({"target_width": 1280, "target_height": 720}), encoding="utf-8")
    port = free_port()
    env = {**os.environ, "FPA_PREFS": str(folder / "prefs.json"), "FPA_API_PORT": str(port), "FPA_DOWNLOADS": str(folder),
           "FPA_MONTAGE_ROOT": "", "FPA_MONTAGE_INDEX": "", "INTEROP_DROPBOX": str(folder / "none"),
           "FPA_PARENT_PID": str(os.getpid())}
    with open(folder / "engine.log", "w", encoding="utf-8") as log:
        proc = subprocess.Popen([sys.executable, "-m", "api.app"], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=log)
    return {"proc": proc, "port": port, "log": folder / "engine.log"}


def wait_for_engine(engine: dict, seconds=90):
    end = time.time() + seconds
    while time.time() < end:
        assert engine["proc"].poll() is None, engine["log"].read_text(encoding="utf-8", errors="replace")[-3000:]
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{engine['port']}/health", timeout=2).close()
            return
        except OSError:
            time.sleep(0.1)
    raise AssertionError("the engine did not answer")


def stop(proc: subprocess.Popen):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(10)


@pytest.fixture(scope="module")
def results(request, tmp_path_factory):
    """Every scenario asked for in this run: {(kind, name): {error, seconds}}."""
    wanted = {"desktop": [], "phone": [], "offline": []}
    for item in request.session.items:
        if getattr(item, "function", None) is test_page:
            kind, name = item.callspec.params["kind"], item.callspec.params["name"]
            if shutil.which("ffmpeg") or not needs_clip(kind, name):
                wanted[kind].append(name)
    tmp = tmp_path_factory.mktemp("pages")
    media = tmp / "media"
    make_media(media)
    lanes = max(1, min(4, (os.cpu_count() or 2) // 2))
    engines = [start_engine(tmp / f"engine-{i}") for i in range(min(lanes, len(wanted["desktop"])))]
    try:
        for engine in engines:
            wait_for_engine(engine)
        config = tmp / "config.json"
        config.write_text(json.dumps({
            "web": str(WEB), "dist": str(tmp / "dist"), "chrome": BROWSER, "media": str(media), "work": str(tmp),
            "engines": [e["port"] for e in engines], "phones": lanes, "scenarios": wanted, "limit": LIMIT,
            "shots": os.environ.get("SHOTS", ""),
        }), encoding="utf-8")
        # Its open input tells the runner that this process is still there.
        with open(tmp / "runner.log", "w", encoding="utf-8") as log:
            runner = subprocess.Popen([NODE, "--experimental-websocket", str(PAGES / "run.mjs"), str(config)], cwd=ROOT,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, encoding="utf-8")
        try:
            out = runner.stdout.read()  # ends when the runner does: it stops itself after LIMIT seconds
            runner.wait(30)
        finally:
            runner.stdin.close()
            stop(runner)
        found = {}
        for line in out.splitlines():
            if line.startswith("{"):
                r = json.loads(line)
                found[(r["kind"], r["name"])] = r
        found["log"] = (tmp / "runner.log").read_text(encoding="utf-8", errors="replace")[-3000:]
        yield found
    finally:
        for engine in engines:
            stop(engine["proc"])


@pytest.mark.parametrize("kind,name", ALL, ids=[f"{k}-{n}" for k, n in ALL])
def test_page(results, kind, name):
    if needs_clip(kind, name) and not shutil.which("ffmpeg"):
        pytest.skip("needs ffmpeg to make a clip")
    result = results.get((kind, name))
    assert result, f"not run: {results['log']}"
    assert not result["error"], result["error"]


def test_the_desktop_app_calls_the_page_by_its_name():
    """The app's window (src-tauri/src/lib.rs) asks the page to save before it closes; a name that does not match would only lose the save."""
    asked = re.search(r"window\.(\w+)\?\.\(\)", (ROOT / "src-tauri/src/lib.rs").read_text(encoding="utf-8")).group(1)
    assert f"window.{asked} = " in (WEB / "src/api.js").read_text(encoding="utf-8")


def test_the_page_reads_the_engine_the_app_names():
    """The app tells its page the port and owner of its engine; without it the page would take whatever is on 8765."""
    told = re.search(r'"window\.(\w+) = \{engine\};"', (ROOT / "src-tauri/src/lib.rs").read_text(encoding="utf-8")).group(1)
    page = (WEB / "src/api.js").read_text(encoding="utf-8")
    assert f"window.{told})" in page and "ENGINE?.port" in page and "ENGINE.parent" in page
