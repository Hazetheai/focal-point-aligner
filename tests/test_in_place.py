"""Work in place: export replaces the media in their own folder, numbered in the chosen order."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from PIL import Image

import aligner_core
import tags as montage_tags
from aligner_core import IN_PLACE_STAGING, FocalPointAlignerCore
from project import Project


def _img(path: Path, color=(200, 40, 40), size=(80, 60)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="JPEG")


@pytest.fixture
def fake_trash(tmp_path, monkeypatch):
    """Trash = a folder in tmp_path, so tests never touch the real Trash."""
    bin_ = tmp_path / "Trash"
    bin_.mkdir()

    def trash(path):
        path = Path(path)
        shutil.move(str(path), str(bin_ / path.name))

    monkeypatch.setattr(aligner_core, "move_to_trash", trash)
    return bin_


@pytest.fixture
def archive(tmp_path):
    folder = tmp_path / "elsewhere" / "archive"
    for i in range(4):
        _img(folder / f"img{i}.jpg", color=(40 * i, 80, 120))
    proj = Project(tmp_path / "work")
    proj.add_sources([folder])
    proj.set_mode("in_place")
    return proj, folder


def _media(folder: Path):
    return sorted(f.name for f in folder.iterdir() if f.is_file() and f.suffix.lower() in (".jpg", ".png"))


def test_mode_is_saved_and_reaches_the_core(archive):
    proj, folder = archive
    assert Project(proj.workdir).mode == "in_place"
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    assert core.export_mode == "in_place"
    assert core.session_snapshot()["export_mode"] == "in_place"
    assert not proj.output_dir("archive").exists(), "in place never makes <set>_aligned"
    info = proj.list_sets()[0]
    assert info["output"] == str(folder)
    with pytest.raises(ValueError):
        proj.set_mode("bogus")


def test_export_in_place_replaces_numbers_and_trashes(archive, fake_trash):
    proj, folder = archive
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    montage_tags.edit_tags(core.sidecar_folder, ["img0.jpg"], add=["sunset"])

    core.navigate_to(0)
    core.set_focal_point(20, 20)
    core.confirm_and_save()
    core.navigate_to(0)
    ok, err = core.duplicate_current()          # img0__dup.jpg (symlink in state/media)
    assert ok, err
    idx2 = [f.name for f in core.image_files].index("img2.jpg")
    core.navigate_to(idx2)
    core.set_focal_point(40, 30, framing="place", place_x=0.5)
    core.confirm_and_save()
    idx1 = [f.name for f in core.image_files].index("img1.jpg")
    core.navigate_to(idx1)
    core.discard_current()
    # Order: img2, img0, img0__dup, img3 (img3 has no focal)
    names = [f.name for f in core.image_files]
    order = [names.index(n) for n in ("img2.jpg", "img0.jpg", "img0__dup.jpg", "img3.jpg")]
    assert core.apply_arrange_order(order)
    img3_bytes = (folder / "img3.jpg").read_bytes()

    report = core.export_in_place("landscape")

    expected = ["0000_img2.png", "0001_img0.jpg", "0002_img0__dup.jpg", "0003_img3.jpg"]
    assert _media(folder) == expected
    assert report["exported"] == 3 and report["kept"] == 1
    assert sorted(p.name for p in fake_trash.iterdir()) == ["img0.jpg", "img1.jpg", "img2.jpg"]
    assert not (folder / IN_PLACE_STAGING).exists()
    # Rendered at the target size; the item without a focal keeps its pixels.
    assert Image.open(folder / "0001_img0.jpg").size == (40, 30)
    assert Image.open(folder / "0000_img2.png").mode == "RGBA"
    assert (folder / "0003_img3.jpg").read_bytes() == img3_bytes
    # The session reloaded on the new names, in order, with focal data reset.
    assert [f.name for f in core.image_files] == expected
    assert core.focal_points == {}
    assert core.in_place_exported
    assert core.original_names["0001_img0.jpg"] == "img0.jpg"
    assert core.discarded == set()
    # Tags follow the file.
    tagged = montage_tags.folder_tags(core.sidecar_folder, expected)["files"]
    assert tagged["0001_img0.jpg"] == ["sunset"]
    assert tagged["0002_img0__dup.jpg"] == ["sunset"], "the duplicate's tags came into the folder"
    assert not (proj.state_dir("archive") / "media" / "montage.json").exists()
    data = json.loads(core.json_path.read_text())
    assert data["order"] == expected
    assert data["arrangements"] == {"original": expected}
    info = proj.list_sets()[0]
    assert info["status"] == "exported" and info["media_count"] == 4


def test_second_export_renumbers_without_stacking(archive, fake_trash):
    proj, folder = archive
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    core.export_in_place("landscape")             # rename only (no focals)
    assert _media(folder) == ["0000_img0.jpg", "0001_img1.jpg", "0002_img2.jpg", "0003_img3.jpg"]
    assert list(fake_trash.iterdir()) == []       # nothing replaced, nothing trashed
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    assert core.apply_arrange_order([3, 2, 1, 0])
    core.navigate_to(0)
    core.set_focal_point(20, 15)
    core.confirm_and_save()
    core.export_in_place("landscape")
    assert _media(folder) == ["0000_img3.jpg", "0001_img2.jpg", "0002_img1.jpg", "0003_img0.jpg"]
    assert [p.name for p in fake_trash.iterdir()] == ["0003_img3.jpg"]   # its name before this export


def test_original_kept_when_it_cannot_be_trashed(archive, monkeypatch):
    proj, folder = archive

    def refuse(path):
        raise OSError("no Trash on this drive")

    monkeypatch.setattr(aligner_core, "move_to_trash", refuse)
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    core.navigate_to(0)
    core.set_focal_point(20, 20)
    core.confirm_and_save()
    report = core.export_in_place("landscape")
    assert report["exported"] == 0 and report["errors"]
    assert Image.open(folder / "0000_img0.jpg").size == (80, 60)   # original pixels, renamed
    assert len(_media(folder)) == 4


def test_unfinished_staging_refuses(archive, fake_trash):
    proj, folder = archive
    _img(folder / IN_PLACE_STAGING / "0000_img0.jpg")
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    with pytest.raises(RuntimeError, match="did not finish"):
        core.export_in_place("landscape")
    assert _media(folder) == ["img0.jpg", "img1.jpg", "img2.jpg", "img3.jpg"]


def test_api_mode_and_export_choice(tmp_path, archive, fake_trash, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as api_app

    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")
    proj, folder = archive
    client = TestClient(api_app.app)
    r = client.post("/workdir/open", json={"path": str(proj.workdir)})
    assert r.json()["mode"] == "in_place"
    r = client.post("/workdir/mode", json={"mode": "copy"})
    assert r.json()["mode"] == "copy"
    r = client.post("/workdir/open-set", json={"name": "archive"})
    assert r.json()["session"]["export_mode"] == "copy"
    r = client.post("/workdir/mode", json={"mode": "in_place"})
    assert api_app._session.export_mode == "in_place"
    client.post("/focal", json={"x": 20, "y": 20, "confirm": True})

    # The export dialog can still choose a copy for this export.
    r = client.post("/export", json={"orientation": "landscape", "mode": "copy"})
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["mode"] == "copy"
    assert list(proj.output_dir("archive").glob("*.jpg"))
    assert _media(folder) == ["img0.jpg", "img1.jpg", "img2.jpg", "img3.jpg"]

    r = client.post("/export", json={"orientation": "landscape"})
    events = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    last = events[-1]
    assert last["mode"] == "in_place" and last["complete"]
    assert [im["filename"] for im in last["session"]["images"]][0] == "0000_img0.jpg"
    assert _media(folder)[0] == "0000_img0.jpg"
    assert client.post("/export", json={"mode": "bogus"}).status_code == 400


def test_duplicate_without_a_focal_gets_its_own_copy(archive, fake_trash):
    """The duplicate is a link to its original, which moves (or goes to the Trash) in the same export."""
    proj, folder = archive
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    core.navigate_to(0)
    assert core.duplicate_current()[0]          # img0__dup.jpg, no focal
    pixels = (folder / "img0.jpg").read_bytes()
    core.navigate_to(0)
    core.set_focal_point(20, 20)                # only the original has one: it is replaced
    core.confirm_and_save()
    report = core.export_in_place("landscape")
    assert report["errors"] == []
    assert _media(folder) == ["0000_img0.jpg", "0001_img0__dup.jpg", "0002_img1.jpg", "0003_img2.jpg", "0004_img3.jpg"]
    assert (folder / "0001_img0__dup.jpg").read_bytes() == pixels
    assert not (folder / IN_PLACE_STAGING).exists()


def test_one_file_that_cannot_be_moved_does_not_stop_the_rest(archive, fake_trash, monkeypatch):
    """img2 is open in another program (Windows): it keeps its name, everything else is finished."""
    proj, folder = archive
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    core.navigate_to(0)
    core.set_focal_point(20, 20)
    core.confirm_and_save()
    core.navigate_to(3)
    core.set_hold(3, 30)                        # kept as it is, with its own setting
    real = aligner_core.replace_when_free

    def locked(src, dest):
        if Path(src).name == "img2.jpg":
            raise PermissionError(13, "in use")
        real(src, dest)

    monkeypatch.setattr(aligner_core, "replace_when_free", locked)
    report = core.export_in_place("landscape")
    assert _media(folder) == ["0000_img0.jpg", "0001_img1.jpg", "0003_img3.jpg", "img2.jpg"]
    assert not (folder / IN_PLACE_STAGING).exists()
    assert [e["filename"] for e in report["errors"]] == ["img2.jpg"]
    assert [f.name for f in core.image_files] == ["0000_img0.jpg", "0001_img1.jpg", "img2.jpg", "0003_img3.jpg"]
    assert core.hold_of(3) == 30
    assert core.focal_points == {}


def test_name_too_long_for_a_number_is_kept(tmp_path, fake_trash):
    folder = tmp_path / "set"
    long = "n" * 248 + ".jpg"
    _img(folder / long)
    _img(folder / "b.jpg")
    core = FocalPointAlignerCore({"input_folder": str(folder), "target_width": 40, "target_height": 30,
                                  "export_mode": "in_place"})
    for i in range(2):
        core.navigate_to(i)
        core.set_focal_point(20, 20)
    core.save_focal_points()
    report = core.export_in_place("landscape")
    assert _media(folder) == ["0000_b.jpg", long]
    assert report["exported"] == 1 and report["errors"][0]["filename"] == long
    assert core.focal_points == {1: (20, 20)}, "still to do: its focal point stays"


def test_stopped_while_rendering_leaves_nothing_behind(archive, fake_trash, monkeypatch):
    """The app was closed while the pictures were rendered: no original was touched, so the next
    export starts again instead of asking to move half of the renders into the folder."""
    proj, folder = archive
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    core.navigate_to(0)
    core.set_focal_point(20, 20)
    core.confirm_and_save()
    staging = folder / IN_PLACE_STAGING
    _img(staging / "0000_img0.jpg")
    (staging / aligner_core.IN_PLACE_RENDERING).write_text("0", encoding="utf-8")   # another run's
    with monkeypatch.context() as m:
        m.setattr(core, "align_single_image", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
        with pytest.raises(KeyboardInterrupt):
            core.export_in_place("landscape")
    assert not staging.exists()
    assert _media(folder) == ["img0.jpg", "img1.jpg", "img2.jpg", "img3.jpg"]
    assert core.export_in_place("landscape")["exported"] == 1
    assert _media(folder)[0] == "0000_img0.jpg"


def test_a_damaged_file_nobody_discarded_is_not_trashed(archive, fake_trash):
    proj, folder = archive
    (folder / "half.jpg").write_bytes(b"cut off")
    core = FocalPointAlignerCore(proj.core_config("archive", 40, 30))
    assert "half.jpg" not in [f.name for f in core.image_files]
    core.save_focal_points()
    FocalPointAlignerCore(proj.core_config("archive", 40, 30)).export_in_place("landscape")
    assert (folder / "half.jpg").read_bytes() == b"cut off"
    assert list(fake_trash.iterdir()) == []


def test_a_missing_files_focal_point_does_not_land_on_a_new_picture(tmp_path, fake_trash):
    """focal_points.json keeps the entries of files that are gone; one can have the name a picture gets."""
    folder = tmp_path / "set"
    _img(folder / "a.jpg")
    (folder / "focal_points.json").write_text(json.dumps({
        "_meta": {"version": "2.0"}, "a.jpg": {"focal_x": 9, "focal_y": 9}, "gone.jpg": {"focal_x": 3, "focal_y": 3},
        "0000_a.jpg": {"focal_x": 70, "focal_y": 50}}))
    core = FocalPointAlignerCore({"input_folder": str(folder), "target_width": 40, "target_height": 30,
                                  "export_mode": "in_place"})
    core.export_in_place()
    assert [f.name for f in core.image_files] == ["0000_a.jpg"] and core.focal_points == {}
    assert json.loads((folder / "focal_points.json").read_text())["gone.jpg"]["focal_x"] == 3
