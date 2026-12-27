"""Interop round 0.6.2: the tools' registry in Check setup, the Montage folder pref, export staleness by
content, merging a focal_points.json another program changed, portable paths, written_by / written_at,
and refreshing a working copy whose source changed."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest
from PIL import Image

import interop_registry
import provenance
import tags as montage_tags
from aligner_core import EXPORT_RECORD, FocalPointAlignerCore
from focal_merge import merge_focal_data, read_when_free
from project import SEED_BASE, Project
from tests.test_core_io import _make_images

ROOT = Path(__file__).resolve().parent.parent


def _img(path: Path, color=(200, 40, 40), size=(80, 60)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="JPEG")


@pytest.fixture
def dropbox(tmp_path, monkeypatch):
    """A fake Dropbox root (INTEROP_DROPBOX) with an empty registry folder."""
    root = tmp_path / "Dropbox"
    (root / "_software" / "interop" / "registry").mkdir(parents=True)
    monkeypatch.setenv("INTEROP_DROPBOX", str(root))
    return root


def _entry(**kw):
    e = {"format": "interop.tool", "format_version": 1}
    e.update(kw)
    return e


def _plain_core(tmp_path, count=3):
    img_dir = tmp_path / "pkg"
    _make_images(img_dir, count, size=(320, 180))
    return FocalPointAlignerCore({
        "input_folder": str(img_dir), "output_folder": str(tmp_path / "out"),
        "target_width": 160, "target_height": 90,
    })


# ---------------------------------------------------------------- 1. registry

def test_vendored_registry_module_is_the_shared_one():
    assert (ROOT / "interop_registry.py").is_file()
    assert interop_registry.MODULE_VERSION == 1
    assert "aligner" in interop_registry.TOOL_IDS


def test_portable_pack_lists_the_new_modules():
    text = (ROOT / "scripts" / "pack_windows_portable.ps1").read_text()
    for name in ("interop_registry.py", "provenance.py", "focal_merge.py", "file_versions.py", "phone_import.py", "package.json"):
        assert f'"{name}"' in text, name


def test_windows_scripts_are_plain_text():
    """Windows PowerShell 5.1 reads a script without a byte order mark in the old code page: the last byte of
    a long dash is a closing quote there, and the whole script no longer parses."""
    for path in sorted((ROOT / "scripts").glob("*.ps1")):
        assert path.read_bytes().isascii(), path.name


def test_portable_pack_takes_the_program_the_build_makes():
    name = re.search(r'^name = "(.+)"', (ROOT / "src-tauri" / "Cargo.toml").read_text(), re.M).group(1)
    text = (ROOT / "scripts" / "pack_windows_portable.ps1").read_text()
    assert f'$ExePath = Join-Path $ReleaseDir "{name}.exe"' in text
    assert "Copy-Item -Force $ExePath (Join-Path $Dest $ExeName)" in text


def test_a_build_leaves_cargo_toml_as_checked_out():
    """Tauri writes it with LF: with CRLF in the checkout every build on Windows left it changed in git."""
    assert "src-tauri/Cargo.toml text eol=lf" in (ROOT / ".gitattributes").read_text().splitlines()


def test_registry_status_flags_updates(dropbox):
    reg = dropbox / "_software" / "interop" / "registry"
    interop_registry.write_entry(_entry(id="aligner", name="Focal Point Aligner", version="0.6.2",
                                        consumes={"fpa.focal": [2, 2]},
                                        checked_with={"montage": "0.17.4"}), str(reg))
    interop_registry.write_entry(_entry(id="montage", name="Montage", version="0.17.5",
                                        changes=[{"version": "0.17.5", "for_others": "Reads hold_frames."}]),
                                 str(reg))
    st = provenance.registry_status()
    assert st["found"] is True
    assert [f["level"] for f in st["flags"]] == ["update"]
    assert "Reads hold_frames." in st["flags"][0]["text"]
    assert st["summary"].startswith("1 update to review")


def test_registry_status_without_dropbox_or_registry(tmp_path, monkeypatch):
    empty = tmp_path / "NoRegistryHere"
    empty.mkdir()
    monkeypatch.setenv("INTEROP_DROPBOX", str(empty))
    assert provenance.registry_status() == {
        "found": False, "summary": "registry not found", "flags": [],
        "folder": str(empty / "_software" / "interop" / "registry")}
    monkeypatch.setattr(interop_registry, "dropbox_root", lambda: None)
    st = provenance.registry_status()
    assert st["found"] is False and st["summary"] == "registry not found"


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as api_app

    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")
    monkeypatch.delenv("FPA_MONTAGE_ROOT", raising=False)
    return TestClient(api_app.app), api_app


def test_diagnostics_shows_the_registry(api_client, dropbox):
    c, _ = api_client
    reg = dropbox / "_software" / "interop" / "registry"
    interop_registry.write_entry(_entry(id="aligner", version="0.6.2", checked_with={"depthseg": "0.12.1"}), str(reg))
    interop_registry.write_entry(_entry(id="depthseg", name="DepthSeg Studio", version="0.13.0"), str(reg))
    data = c.get("/diagnostics").json()
    check = next(x for x in data["checks"] if x["id"] == "registry")
    assert check["status"] == "warn" and "1 update to review" in check["detail"]
    assert data["registry"]["flags"][0]["tool"] == "depthseg"
    assert "DepthSeg Studio 0.13.0" in data["report"]


def test_diagnostics_never_fails_without_registry(api_client, monkeypatch):
    c, _ = api_client
    monkeypatch.setattr(interop_registry, "dropbox_root", lambda: None)
    data = c.get("/diagnostics").json()
    check = next(x for x in data["checks"] if x["id"] == "registry")
    assert check["status"] == "ok" and check["detail"] == "registry not found"
    assert data["registry"]["flags"] == []


# ---------------------------------------------------------------- 2. Montage folder pref

def test_montage_home_pref_is_saved_and_shown(api_client, tmp_path):
    c, _ = api_client
    home = tmp_path / "elsewhere" / "montage"
    (home / "bridge").mkdir(parents=True)
    (home / "bridge" / "webui.py").write_text("")
    assert c.post("/prefs", json={"montage_home": str(home)}).json()["montage_home"] == str(home)
    data = c.get("/diagnostics").json()
    assert data["montage"]["home"] == str(home) and data["montage"]["pref"] == str(home)
    assert next(x for x in data["checks"] if x["id"] == "montage_home")["detail"] == str(home)
    assert c.get("/montage").json()["root"] == str(home)
    c.post("/prefs", json={"montage_home": ""})  # Turn off
    data = c.get("/diagnostics").json()
    assert data["montage"]["home"] is None and data["montage"]["default"].endswith("montage")


# ---------------------------------------------------------------- 3. export staleness by content

@pytest.fixture
def workset(tmp_path):
    folder = tmp_path / "elsewhere" / "shoot"
    for i in range(3):
        _img(folder / f"img{i}.jpg", color=(60 * i, 80, 120))
    proj = Project(tmp_path / "work")
    proj.add_sources([folder])
    return proj, folder


def _focal_all(core):
    for i in range(core.total_images):
        core.navigate_to(i)
        core.set_focal_point(40, 30)
        core.confirm_and_save()


def test_export_goes_stale_when_a_focal_changes(workset):
    proj, _ = workset
    core = FocalPointAlignerCore(proj.core_config("shoot", 40, 30))
    _focal_all(core)
    out = proj.output_dir("shoot")
    core.export_aligned(out, "landscape")
    rec = json.loads((out / EXPORT_RECORD).read_text())
    assert rec["content_hash"].startswith("sha256:")
    assert core.export_status() == {"current": True, "reason": None}

    core.navigate_to(1)
    core.set_focal_point(30, 20)       # same order, other focal
    core.confirm_and_save()
    assert core.export_status() == {"current": False, "reason": "content"}
    assert not core.export_matches_order()

    core.navigate_to(1)
    core.set_focal_point(40, 30)       # back as exported
    core.confirm_and_save()
    assert core.export_matches_order()
    core.set_target_size(50, 30)       # other size
    assert core.export_status()["reason"] == "content"


def test_old_records_without_hash_are_judged_by_order(workset):
    proj, _ = workset
    core = FocalPointAlignerCore(proj.core_config("shoot", 40, 30))
    _focal_all(core)
    out = proj.output_dir("shoot")
    core.export_aligned(out, "landscape")
    rec = json.loads((out / EXPORT_RECORD).read_text())
    rec.pop("content_hash")            # written by 0.6.1
    (out / EXPORT_RECORD).write_text(json.dumps(rec))
    core.navigate_to(0)
    core.set_focal_point(20, 20)
    core.confirm_and_save()
    assert core.export_matches_order()


# ---------------------------------------------------------------- 4. another writer changed the file

def test_save_merges_a_file_another_program_changed(tmp_path):
    core = _plain_core(tmp_path)
    for i in range(3):
        core.focal_points[i] = (100 + i, 50)
    core.save_focal_points()
    path = core.json_path

    # DepthSeg (or a second window) writes the file while the set is open.
    theirs = json.loads(path.read_text())
    theirs["image0001.jpg"] = {**theirs["image0001.jpg"], "focal_x": 222, "depthseg_track": "spot1"}
    theirs["_depthseg_focus"] = {"point": [1, 2, 3]}
    theirs["_meta"]["written_by"] = "DepthSeg Studio 0.13.0"
    theirs["_meta"]["depthseg_job"] = "j1"
    theirs["image0009.jpg"] = {"focal_x": 1, "focal_y": 2, "depthseg_track": "gone-file"}
    tmp = path.with_name("other.tmp")
    tmp.write_text(json.dumps(theirs))
    os.replace(tmp, path)

    core.focal_points[0] = (111, 55)   # this session edits image0000 only
    core.save_focal_points()

    data = json.loads(path.read_text())
    assert data["image0000.jpg"]["focal_x"] == 111, "this session's edit"
    assert data["image0001.jpg"]["focal_x"] == 222, "the other writer's edit of an entry not edited here"
    assert data["image0001.jpg"]["depthseg_track"] == "spot1"
    assert data["_depthseg_focus"] == {"point": [1, 2, 3]}
    assert data["_meta"]["depthseg_job"] == "j1"
    assert data["_meta"]["written_by"].startswith("Focal Point Aligner")
    assert data["image0009.jpg"]["depthseg_track"] == "gone-file", "never drop another tool's entry"
    assert core.focal_points[1] == (222, data["image0001.jpg"]["focal_y"]), "applied to the session"
    assert core.external_merge and "DepthSeg Studio 0.13.0" in core.external_merge["text"]
    assert core.external_merge["taken"] == ["image0001.jpg", "image0009.jpg"]
    assert core.session_snapshot()["external_merge"]["n"] == 1

    # A later save with no other writer keeps everything and reports nothing new.
    core.focal_points[2] = (130, 60)
    core.save_focal_points()
    data = json.loads(path.read_text())
    assert data["image0001.jpg"]["focal_x"] == 222 and data["image0009.jpg"]
    assert core.external_merge["n"] == 1


def test_both_edited_one_entry_this_session_wins_their_keys_stay(tmp_path):
    core = _plain_core(tmp_path)
    core.focal_points[0] = (100, 50)
    core.save_focal_points()
    theirs = json.loads(core.json_path.read_text())
    theirs["image0000.jpg"] = {**theirs["image0000.jpg"], "focal_x": 5, "depthseg_track": "t"}
    core.json_path.write_text(json.dumps(theirs))
    os.utime(core.json_path, ns=(1, 1))  # even with an unhelpful mtime the stamp differs (size / inode)
    core.focal_points[0] = (150, 70)
    core.save_focal_points()
    entry = json.loads(core.json_path.read_text())["image0000.jpg"]
    assert (entry["focal_x"], entry["focal_y"]) == (150, 70)
    assert entry["depthseg_track"] == "t"
    assert core.external_merge["conflicts"] == ["image0000.jpg"]


def test_unreadable_external_file_is_copied_aside(tmp_path):
    core = _plain_core(tmp_path)
    core.focal_points[0] = (100, 50)
    core.save_focal_points()
    core.json_path.write_text("{ half written")
    core.save_focal_points()
    copies = list(core.json_path.parent.glob("focal_points.json.external-*"))
    assert len(copies) == 1 and copies[0].read_text() == "{ half written"
    assert json.loads(core.json_path.read_text())["image0000.jpg"]["focal_x"] == 100
    assert "could not be read" in core.external_merge["text"]


def test_rewritten_entry_is_not_an_edit():
    base = {"a.jpg": {"focal_x": 1, "focal_y": 2}}
    ours = {"a.jpg": {"focal_x": 1, "focal_y": 2, "flip_h": False, "crop_scale": 1.0, "timestamp": "t",
                      "original_width": 9, "original_height": 9}}
    theirs = {"a.jpg": {"focal_x": 3, "focal_y": 2}}
    merged, report = merge_focal_data(base, ours, theirs)
    assert merged["a.jpg"] == {"focal_x": 3, "focal_y": 2} and report["taken"] == ["a.jpg"]


# ---------------------------------------------------------------- 5 + 6. portable paths, written_by

def test_export_record_has_portable_paths_and_writer(tmp_path, monkeypatch):
    root = tmp_path / "Dropbox"
    folder = root / "photos" / "shoot"
    for i in range(2):
        _img(folder / f"img{i}.jpg")
    monkeypatch.setenv("INTEROP_DROPBOX", str(root))
    proj = Project(root / "work")
    proj.add_sources([folder])
    core = FocalPointAlignerCore(proj.core_config("shoot", 40, 30))
    _focal_all(core)
    out = proj.output_dir("shoot")
    core.export_aligned(out, "landscape")
    rec = json.loads((out / EXPORT_RECORD).read_text())
    assert rec["_meta"]["format"] == "fpa.export" and rec["_meta"]["version"] == 1
    assert rec["_meta"]["written_by"] == f"Focal Point Aligner {provenance.app_version()}"
    assert rec["_meta"]["written_at"][-6] in "+-"            # local time with its offset
    assert rec["source_folder_rel"] == "../../photos/shoot"
    assert rec["source_folder_dropbox"] == "dropbox://photos/shoot"
    assert rec["focal_points_rel"] == "../.fpa/sets/shoot/focal_points.json"
    f0 = rec["files"][0]
    assert f0["source_path_rel"] == "../../photos/shoot/img0.jpg"
    assert f0["source_path_dropbox"] == "dropbox://photos/shoot/img0.jpg"
    assert f0["source_path"] == str((folder / "img0.jpg").resolve())

    data = json.loads(proj.state_dir("shoot").joinpath("focal_points.json").read_text())
    meta = data["_meta"]
    assert meta["source_folder_rel"] == "../../../../photos/shoot"
    assert meta["source_folder_dropbox"] == "dropbox://photos/shoot"
    assert meta["written_by"].startswith("Focal Point Aligner ") and meta["written_at"]

    # Readers prefer the relative form, then dropbox://, then the absolute path.
    state = proj.state_dir("shoot")
    assert provenance.resolve_stored(meta, "source_folder", state).resolve() == folder.resolve()
    moved = {"source_folder": "/nowhere/abs", "source_folder_rel": "../nowhere",
             "source_folder_dropbox": "dropbox://photos/shoot"}
    assert provenance.resolve_stored(moved, "source_folder", state).resolve() == folder.resolve()


def test_outside_dropbox_there_is_no_dropbox_form(tmp_path, monkeypatch):
    elsewhere = tmp_path / "NotDropbox"
    elsewhere.mkdir()
    monkeypatch.setenv("INTEROP_DROPBOX", str(elsewhere))
    d = provenance.add_portable({}, "p", tmp_path / "a" / "b", tmp_path / "a")
    assert d == {"p": str(tmp_path / "a" / "b"), "p_rel": "b"}


def test_montage_json_says_who_wrote_it(tmp_path):
    (tmp_path / "montage.json").write_text(json.dumps({
        "_written_by": "DepthSeg Studio 0.12.1", "_meta": {"format": "montage.sidecar", "version": 0}}))
    montage_tags.edit_tags(tmp_path, ["a.jpg"], add=["x"])
    data = json.loads((tmp_path / "montage.json").read_text())
    assert data["_written_by"] == "DepthSeg Studio 0.12.1"
    assert data["_meta"]["written_by"] == provenance.written_by()
    assert data["_meta"]["written_at"]


# ---------------------------------------------------------------- 7. working copy follows its source

def _write(path: Path, data: dict):
    path.write_text(json.dumps(data, indent=2))


def test_working_copy_takes_source_changes(workset):
    proj, folder = workset
    _write(folder / "focal_points.json", {"img0.jpg": {"focal_x": 10, "focal_y": 10},
                                         "_depthseg_focus": {"v": 1}})
    proj, folder = Project(proj.workdir), folder
    proj.list_sets()  # copies it in
    state = proj.state_dir("shoot")
    assert (state / SEED_BASE).is_file()
    # The source changes later (DepthSeg ran again).
    _write(folder / "focal_points.json", {"img0.jpg": {"focal_x": 20, "focal_y": 10},
                                         "img1.jpg": {"focal_x": 5, "focal_y": 5},
                                         "_depthseg_focus": {"v": 2}})
    info = next(s for s in proj.list_sets() if s["name"] == "shoot")
    assert info["source_changed"] is None
    copy = json.loads((state / "focal_points.json").read_text())
    assert copy["img0.jpg"]["focal_x"] == 20 and copy["img1.jpg"]["focal_x"] == 5
    assert copy["_depthseg_focus"] == {"v": 2}


def test_working_copy_with_edits_is_flagged_then_merged_on_open(workset):
    proj, folder = workset
    _write(folder / "focal_points.json", {"img0.jpg": {"focal_x": 10, "focal_y": 10},
                                         "img1.jpg": {"focal_x": 10, "focal_y": 10}})
    core = FocalPointAlignerCore(proj.core_config("shoot", 40, 30))
    core.navigate_to(0)
    core.set_focal_point(33, 22)       # edited here
    core.confirm_and_save()
    _write(folder / "focal_points.json", {"img0.jpg": {"focal_x": 70, "focal_y": 10},
                                         "img1.jpg": {"focal_x": 60, "focal_y": 10}})
    info = next(s for s in proj.list_sets() if s["name"] == "shoot")
    assert info["source_changed"]["conflicts"] == ["img0.jpg"]
    # (The preview thread of the save above may still be saving.)
    copy = json.loads(read_when_free(proj.state_dir("shoot") / "focal_points.json"))
    assert copy["img0.jpg"]["focal_x"] == 33, "listing never overwrites an edit"

    core = FocalPointAlignerCore(proj.core_config("shoot", 40, 30))  # opening the set
    assert core.focal_points[0][0] == 33, "your edit wins"
    assert core.focal_points[1][0] == 60, "the source's change to an entry not edited here"
    assert "kept your edits for img0.jpg" in proj.refresh_notes["shoot"]
    assert next(s for s in proj.list_sets() if s["name"] == "shoot")["source_changed"] is None


def test_open_set_reports_the_refresh(workset, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as api_app

    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")
    proj, folder = workset
    _write(folder / "focal_points.json", {"img0.jpg": {"focal_x": 10, "focal_y": 10}})
    c = TestClient(api_app.app)
    assert c.post("/workdir/open", json={"path": str(proj.workdir)}).status_code == 200
    _write(folder / "focal_points.json", {"img0.jpg": {"focal_x": 20, "focal_y": 10}})
    session = c.post("/workdir/open-set", json={"name": "shoot"}).json()["session"]
    assert "took its changes for 1 picture" in session["external_merge"]["text"]


# ---------------------------------------------------------------- a file that is open elsewhere for a moment
# Windows refuses to open or replace focal_points.json while a preview thread's save, Dropbox or a virus
# scanner has it. (Real handles are not used: only Windows refuses, and only for a moment.)

def _locked(monkeypatch, name: str, times: int):
    """The next ``times`` times a file called ``name`` is opened to read, or replaced, it is refused."""
    import builtins
    import io
    left = {"read": times, "replace": times}
    real_open, real_replace = builtins.open, os.replace

    def refuse(what, path):
        if Path(path).name == name and left[what] > 0:
            left[what] -= 1
            raise PermissionError(13, "Access is denied", str(path))

    def fake_open(file, mode="r", *a, **kw):
        if isinstance(file, (str, os.PathLike)) and "r" in mode:
            refuse("read", file)
        return real_open(file, mode, *a, **kw)

    def fake_replace(src, dst, **kw):
        refuse("replace", dst)
        return real_replace(src, dst, **kw)

    monkeypatch.setattr(builtins, "open", fake_open)
    monkeypatch.setattr(io, "open", fake_open)      # Path.read_text / read_bytes
    monkeypatch.setattr(os, "replace", fake_replace)
    return left


@pytest.mark.parametrize("times", [2, 10_000])
def test_an_edited_copy_that_is_locked_is_not_taken_as_empty(workset, monkeypatch, times):
    proj, folder = workset
    _write(folder / "focal_points.json", {f"img{i}.jpg": {"focal_x": 10, "focal_y": 10} for i in range(2)})
    copy = Path(proj.core_config("shoot", 40, 30)["state_folder"]) / "focal_points.json"
    mine = {"img0.jpg": {"focal_x": 33, "focal_y": 22}, "img1.jpg": {"focal_x": 10, "focal_y": 10},
            "img2.jpg": {"focal_x": 44, "focal_y": 11}}
    _write(copy, mine)
    _write(folder / "focal_points.json", {"img0.jpg": {"focal_x": 70, "focal_y": 10},
                                         "img1.jpg": {"focal_x": 60, "focal_y": 10}})
    with monkeypatch.context() as m:
        left = _locked(m, "focal_points.json", 0)
        real = Project._refresh_from_source

        def refresh(self, name, state, src, dst, resolve):     # the source can be read, the copy cannot
            raw = src.read_bytes()
            m.setattr(Path, "read_bytes", lambda p, _r=Path.read_bytes: raw if p == src else _r(p))
            left["read"] = times
            try:
                return real(self, name, state, src, dst, resolve)
            finally:
                left["read"] = 0
        m.setattr(Project, "_refresh_from_source", refresh)
        proj.core_config("shoot", 40, 30)      # opening the set
    after = json.loads(copy.read_text())
    assert after["img0.jpg"]["focal_x"] == 33 and after["img2.jpg"]["focal_x"] == 44, "no edit is lost"
    assert after["img1.jpg"]["focal_x"] == (60 if times == 2 else 10), "else at the next look"


def test_a_save_waits_until_the_file_is_free(tmp_path, monkeypatch):
    core = _plain_core(tmp_path)
    core.save_focal_points()
    core.focal_points[0], core.image_dimensions[0] = (33, 22), (320, 180)
    with monkeypatch.context() as m:
        _locked(m, "focal_points.json", 2)
        core.save_focal_points()
    assert json.loads(core.json_path.read_text())[core.image_files[0].name]["focal_x"] == 33


def test_a_save_that_fails_leaves_no_temporary_file(tmp_path, monkeypatch):
    core = _plain_core(tmp_path)
    core.save_focal_points()
    with monkeypatch.context() as m:
        _locked(m, "focal_points.json", 10_000)
        core.save_focal_points()
    assert [p.name for p in core.json_path.parent.iterdir() if ".tmp" in p.name] == []


@pytest.mark.parametrize("times", [2, 10_000])
def test_a_set_opened_while_its_file_is_locked_keeps_its_points(tmp_path, monkeypatch, times):
    first = _plain_core(tmp_path)
    for i, f in enumerate(first.image_files):
        first.focal_points[i], first.image_dimensions[i] = (50 + i, 40), (320, 180)
    first.save_focal_points()
    names = [f.name for f in first.image_files]
    config = {"input_folder": str(first.input_folder), "output_folder": str(first.output_folder),
              "target_width": 160, "target_height": 90}
    with monkeypatch.context() as m:
        _locked(m, "focal_points.json", times)
        core = FocalPointAlignerCore(config)
    if times == 2:
        assert core.focal_points[0][0] == 50
    core.focal_points[1], core.image_dimensions[1] = (99, 9), (320, 180)
    core.save_focal_points()
    data = json.loads(core.json_path.read_text())
    assert [data[n]["focal_x"] for n in names] == [50, 99, 52]
    assert core.focal_points[0][0] == 50, "the open set shows them again too"


def test_a_save_that_had_to_wait_keeps_what_changed_meanwhile(tmp_path, monkeypatch):
    """The file was refused because another program was writing it: its change is merged, not overwritten."""
    core = _plain_core(tmp_path)
    for i in range(3):
        core.focal_points[i], core.image_dimensions[i] = (50 + i, 40), (320, 180)
    core.save_focal_points()
    names = [f.name for f in core.image_files]
    core.focal_points[0] = (33, 22)     # edited here
    real, calls = Path.replace, []

    def refused_once(self, target):
        if not calls:
            calls.append(target)
            data = json.loads(core.json_path.read_text())
            data[names[1]]["focal_x"] = 77
            _write(core.json_path, data)
            raise PermissionError(13, "Access is denied", str(target))
        return real(self, target)

    monkeypatch.setattr(Path, "replace", refused_once)
    core.save_focal_points()
    data = json.loads(core.json_path.read_text())
    assert calls and [data[n]["focal_x"] for n in names] == [33, 77, 52]
