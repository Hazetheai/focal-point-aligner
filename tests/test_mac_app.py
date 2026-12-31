"""The ready-made Mac app (scripts/pack_macos_portable.sh): it carries the engine, and nothing is written into it."""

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

ROOT = Path(__file__).resolve().parent.parent
PACK = (ROOT / "scripts" / "pack_macos_portable.sh").read_text(encoding="utf-8")


def _packed():
    return re.search(r"^for f in(.+?)^do$", PACK, re.M | re.S).group(1).replace("\\", " ").split()


def test_the_mac_app_holds_the_same_files_as_the_windows_folder():
    windows = (ROOT / "scripts" / "pack_windows_portable.ps1").read_text(encoding="utf-8")
    listed = re.findall(r'^  "([^"]+)"', re.search(r"\$PyFiles = @\((.+?)^\)", windows, re.M | re.S).group(1), re.M)
    assert sorted(_packed()) == sorted(listed)
    assert all((ROOT / name).is_file() for name in listed)


def test_the_shell_looks_where_the_pack_puts_things():
    shell = (ROOT / "src-tauri" / "src" / "lib.rs").read_text(encoding="utf-8")
    inside = re.search(r'INSIDE_MAC_APP: &str = "(.+)"', shell).group(1)
    assert f'IN="$APP/Contents/{inside}"' in PACK
    assert '"python/bin/python3"' in shell and 'PY="$IN/python/bin/python3"' in PACK
    from api.app import HEIC_SH
    assert f'"$IN/{HEIC_SH}"' in PACK


def _where(env):
    code = ("import json, sys, api.app as a, arrange_auto as b;"
            "print(json.dumps([str(a.PREFS_PATH), str(b.MODEL_CACHE), sys.path[-1]]))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, **env}, capture_output=True,
                         encoding="utf-8", check=True).stdout
    return json.loads(out)


def test_settings_and_models_go_to_the_data_folder(tmp_path):
    there = [str(tmp_path / n) for n in ("config.json", ".fpa_models", "packages")]
    assert _where({"FPA_DATA": str(tmp_path), "FPA_PREFS": ""}) == there
    assert _where({"FPA_DATA": str(tmp_path), "FPA_PREFS": str(tmp_path / "mine.json")})[0] == str(tmp_path / "mine.json")
    prefs, models, last = _where({"FPA_DATA": "", "FPA_PREFS": ""})     # Windows, and the app built from the repo: as before
    assert (prefs, models) == (str(ROOT / "config.json"), str(ROOT / ".fpa_models"))
    assert Path(last).name != "packages"


def test_check_setup_says_how_the_mac_app_gets_the_heic_reader(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as api_app

    app = tmp_path / "Focal Point Aligner.app"
    app.mkdir()
    (app / api_app.HEIC_SH).write_text("")
    monkeypatch.setattr(api_app, "ROOT", app)
    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")
    monkeypatch.setattr(api_app.phone_import, "heic_available", lambda: False)
    fix = {c["id"]: c for c in TestClient(api_app.app).get("/diagnostics").json()["checks"]}["heic"]["fix"]
    assert f"sh '{app / api_app.HEIC_SH}'" in fix


@pytest.mark.skipif(os.name == "nt", reason="the Mac app")
def test_the_engine_writes_nothing_beside_itself(tmp_path):
    """macOS calls an app damaged once a file in it changed, and one opened from Downloads lies on a read-only disk."""
    app, data = tmp_path / "The App.app" / "Contents" / "Resources" / "app", tmp_path / "data"
    app.mkdir(parents=True)
    data.mkdir()
    for name in _packed():
        shutil.copy(ROOT / name, app)
    shutil.copytree(ROOT / "api", app / "api", ignore=shutil.ignore_patterns("__pycache__"))
    before = sorted(app.rglob("*"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if k != "FPA_PREFS"}
    env.update(FPA_DATA=str(data), FPA_API_PORT=str(port), FPA_PARENT_PID=str(os.getpid()))
    folders = [app, *(p for p in before if p.is_dir())]
    for folder in folders:
        folder.chmod(0o555)
    engine = subprocess.Popen([sys.executable, "-E", "-s", "-B", "-u", "-m", "api.app"], cwd=app, env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def ask(path, body=None):
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", json.dumps(body).encode() if body else None,
                                         {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=30) as answer:
            return json.load(answer)

    try:
        for _ in range(300):
            try:
                health = ask("/health")
                break
            except OSError:
                assert engine.poll() is None
                time.sleep(0.1)
        assert Path(health["root"]) == app.resolve()
        work = tmp_path / "work"
        work.mkdir()
        ask("/workdir/open", {"path": str(work)})
        assert json.loads((data / "config.json").read_text(encoding="utf-8"))["workdir"] == str(work.resolve())
        assert sorted(app.rglob("*")) == before
    finally:
        engine.kill()
        engine.wait()
        for folder in folders:
            folder.chmod(0o755)
