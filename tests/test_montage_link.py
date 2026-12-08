"""Montage interop: tags in the media folder, the export record, Open in Montage."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image

import montage_link
import tags as montage_tags
from aligner_core import EXPORT_RECORD, FocalPointAlignerCore
from project import Project


def _img(path: Path, color=(200, 40, 40), size=(80, 60)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="JPEG")


@pytest.fixture
def workset(tmp_path):
    folder = tmp_path / "elsewhere" / "shoot"
    for i in range(3):
        _img(folder / f"img{i}.jpg", color=(60 * i, 80, 120))
    proj = Project(tmp_path / "work")
    proj.add_sources([folder])
    return proj, folder


def _core(proj):
    return FocalPointAlignerCore(proj.core_config("shoot", 40, 30))


def _focal_all(core):
    for i in range(core.total_images):
        core.navigate_to(i)
        core.set_focal_point(40, 30)
        core.confirm_and_save()


# ---------------------------------------------------------------- tags in the media folder

def test_tags_are_written_beside_the_media(workset):
    proj, folder = workset
    core = _core(proj)
    assert core.sidecar_folder == core.input_folder == folder
    montage_tags.edit_tags(core.sidecar_folder, ["img1.jpg"], add=["beach"])
    data = json.loads((folder / "montage.json").read_text())
    assert data["assets"]["img1.jpg"]["tags"] == ["beach"]
    assert not (proj.state_dir("shoot") / "montage.json").exists()


def test_state_folder_tags_move_to_the_media_folder_once(workset):
    proj, folder = workset
    state = proj.state_dir("shoot")
    state.mkdir(parents=True, exist_ok=True)
    # v0.5-v0.6 wrote here; Montage already had its own sidecar beside the media.
    (state / "montage.json").write_text(json.dumps({
        "_meta": {"format": "montage.sidecar", "version": 0},
        "tags": ["trip"],
        "assets": {"img0.jpg": {"tags": ["sunset"]}, "img2.jpg": {"tags": ["dog"], "note": "old"}},
    }))
    (folder / "montage.json").write_text(json.dumps({
        "_meta": {"format": "montage.sidecar", "version": 0},
        "assets": {"img2.jpg": {"tags": ["cat"], "note": "keep", "sound": "a.wav"}},
    }))
    core = _core(proj)
    data = json.loads((folder / "montage.json").read_text())
    assert data["tags"] == ["trip"]
    assert data["assets"]["img0.jpg"]["tags"] == ["sunset"]
    assert data["assets"]["img2.jpg"] == {"tags": ["cat", "dog"], "note": "keep", "sound": "a.wav"}
    assert not (state / "montage.json").exists()
    assert (state / "montage.json.merged").exists()
    info = montage_tags.folder_tags(core.sidecar_folder, [p.name for p in core.image_files])
    assert info["files"]["img2.jpg"] == ["cat", "dog"]
    # Second open: nothing left to move.
    assert montage_tags.move_sidecar(state, folder) == "none"


def test_empty_state_sidecar_is_just_removed(workset):
    proj, folder = workset
    state = proj.state_dir("shoot")
    state.mkdir(parents=True, exist_ok=True)
    (state / "montage.json").write_text(json.dumps({"_meta": {}, "assets": {}}))
    assert montage_tags.move_sidecar(state, folder) == "removed"
    assert not (state / "montage.json").exists()
    assert not (folder / "montage.json").exists()


def test_unreadable_media_sidecar_blocks_the_move(workset):
    proj, folder = workset
    state = proj.state_dir("shoot")
    state.mkdir(parents=True, exist_ok=True)
    (state / "montage.json").write_text(json.dumps({"assets": {"img0.jpg": {"tags": ["a"]}}}))
    (folder / "montage.json").write_text("{ broken")
    with pytest.raises(montage_tags.SidecarError):
        montage_tags.move_sidecar(state, folder)
    assert (state / "montage.json").exists(), "nothing changes when a file cannot be read"
    assert (folder / "montage.json").read_text() == "{ broken"
    _core(proj)  # opening the set still works (it only logs)


# ---------------------------------------------------------------- export record

def test_export_writes_a_record_and_removes_stale_numbers(workset):
    proj, folder = workset
    core = _core(proj)
    out = proj.output_dir("shoot")
    out.mkdir(parents=True, exist_ok=True)
    (out / "0007.jpg").write_bytes(b"stale")       # from an earlier, longer export
    (out / "0001.png").write_bytes(b"stale")       # same index, other format
    (out / "notes.txt").write_text("mine")         # not ours: kept
    _focal_all(core)
    assert core.apply_arrange_order([2, 0, 1])
    core.export_aligned(out, "landscape")

    names = sorted(p.name for p in out.iterdir())
    assert names == ["0000.jpg", "0001.jpg", "0002.jpg", EXPORT_RECORD, "notes.txt"]
    rec = json.loads((out / EXPORT_RECORD).read_text())
    assert rec["_meta"]["format"] == "fpa.export"
    assert rec["order"] == ["img2.jpg", "img0.jpg", "img1.jpg"]
    assert [f["file"] for f in rec["files"]] == ["0000.jpg", "0001.jpg", "0002.jpg"]
    assert [f["source"] for f in rec["files"]] == rec["order"]
    assert rec["files"][0]["source_path"] == str((folder / "img2.jpg").resolve())
    assert rec["files"][0]["kind"] == "image" and rec["files"][0]["framing"] == "fill"
    assert (rec["target_width"], rec["target_height"]) == (40, 30)
    assert rec["source_folder"] == str(folder.resolve())
    assert Path(rec["focal_points"]).name == "focal_points.json"

    assert core.export_matches_order()
    assert core.apply_arrange_order([1, 0, 2])
    assert not core.export_matches_order(), "reordered after export: the export is stale"


def test_portrait_record_swaps_the_size(workset):
    proj, _ = workset
    core = _core(proj)
    _focal_all(core)
    out = proj.output_dir("shoot")
    core.export_aligned(out, "portrait")
    rec = json.loads((out / EXPORT_RECORD).read_text())
    assert (rec["target_width"], rec["target_height"], rec["orientation"]) == (30, 40, "portrait")


# ---------------------------------------------------------------- montage_link

def test_make_url_prefills_the_cut_form():
    url = montage_link.make_url(9891, "/x/my shoot", arrangement="2", use="aligned", name="my shoot!")
    parts = urlsplit(url)
    assert parts.netloc == "127.0.0.1:9891"
    route, _, query = parts.fragment.partition("?")
    assert route == "/make/cut"
    q = {k: v[0] for k, v in parse_qs(query).items()}
    assert q == {"folder": "/x/my shoot", "use": "aligned", "name": "my_shoot", "arrangement": "2"}
    assert "arrangement" not in montage_link.make_url(9890, "/x/a", arrangement="original")


def test_sequence_name_is_montage_safe():
    import re
    ok = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")
    for raw in ["Trip 2024", "._weird//name", "ü", "", "a" * 200]:
        assert ok.match(montage_link.sequence_name(raw)), raw


def test_montage_root_lookup(tmp_path, monkeypatch):
    root = tmp_path / "montage"
    (root / "bridge").mkdir(parents=True)
    (root / "bridge" / "webui.py").write_text("")
    (root / "library").mkdir()
    monkeypatch.delenv("FPA_MONTAGE_ROOT", raising=False)
    monkeypatch.delenv("FPA_MONTAGE_INDEX", raising=False)
    # From the library index pref (two folders up).
    assert montage_link.montage_root({"montage_index": str(root / "library" / "index.json")}) == root
    # Explicit pref wins; a folder without bridge/webui.py is not Montage.
    assert montage_link.montage_root({"montage_root": str(tmp_path)}) is None
    monkeypatch.setenv("FPA_MONTAGE_ROOT", str(root))
    assert montage_link.montage_root({"montage_root": str(tmp_path)}) == root
    monkeypatch.setenv("FPA_MONTAGE_ROOT", "")
    assert montage_link.montage_root({}) is None


def test_folder_for_picks_what_montage_can_link(tmp_path):
    work = tmp_path / "work"
    (work / ".fpa" / "sets").mkdir(parents=True)
    inside, outside, out = work / "trip", tmp_path / "elsewhere" / "trip", work / "trip_aligned"
    # Plain folder: focal_points.json is beside the media.
    assert montage_link.folder_for(outside, out, False, False) == (outside, None)
    # Inside the working directory: Montage finds it through the parent.
    assert montage_link.folder_for(inside, out, True, False) == (inside, None)
    # Elsewhere: through the export folder, else by name with a note.
    assert montage_link.folder_for(outside, out, True, True) == (out, None)
    folder, note = montage_link.folder_for(outside, out, True, False)
    assert folder == outside and "after an export" in note


# ---------------------------------------------------------------- API

@pytest.fixture
def client(tmp_path, workset, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as api_app

    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")
    root = tmp_path / "montage"
    (root / "bridge").mkdir(parents=True)
    (root / "bridge" / "webui.py").write_text("")
    monkeypatch.setenv("FPA_MONTAGE_ROOT", str(root))
    opened = []
    calls = {"started": 0}

    def start(r, wait=10.0):
        calls["started"] += 1
        return 9890

    monkeypatch.setattr(montage_link, "find_webui", lambda r=None, timeout=0.4: 9890 if calls["started"] else None)
    monkeypatch.setattr(montage_link, "start_webui", start)
    import webbrowser
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: opened.append(url) or True)

    c = TestClient(api_app.app)
    proj, _ = workset
    assert c.post("/workdir/open", json={"path": str(proj.workdir)}).status_code == 200
    assert c.post("/workdir/open-set", json={"name": "shoot"}).status_code == 200
    return c, opened, calls, api_app


def test_api_montage_status_and_open(client, workset):
    c, opened, calls, api_app = client
    proj, folder = workset
    r = c.get("/montage").json()
    assert r["available"] is True and r["port"] is None

    r = c.post("/montage/open", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["started"] is True and calls["started"] == 1
    assert body["use"] == "source" and "after an export" in body["note"]
    q = parse_qs(urlsplit(opened[-1]).fragment.partition("?")[2])
    assert q["folder"] == [str(folder)] and q["name"] == ["shoot"]

    # After a matching export Montage plays the exports; already running, so no second start.
    core = api_app._core()
    _focal_all(core)
    core.export_aligned(proj.output_dir("shoot"), "landscape")
    body = c.post("/montage/open", json={"arrangement": "1"}).json()
    assert body["started"] is False and calls["started"] == 1
    assert body["use"] == "aligned" and body["note"] is None
    q = parse_qs(urlsplit(opened[-1]).fragment.partition("?")[2])
    assert q["arrangement"] == ["1"]
    # An external set links to its focal data only through <workdir>/<set>_aligned.
    assert q["folder"] == [str(proj.output_dir("shoot"))]

    # Reordered since: back to the originals, with a note why.
    assert core.apply_arrange_order([2, 1, 0])
    body = c.post("/montage/open", json={}).json()
    assert body["use"] == "source" and "older" in body["note"]
    q = parse_qs(urlsplit(opened[-1]).fragment.partition("?")[2])
    assert q["folder"] == [str(proj.output_dir("shoot"))], "Montage maps the exports back to the originals"


def test_api_montage_missing(client, monkeypatch):
    c, *_ = client
    monkeypatch.setenv("FPA_MONTAGE_ROOT", "")
    assert c.get("/montage").json()["available"] is False
    assert c.post("/montage/open", json={}).status_code == 404
