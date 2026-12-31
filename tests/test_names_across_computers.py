"""One Dropbox folder on a Mac and a Windows PC: Dropbox spells "ü" as u + dots on the Mac and as one character
on Windows, so what one computer wrote names the same file differently on the other. ``exact_names`` stands for
the Windows disk, where the other spelling is not found and two files may differ in nothing else."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import aligner_core
import api.app as api_app
import batch
import in_place
import phone_import
import provenance
import tags as montage_tags
from aligner_core import FocalPointAlignerCore
from project import Project
from tests.exact_names import NFC, NFD, exact_names

K = [f"Küche {i}.jpg" for i in range(4)]
MAC, PC = [NFD(n) for n in K], [NFC(n) for n in K]
SET = "Küche"


def _img(path: Path, color=(200, 40, 40), size=(80, 60)) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="JPEG")
    return path.read_bytes()


def _folder(folder: Path, names) -> Path:
    for i, name in enumerate(names):
        _img(folder / name, (40 * i, 80, 120))
    return folder


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _sidecar(folder: Path, assets: dict) -> None:
    _write(folder / "montage.json", {"_meta": {"format": "montage.sidecar", "version": 0}, "assets": assets})


def _assets(folder: Path) -> dict:
    return _json(folder / "montage.json")["assets"]


def _core(folder: Path, out: Path, **more) -> FocalPointAlignerCore:
    return FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(out),
                                  "target_width": 40, "target_height": 30, **more})


def _focal(x, when="2026-12-01T10:00:00", **more) -> dict:
    return {"focal_x": x, "focal_y": 5, "timestamp": when, **more}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")
    monkeypatch.setenv("FPA_MONTAGE_INDEX", "")
    monkeypatch.setattr(api_app, "_project", None)
    monkeypatch.setattr(api_app, "_session", None)
    return TestClient(api_app.app)


@pytest.fixture
def pc_disk(tmp_path, monkeypatch):
    exact_names(monkeypatch, tmp_path)


# ---------------------------------------------------------------- tags


def test_tags_from_the_pc_show_and_stay_one_entry(tmp_path, client):
    folder = _folder(tmp_path / "work" / NFD(SET), MAC[1:3])
    _sidecar(folder, {PC[1]: {"tags": ["grün"], "relations": {"pairs": [PC[2]]}, "note": "n"}})
    client.post("/workdir/open", json={"path": str(tmp_path / "work")})
    client.post("/workdir/open-set", json={"name": NFD(SET)})
    assert client.get("/tags").json()["files"] == {MAC[1]: ["grün"], MAC[2]: []}
    # The key stays as Montage on the PC finds it, with what else is in the entry.
    r = client.post("/tags", json={"files": [MAC[1], PC[2]], "add": ["night"]})
    assert r.json()["files"] == {MAC[1]: ["grün", "night"], MAC[2]: ["night"]}
    assert _assets(folder) == {PC[1]: {"tags": ["grün", "night"], "relations": {"pairs": [PC[2]]}, "note": "n"},
                               MAC[2]: {"tags": ["night"]}}
    client.post("/tags", json={"files": [MAC[1], MAC[2]], "remove": ["night", "grün"]})
    assert _assets(folder) == {PC[1]: {"relations": {"pairs": [PC[2]]}, "note": "n"}}


def test_two_entries_for_one_file_become_one(tmp_path):
    folder = _folder(tmp_path, MAC[1:2])
    _sidecar(folder, {PC[1]: {"tags": ["pc"], "sound": "own"}, MAC[1]: {"tags": ["mac"], "thread": "t"}})
    assert montage_tags.folder_tags(folder, [MAC[1]])["files"] == {MAC[1]: ["mac", "pc"]}
    montage_tags.edit_tags(folder, [MAC[1]], add=["new"])
    assert _assets(folder) == {MAC[1]: {"tags": ["mac", "new", "pc"], "sound": "own", "thread": "t"}}


def test_a_tag_removed_from_two_entries_is_gone(tmp_path):
    folder = _folder(tmp_path, MAC[1:2])
    _sidecar(folder, {PC[1]: {"tags": ["x"]}, MAC[1]: {"tags": ["x"]}})
    assert montage_tags.edit_tags(folder, [MAC[1]], remove=["x"]) == {MAC[1]: []}
    assert _assets(folder) == {}


def test_two_files_that_differ_only_in_the_spelling_keep_their_own_tags(tmp_path, pc_disk):
    folder = _folder(tmp_path / "set", [MAC[1], PC[1]])
    _sidecar(folder, {PC[1]: {"tags": ["pc"]}})
    assert montage_tags.folder_tags(folder, [MAC[1], PC[1]])["files"] == {MAC[1]: [], PC[1]: ["pc"]}
    montage_tags.edit_tags(folder, [MAC[1]], add=["mac"])
    assert _assets(folder) == {PC[1]: {"tags": ["pc"]}, MAC[1]: {"tags": ["mac"]}}
    (folder / MAC[1]).rename(folder / "a.jpg")
    montage_tags.rename_keys(folder, {MAC[1]: "a.jpg"})
    assert _assets(folder) == {PC[1]: {"tags": ["pc"]}, "a.jpg": {"tags": ["mac"]}}
    (folder / PC[1]).rename(folder / MAC[1])        # both renamed at once: each entry goes with its own file
    (folder / "a.jpg").rename(folder / PC[1])
    montage_tags.rename_keys(folder, {PC[1]: MAC[1], "a.jpg": PC[1]})
    assert _assets(folder) == {MAC[1]: {"tags": ["pc"]}, PC[1]: {"tags": ["mac"]}}


def test_tags_follow_renames_copies_moves_and_removals(tmp_path):
    folder, other = _folder(tmp_path / "a", MAC), _folder(tmp_path / "b", [])
    other.mkdir()
    start = {PC[1]: {"tags": ["one"], "resolve": {"x": 1}}, PC[2]: {"tags": ["two"]}, PC[3]: {"tags": ["three"]}}
    _sidecar(folder, start)
    assert montage_tags.rename_keys(folder, {MAC[1]: "new.jpg"})
    assert _assets(folder) == {"new.jpg": start[PC[1]], PC[2]: start[PC[2]], PC[3]: start[PC[3]]}
    assert montage_tags.copy_key(folder, MAC[2], "copy.jpg")
    assert _assets(folder)["copy.jpg"] == {"tags": ["two"]}
    assert montage_tags.add_stills(folder, MAC[3], other, ["still.jpg"], "clip")
    assert _assets(other) == {"still.jpg": {"tags": ["three"], "thread": "clip"}}
    assert montage_tags.move_keys(folder, other, [MAC[2]]) == [MAC[2]]
    assert PC[2] not in _assets(folder) and _assets(other)[MAC[2]] == {"tags": ["two"]}
    assert montage_tags.drop_keys(folder, [MAC[3]])
    assert set(_assets(folder)) == {"new.jpg", "copy.jpg"}


def test_tags_from_the_state_folder_join_the_entry_that_is_there(tmp_path):
    folder, state = _folder(tmp_path / "a", MAC[1:2]), tmp_path / "state"
    _sidecar(folder, {PC[1]: {"tags": ["pc"]}})
    _sidecar(state, {MAC[1]: {"tags": ["old"], "note": "n"}})
    assert montage_tags.move_sidecar(state, folder) == "merged"
    assert _assets(folder) == {PC[1]: {"tags": ["old", "pc"], "note": "n"}}


def test_a_tag_from_a_folders_name_is_suggested_once(tmp_path):
    index = tmp_path / "index.json"
    _write(index, {"assets": [{"tags": [NFD("küche")]}, {"tags": [NFC("küche")]}]})
    assert montage_tags.library_vocabulary(index) == {NFC("küche"): 2}


# ---------------------------------------------------------------- focal_points.json


def test_two_entries_for_one_picture_are_joined(tmp_path):
    """Up to 0.8.1 the Mac wrote its own entry beside the PC's: the later focal point counts, and what other
    tools wrote stays, whichever entry has it."""
    folder = _folder(tmp_path / "set", MAC[1:4])
    late = "2026-12-20T10:00:00"
    _write(folder / "focal_points.json", {
        "_meta": {"version": "2.0"},
        "order": [PC[2], MAC[1], PC[1], MAC[2], MAC[3]],
        "arrangements": {"original": [MAC[1], MAC[2], MAC[3], PC[1]], "1": [PC[3], PC[1], MAC[1], PC[2]]},
        PC[1]: _focal(11, late), MAC[1]: _focal(1, depthseg_track="a"),
        PC[2]: _focal(12, depthseg_track="b"), MAC[2]: _focal(2, late),
        PC[3]: _focal(13), MAC[3]: {"crop_scale": 1.0},
    })
    core = _core(folder, tmp_path / "out")
    assert [f.name for f in core.image_files] == [MAC[1], MAC[2], MAC[3]]
    assert [core.focal_points[i][0] for i in range(3)] == [11, 2, 13]
    assert core.arrangements == {"original": [MAC[1], MAC[2], MAC[3]], "1": [MAC[3], MAC[1], MAC[2]]}
    assert core.recall_arrangement("1") and [f.name for f in core.image_files] == [MAC[3], MAC[1], MAC[2]]
    data = _json(core.json_path)
    assert not set(PC) & set(data)
    assert data[MAC[1]]["depthseg_track"] == "a" and data[MAC[2]]["depthseg_track"] == "b"


def test_a_discarded_picture_does_not_hide_the_one_spelled_differently(tmp_path, pc_disk):
    folder = _folder(tmp_path / "set", [MAC[1], PC[1], MAC[2]])
    _write(tmp_path / "state" / "focal_points.json",
           {"_meta": {"version": "2.0"}, "discarded": [PC[1], PC[2]], MAC[1]: _focal(1), PC[1]: _focal(2)})
    core = _core(folder, tmp_path / "out", state_folder=str(tmp_path / "state"))
    assert [f.name for f in core.image_files] == [MAC[1]] and core.focal_points[0][0] == 1
    assert core.restore_discarded(PC[1]) == (True, None)
    assert [f.name for f in core.image_files] == [MAC[1], PC[1]] and core.focal_points[1][0] == 2


def test_a_discarded_picture_comes_back_on_the_other_computer(tmp_path, pc_disk):
    folder = _folder(tmp_path / "set", ["a.jpg"])
    _img(folder / "discarded" / "invalid" / PC[1])
    _write(folder / "focal_points.json", {"_meta": {"version": "2.0"}, "discarded": [MAC[1]], MAC[1]: _focal(3)})
    core = _core(folder, tmp_path / "out")
    assert core.discarded_names() == [PC[1]]
    assert core.restore_discarded(MAC[1]) == (True, None)
    assert core.focal_points == {1: (3, 5)}


def test_an_order_from_outside_the_page_is_found(tmp_path):
    core = _core(_folder(tmp_path / "set", MAC[1:3]), tmp_path / "out")
    assert core.save_arrangement_slot("1", [PC[2], PC[1]])
    assert core.arrangements["1"] == [MAC[2], MAC[1]]


# ---------------------------------------------------------------- exports


def test_an_export_from_the_pc_is_still_current(tmp_path):
    pc = _folder(tmp_path / "pc", PC[1:3])
    core = _core(pc, tmp_path / "out")
    core.focal_points = {0: (20, 20), 1: (30, 30)}
    core.save_focal_points()
    core.export_aligned(str(tmp_path / "out"))
    mac = _folder(tmp_path / "mac", MAC[1:3])
    shutil.copy2(pc / "focal_points.json", mac)
    core = _core(mac, tmp_path / "out")
    assert core.export_status() == {"current": True, "reason": None}
    core.focal_points[0] = (21, 20)
    assert core.export_status()["reason"] == "content"
    core.focal_points[0] = (20, 20)
    core.apply_arrange_order([1, 0])
    assert core.export_status()["reason"] == "order"


def test_originals_are_not_exported_over_when_their_folder_is_spelled_differently(tmp_path):
    folder = _folder(tmp_path / NFD(SET), ["0000.jpg", "0001.jpg"])
    before = (folder / "0000.jpg").read_bytes()
    core = _core(folder, tmp_path / "out")
    core.focal_points = {0: (20, 20)}
    if not (tmp_path / NFC(SET)).exists():
        pytest.skip("this disk tells the two folders apart")
    with pytest.raises(ValueError, match="folder of the originals"):
        core.export_aligned(str(tmp_path / NFC(SET)))
    assert (folder / "0000.jpg").read_bytes() == before


def test_a_data_movie_named_by_the_pc_is_left_out(tmp_path):
    folder = tmp_path / "work" / NFD(SET)
    _folder(folder, [NFD("Größe.jpg"), NFD("Tiefe ä.jpg"), "a.jpg"])
    _write(folder / "montage.json", {"skip": [NFC("Größe*")]})
    _write(folder.parent / "depthseg_manifest.json", {"format": "depthseg.manifest", "assets": [
        {"role": "depth", "path": NFC(f"{SET}/Tiefe ä.jpg")}, {"role": "picture", "path": f"{SET}/a.jpg"}]})
    assert [f.name for f in _core(folder, tmp_path / "out").image_files] == ["a.jpg"]


def test_a_skipped_file_does_not_take_the_other_spelling_along(tmp_path, pc_disk):
    folder = _folder(tmp_path / "set", [MAC[1], PC[1]])
    _write(folder / "montage.json", {"skip": [PC[1]]})
    assert [f.name for f in _core(folder, tmp_path / "out").image_files] == [MAC[1]]


# ---------------------------------------------------------------- sets of a working directory


def test_a_set_opens_by_either_spelling(tmp_path, client):
    work = tmp_path / "work"
    _folder(work / NFD(SET), ["a.jpg"])
    _folder(tmp_path / "away" / "Bäder", ["b.jpg"])
    client.post("/workdir/open", json={"path": str(work)})
    client.post("/workdir/add", json={"paths": [str(tmp_path / "away" / "Bäder")]})
    r = client.post("/workdir/open-set", json={"name": NFC(SET)})
    assert r.status_code == 200 and r.json()["set"] == NFD(SET)
    # Opened already: "next" goes on to the other one.
    assert client.post("/workdir/next", json={}).json()["set"] == "Bäder"
    assert client.post("/workdir/next", json={}).json()["session"] is None
    r = client.post("/workdir/merge", json={"names": [NFC(SET), NFD("Bäder")], "dest_name": "both"})
    assert r.json()["report"]["merged_count"] == 2
    assert client.post("/workdir/remove", json={"name": NFD("Bäder")}).status_code == 200
    assert client.post("/workdir/open-set", json={"name": "Kuche"}).status_code == 404


def test_a_working_directory_is_listed_once_in_recent(tmp_path, client):
    (tmp_path / NFD("Büro")).mkdir()
    if not (tmp_path / NFC("Büro")).exists():
        pytest.skip("this disk tells the two folders apart")
    for form in (NFD, NFC):
        client.post("/workdir/open", json={"path": str(tmp_path / form("Büro"))})
    assert api_app.load_prefs()["recent_workdirs"] == [str((tmp_path / NFC("Büro")).resolve())]


def test_new_sets_do_not_take_a_name_that_is_there_in_the_other_spelling(tmp_path):
    work = tmp_path / "work"
    _folder(work / NFD(SET), ["a.jpg"])
    proj = Project(work)
    sent = tmp_path / "sent.zip"
    with zipfile.ZipFile(sent, "w") as zf:
        zf.writestr(NFC(f"{SET}/b.jpg"), _img(tmp_path / "b.jpg"))
    assert proj.import_archive(sent) == NFC(SET) + "-2"
    assert proj.create_set(NFC(SET), lambda d: [_img(d / "c.jpg") and "c.jpg"]) == NFC(SET) + "-3"
    away = _folder(tmp_path / "away" / NFC(SET), ["d.jpg"])
    assert proj.add_sources([away]) == [NFC(SET) + "-4"]


def test_an_added_set_and_a_folder_of_its_name_do_not_share_their_data(tmp_path):
    work = tmp_path / "work"
    proj = Project(work)
    away = _folder(tmp_path / "away" / NFC(SET), ["a.jpg"])
    proj.add_sources([away])
    core = FocalPointAlignerCore(proj.core_config(NFC(SET), 40, 30))
    core.focal_points = {0: (7, 7)}
    core.save_focal_points()
    _folder(work / NFD(SET), ["a.jpg"])     # comes later, from the other computer
    sets = {s["name"]: s["focal_count"] for s in proj.list_sets()}
    assert sets == {NFD(SET) + "-2": 0, NFC(SET): 1}


def test_a_folder_added_again_in_the_other_spelling_is_the_same_one(tmp_path):
    away = _folder(tmp_path / "away" / NFD(SET), ["a.jpg"])
    other = tmp_path / "away" / NFC(SET)
    if not other.exists():
        pytest.skip("this disk tells the two folders apart")
    proj = Project(tmp_path / "work")
    proj.add_sources([away])
    core = FocalPointAlignerCore(proj.core_config(NFD(SET), 40, 30))
    core.focal_points = {0: (7, 7)}
    core.save_focal_points()
    assert proj.add_sources([other]) == []
    proj.remove_source(NFD(SET))
    assert proj.add_sources([other]) == [NFC(SET)]      # and not -2: its focal points are there
    assert proj.list_sets()[0]["focal_count"] == 1


def test_a_folder_inside_the_working_directory_is_not_added_twice(tmp_path):
    folder = _folder(tmp_path / NFD("Büro") / "set", ["a.jpg"])
    if not (tmp_path / NFC("Büro")).exists():
        pytest.skip("this disk tells the two folders apart")
    proj = Project(tmp_path / NFC("Büro"))
    assert proj.add_sources([folder]) == [] and len(proj.sets()) == 1
    with pytest.raises(phone_import.PhoneImportError, match="inside the working directory"):
        phone_import.check_phone_folder(folder, proj.workdir)


def test_the_voice_folder_is_not_taken_from_inside_the_phone_folder(tmp_path, client):
    (tmp_path / NFD("Büro") / "Voice").mkdir(parents=True)
    if not (tmp_path / NFC("Büro")).exists():
        pytest.skip("this disk tells the two folders apart")
    client.post("/workdir/open", json={"path": str(tmp_path / "work")})
    r = client.post("/workdir/phone/folders", json={"phone_folder": str(tmp_path / NFC("Büro")),
                                                    "voice_folder": str(tmp_path / NFD("Büro") / "Voice")})
    assert r.status_code == 400 and "inside the phone folder" in r.json()["detail"]


def test_paths_below_a_folder_spelled_differently_stay_portable(tmp_path, monkeypatch):
    monkeypatch.setattr(provenance, "dropbox_root", lambda: str(tmp_path / NFC("Jürgen")))
    base = tmp_path / NFC("Jürgen") / "work" / ".fpa"
    base.mkdir(parents=True)
    media = tmp_path / NFD("Jürgen") / "Fotos"
    media.mkdir(parents=True, exist_ok=True)
    if not (tmp_path / NFC("Jürgen") / "Fotos").exists():
        pytest.skip("this disk tells the two folders apart")
    d = provenance.add_portable({}, "source_folder", media, base)
    assert (d["source_folder_rel"], d["source_folder_dropbox"]) == ("../../Fotos", "dropbox://Fotos")


def test_a_set_the_mac_added_is_found_on_the_pc(tmp_path, pc_disk):
    """Its name in fpa_project.json is the Mac's; its data and exports came through Dropbox."""
    work = tmp_path / "work"
    _write(work / "fpa_project.json", {"version": 1, "mode": "copy", "sources": [
        {"name": NFD(SET), "path": str(tmp_path / "away" / NFD(SET))}]})
    away = _folder(tmp_path / "away" / NFC(SET), [PC[1]])
    _write(work / ".fpa" / "sets" / NFC(SET) / "focal_points.json", {
        "_meta": {"version": "2.0", "source_folder": "/away", "source_folder_rel": NFD(f"../../../../away/{SET}")},
        MAC[1]: _focal(9)})
    _img(work / NFC(f"{SET}_aligned") / "0000.jpg")
    proj = Project(work)
    info = proj.list_sets()[0]
    assert (info["available"], info["focal_count"], info["status"]) == (True, 1, "exported")
    core = FocalPointAlignerCore(proj.core_config(NFD(SET), 40, 30))
    assert core.focal_points == {0: (9, 5)}
    core.save_focal_points()
    assert sorted(os.listdir(work / ".fpa" / "sets")) == [NFC(SET)]
    meta = _json(work / ".fpa" / "sets" / NFC(SET) / "focal_points.json")["_meta"]
    assert provenance.resolve_stored({"p_rel": NFD(meta["source_folder_rel"])}, "p", core.state_folder) == away


def test_two_folders_that_differ_only_in_the_spelling_stay_two_sets(tmp_path, pc_disk):
    work = tmp_path / "work"
    for form in (NFC, NFD):
        _folder(work / form(SET), ["a.jpg"])
        _write(work / ".fpa" / "sets" / form(SET) / "focal_points.json", {
            "_meta": {"version": "2.0", "source_folder_rel": f"../../../{form(SET)}"},
            "a.jpg": _focal(1 if form is NFC else 2)})
    proj = Project(work)
    names = [s["name"] for s in proj.sets()]
    assert sorted(names) == sorted([NFC(SET), NFD(SET)])
    for name, x in ((NFC(SET), 1), (NFD(SET), 2)):
        core = FocalPointAlignerCore(proj.core_config(name, 40, 30))
        assert core.input_folder.name == name and core.focal_points == {0: (x, 5)}
    shutil.rmtree(work / ".fpa")            # new ones: each gets data of its own on every computer
    assert len({NFC(s["name"]) for s in Project(work).sets()}) == 2


# ---------------------------------------------------------------- folder tools, zips


def test_fixed_extensions_take_the_pcs_data_along(tmp_path):
    work, png = tmp_path / "work", [NFC(n).replace(".jpg", ".png") for n in K]
    folder = work / NFD(SET)
    _folder(folder, [NFD(png[1])])          # a JPEG called .png
    _sidecar(folder, {png[1]: {"tags": ["x"]}})
    _write(work / ".fpa" / "sets" / NFD(SET) / "focal_points.json", {
        "_meta": {"version": "2.0"}, "order": [png[1]], "arrangements": {"original": [png[1]]}, png[1]: _focal(4)})
    proj = Project(work)
    assert proj.fix_extensions()["renamed"] == 1
    core = FocalPointAlignerCore(proj.core_config(NFD(SET), 40, 30))
    assert [f.name for f in core.image_files] == [MAC[1]] and core.focal_points == {0: (4, 5)}
    assert montage_tags.folder_tags(folder, [MAC[1]])["files"] == {MAC[1]: ["x"]}


@pytest.mark.parametrize("one, two", [(NFC("é.png"), NFD("é.webp")), ("A.png", "a.webp")])
def test_fixed_extensions_do_not_write_one_picture_over_another(tmp_path, one, two):
    a = _img(tmp_path / one, (1, 2, 3))
    b = _img(tmp_path / two, (200, 2, 3))
    batch.fix_media_extensions(tmp_path)
    assert {f.read_bytes() for f in tmp_path.iterdir() if f.suffix == ".jpg"} == {a, b}


def test_merging_folders_spelled_differently_keeps_every_picture(tmp_path):
    a, b = tmp_path / "1" / NFC(SET), tmp_path / "2" / NFD(SET)
    for folder in (a, b):
        _img(folder / "x.jpg")
    report = batch.merge_folders([a, b], tmp_path / "all", use_aligned=False)
    assert report["merged_count"] == 2 and len(list((tmp_path / "all").iterdir())) == 2


def test_a_merge_into_its_own_source_is_not_deleted_with_it(tmp_path):
    src = _folder(tmp_path / NFD(SET), ["a.jpg"])
    if not (tmp_path / NFC(SET)).exists():
        pytest.skip("this disk tells the two folders apart")
    report = batch.merge_folders([src], tmp_path / NFC(SET) / "all", use_aligned=False, delete_sources=True)
    assert not report["deleted"] and (src / "a.jpg").exists()


def test_a_zip_with_two_pictures_that_differ_only_in_the_spelling(tmp_path):
    pics = {PC[1]: _img(tmp_path / "1.jpg", (1, 2, 3)), MAC[1]: _img(tmp_path / "2.jpg", (200, 2, 3))}
    sent = tmp_path / "sent.zip"
    with zipfile.ZipFile(sent, "w") as zf:
        for name, raw in pics.items():
            zf.writestr(f"set/{name}", raw)
        zf.writestr("set/focal_points.json", json.dumps({
            "_meta": {"version": "2.0"}, "order": [MAC[1], PC[1]], PC[1]: _focal(1), MAC[1]: _focal(2)}))
        zf.writestr("set/montage.json", json.dumps({"assets": {PC[1]: {"tags": ["one"]}, MAC[1]: {"tags": ["two"]}}}))
    proj = Project(tmp_path / "work")
    core = FocalPointAlignerCore(proj.core_config(proj.import_archive(sent), 40, 30))
    assert [f.read_bytes() for f in core.image_files] == [pics[MAC[1]], pics[PC[1]]]
    assert [core.focal_points[i][0] for i in range(2)] == [2, 1]
    files = montage_tags.folder_tags(core.input_folder, [f.name for f in core.image_files])["files"]
    assert list(files.values()) == [["two"], ["one"]]


def test_the_phone_gives_such_a_picture_another_name():
    if not shutil.which("node"):
        pytest.skip("needs node")
    script = (f"import {{ uniqueName }} from './web/src/engine/focalJson.js'\n"
              f"console.log(JSON.stringify(uniqueName({json.dumps(MAC[1])}, new Set([{json.dumps(PC[1])}]))))")
    out = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, encoding="utf-8",
                         cwd=Path(aligner_core.__file__).parent)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == MAC[1].replace(".jpg", "_2.jpg")


# ---------------------------------------------------------------- Work in place, stopped on the other computer


def _spell(value, form):
    if isinstance(value, str):
        return form(value)
    if isinstance(value, dict):
        return {form(k): _spell(v, form) for k, v in value.items()}
    return [_spell(v, form) for v in value] if isinstance(value, list) else value


def _to_the_other_computer(folder: Path, form) -> None:
    """Dropbox spells every file name as the other computer does; what is written in the files stays."""
    def below(at):      # not rglob: Python 3.13's goes past exact_names
        for path in at.iterdir():
            yield path
            if path.is_dir():
                yield from below(path)

    for path in sorted(below(folder), key=lambda p: -len(p.parts)):
        if form(path.name) != path.name:
            aside = path.with_name("on its way")
            path.rename(aside)
            aside.rename(path.with_name(form(path.name)))


@pytest.mark.parametrize("stop", range(1, 9))
@pytest.mark.parametrize("here", [NFD, NFC])
def test_a_run_stopped_on_one_computer_is_finished_on_the_other(tmp_path, monkeypatch, here, stop):
    if here is NFC:
        exact_names(monkeypatch, tmp_path)
    there = NFC if here is NFD else NFD
    trash = tmp_path / "Trash"
    trash.mkdir()
    folder = _folder(tmp_path / "set", [there(n) for n in K])
    config = {"input_folder": str(folder), "target_width": 40, "target_height": 30, "export_mode": "in_place"}
    core = FocalPointAlignerCore(config)
    core.focal_points = {0: (20, 20), 1: (50, 30)}
    core.set_hold(3, 30)
    core.save_focal_points()
    montage_tags.edit_tags(folder, [there(n) for n in K], add=["all"])
    montage_tags.edit_tags(folder, [there(K[3])], add=["last"])
    left = [stop]

    def stopping(*args):    # originals to the Trash (1, 2), kept ones aside (3, 4), all into the folder (5-8)
        left[0] -= 1
        if left[0] == 0:
            raise KeyboardInterrupt

    def to_trash(path):
        stopping()
        shutil.move(str(path), str(trash / Path(path).name))
    replace = aligner_core.replace_when_free
    with monkeypatch.context() as m:
        m.setattr(in_place, "computer", lambda: {"name": "Other", "id": "1"})
        m.setattr(aligner_core, "replace_when_free",
                  lambda a, b: (Path(a).suffix == ".jpg" and stopping(), replace(a, b)))
        with pytest.raises(KeyboardInterrupt):
            core.export_in_place(trash=to_trash)
    _to_the_other_computer(folder, here)
    (folder / in_place.FINISH).mkdir()
    monkeypatch.setattr(aligner_core, "move_to_trash", lambda p: shutil.move(str(p), str(trash / Path(p).name)))

    core = FocalPointAlignerCore(config)
    assert [NFC(f.name) for f in core.image_files] == [NFC(f"000{i}_{n}") for i, n in enumerate(K)]
    assert not (folder / ".fpa_in_place").exists() and len(list(trash.iterdir())) == 2
    assert core.hold_of(3) == 30 and [NFC(core.original_name(i)) for i in range(4)] == [NFC(n) for n in K]
    on_disk = sorted(n for n in os.listdir(folder) if n.endswith(".jpg"))
    assert sorted(_assets(folder)) == on_disk, "Montage on this computer finds every entry"
    assert _assets(folder)[core.image_files[3].name] == {"tags": ["all", "last"]}
    assert _json(folder / "focal_points.json")["order"] == [f.name for f in core.image_files]


def test_a_discarded_picture_saved_again_in_the_other_spelling_is_one_entry(tmp_path, monkeypatch):
    """The other computer saved the set once more while the run waited to be finished."""
    folder = _folder(tmp_path / "set", MAC[1:3])
    config = {"input_folder": str(folder), "target_width": 40, "target_height": 30, "export_mode": "in_place"}
    data = {"_meta": {"version": "2.0"}, "order": [PC[1]], "discarded": [PC[2]], PC[2]: _focal(2),
            PC[3]: _focal(3, other_tool=1)}
    _write(folder / "focal_points.json", data)
    core = FocalPointAlignerCore(config)
    core.focal_points = {0: (20, 20)}
    monkeypatch.setattr(aligner_core, "move_to_trash", lambda p: Path(p).unlink())
    finish = core._finish_in_place

    def saved_meanwhile(staging, record, *args):
        now = _json(folder / "focal_points.json")
        _write(folder / "focal_points.json", _spell(now, NFC if MAC[2] in now else NFD))
        return finish(staging, record, *args)
    core._finish_in_place = saved_meanwhile
    core.export_in_place()
    left = [NFC(k) for k in _json(folder / "focal_points.json") if NFC(k) in PC]
    assert left == [PC[3]]


# ---------------------------------------------------------------- found in the second review


def test_a_point_set_by_hand_beats_an_automatic_one(tmp_path):
    """Enter on a picture without a point saves its middle: later or not, that is no reason to drop a real one."""
    folder = _folder(tmp_path / "set", MAC[1:3])
    late = "2026-12-20T10:00:00"
    _write(folder / "focal_points.json", {
        "_meta": {"version": "2.0"},
        PC[1]: _focal(11, auto_center=False), MAC[1]: _focal(40, late, auto_center=True, track="a"),
        MAC[2]: _focal(12), PC[2]: _focal(40, late, auto_center=True)})
    core = _core(folder, tmp_path / "out")
    assert [core.focal_points[i][0] for i in range(2)] == [11, 12] and core.auto_center_flags[0] is False
    core.save_focal_points()
    assert _json(core.json_path)[MAC[1]]["track"] == "a"


def test_two_sets_that_differ_only_in_the_spelling_have_their_own_exports(tmp_path, pc_disk):
    work = tmp_path / "work"
    for form in (NFC, NFD):
        _folder(work / form(SET), ["a.jpg"])
        _write(work / ".fpa" / "sets" / form(SET) / "focal_points.json", {
            "_meta": {"version": "2.0", "source_folder_rel": f"../../../{form(SET)}"}, "a.jpg": _focal(20)})
    _img(work / f"{NFD(SET)}_aligned" / "0000.jpg")
    proj = Project(work)
    assert {s["name"]: s["status"] for s in proj.list_sets()} == {NFC(SET): "in_progress", NFD(SET): "exported"}
    assert proj.output_dir(NFC(SET)).name == f"{NFC(SET)}_aligned"


def test_tags_follow_a_file_whose_old_name_is_anothers_new_one(tmp_path):
    """Work in place, finished on the other computer: the new 0000_ is there when the old one's entry moves."""
    names = [NFD("0000_ü.jpg"), NFD("0001_ü.jpg")]
    folder = _folder(tmp_path, names)
    _sidecar(folder, {NFD("0000_ü.jpg"): {"tags": ["first"]}, NFD("ü.jpg"): {"tags": ["second"]}})
    montage_tags.park_keys(folder, tmp_path / "none", [], {NFC("0000_ü.jpg"): names[1], NFC("ü.jpg"): names[0]})
    montage_tags.unpark_keys(folder)
    assert montage_tags.folder_tags(folder, names)["files"] == {names[0]: ["second"], names[1]: ["first"]}


@pytest.mark.parametrize("other", ["kitchen", "link"])
def test_originals_are_safe_when_their_folder_is_written_another_way(tmp_path, other):
    """In other capitals (one folder on a Mac or Windows disk) or through a link."""
    folder = _folder(tmp_path / "Kitchen", ["0000.jpg", "0001.jpg"])
    if other == "link":
        try:
            (tmp_path / other).symlink_to(folder, target_is_directory=True)
        except OSError:
            pytest.skip("no links here")
    if not (tmp_path / other).exists():
        pytest.skip("this disk tells the two folders apart")
    before = (folder / "0000.jpg").read_bytes()
    core = _core(folder, tmp_path / "out")
    core.focal_points = {0: (20, 20)}
    with pytest.raises(ValueError, match="folder of the originals"):
        core.export_aligned(str(tmp_path / other))
    report = batch.merge_folders([folder], tmp_path / other / "all", use_aligned=False, delete_sources=True)
    assert not report["deleted"] and (folder / "0000.jpg").read_bytes() == before
