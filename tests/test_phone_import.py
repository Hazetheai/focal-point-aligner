"""Add from phone: a set sent from the phone app (a stored zip) becomes an in-workdir set."""

from __future__ import annotations

import io
import json
import stat
import zipfile
from pathlib import Path

import pytest
from PIL import Image

import tags as montage_tags
from aligner_core import FocalPointAlignerCore
from project import Project

NAMES = ["IMG_0003.jpg", "IMG_0001.jpg", "IMG_0002.png"]  # phone order (not alphabetical)


def _jpeg(color, size=(80, 60), fmt="JPEG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt)
    return buf.getvalue()


def _photos() -> dict:
    return {
        "IMG_0003.jpg": _jpeg((200, 40, 40)),
        "IMG_0001.jpg": _jpeg((40, 200, 40)),
        "IMG_0002.png": _jpeg((40, 40, 200), fmt="PNG"),
    }


def _focal_json() -> dict:
    data = {
        "_meta": {"version": "2.0", "target_width": 40, "target_height": 30, "made_on": "phone",
                  "default_framing": "fill"},
        "order": NAMES,
        "arrangements": {"original": NAMES, "1": list(reversed(NAMES))},
        "arrangement_active": "1",
        "arrangement_methods": {"1": "manual"},
        "current_idx": 1,
    }
    for i, name in enumerate(NAMES):
        data[name] = {
            "focal_x": 10 + i, "focal_y": 20 + i, "original_width": 80, "original_height": 60,
            "crop_scale": 1.0 + i / 10, "flip_h": i == 1, "flip_v": False,
            "framing": "place" if i == 2 else "fill",
            **({"place_x": 0.25, "place_y": 0.75} if i == 2 else {}),
        }
    return data


def _montage_json() -> dict:
    return {
        "_meta": {"format": "montage.sidecar", "version": 0},
        "tags": ["holiday"],
        "assets": {"IMG_0001.jpg": {"tags": ["beach", "sun"]}},
    }


def _zip(path: Path, files: dict, links: dict | None = None) -> Path:
    """Stored zip of {member: bytes}; ``links`` adds symlink members {member: target}."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as zf:
        for member, data in files.items():
            if member.endswith("/"):
                zf.writestr(zipfile.ZipInfo(member), b"")
            else:
                zf.writestr(member, data)
        for member, target in (links or {}).items():
            info = zipfile.ZipInfo(member)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, target)
    return path


def _phone_zip(path: Path, top="Beach day", tags=True) -> Path:
    files = {f"{top}/": b""}
    files.update({f"{top}/{n}": b for n, b in _photos().items()})
    files[f"{top}/focal_points.json"] = json.dumps(_focal_json()).encode()
    if tags:
        files[f"{top}/montage.json"] = json.dumps(_montage_json()).encode()
    # macOS junk that must be ignored
    files[f"__MACOSX/{top}/._IMG_0001.jpg"] = b"junk"
    files[f"{top}/.DS_Store"] = b"junk"
    return _zip(path, files)


def _tree(root: Path) -> set:
    return {str(p.relative_to(root)) for p in root.rglob("*")}


def test_import_keeps_files_focals_order_and_arrangements(tmp_path):
    zp = _phone_zip(tmp_path / "Downloads" / "Beach day.zip")
    proj = Project(tmp_path / "work")
    report: dict = {}
    name = proj.import_archive(zp, report=report)
    assert name == "Beach day"
    folder = proj.workdir / name
    photos = _photos()
    for n, data in photos.items():
        assert (folder / n).read_bytes() == data  # byte-identical
    assert sorted(p.name for p in folder.iterdir()) == sorted([*photos, "montage.json"])
    assert report["media"] == 3 and report["focal_points"] and report["tags"]
    assert report["skipped"] == []
    # Focal data is the set's state, pointing back at the media folder.
    state = json.loads((proj.state_dir(name) / "focal_points.json").read_text())
    assert state["_meta"]["source_folder"] == str(folder)
    assert not any(p.name.startswith(".fpa-import-") for p in proj.workdir.iterdir())

    info = {s["name"]: s for s in proj.list_sets()}[name]
    assert info["external"] is False
    assert info["media_count"] == 3 and info["focal_count"] == 3
    assert info["status"] == "in_progress"

    core = FocalPointAlignerCore(proj.core_config(name, 2560, 1440))
    assert core.virtual_media
    assert (core.target_width, core.target_height) == (40, 30)
    assert [f.name for f in core.image_files] == NAMES
    snap = core.session_snapshot()
    by_name = {im["filename"] if "filename" in im else im["name"]: im for im in snap["images"]}
    for i, n in enumerate(NAMES):
        fx, fy = core.focal_points[i]
        assert (round(fx), round(fy)) == (10 + i, 20 + i)
        assert by_name[n]["crop_scale"] == pytest.approx(1.0 + i / 10)
    assert by_name["IMG_0001.jpg"]["flip_h"] is True
    assert core.framing[2]["framing"] == "place"
    assert core.framing[2]["place_x"] == pytest.approx(0.25)
    assert snap["arrangements"]["1"] == list(reversed(NAMES))
    assert snap["arrangement_active"] == "1"
    assert snap["arrangement_methods"] == {"1": "manual"}


def test_tags_readable_beside_the_media(tmp_path):
    proj = Project(tmp_path / "work")
    name = proj.import_archive(_phone_zip(tmp_path / "Beach day.zip"))
    folder = proj.workdir / name
    info = montage_tags.folder_tags(folder, NAMES)
    assert info["available"] is True
    assert info["folder_tags"] == ["holiday"]
    assert info["files"]["IMG_0001.jpg"] == ["beach", "sun"]
    # The core finds them too (sidecar folder = media folder).
    core = FocalPointAlignerCore(proj.core_config(name, 40, 30))
    assert Path(core.sidecar_folder) == folder
    assert not (proj.state_dir(name) / "montage.json").exists()


def test_name_clash_gets_suffix(tmp_path):
    proj = Project(tmp_path / "work")
    zp = _phone_zip(tmp_path / "Beach day.zip")
    assert proj.import_archive(zp) == "Beach day"
    assert proj.import_archive(zp) == "Beach day-2"
    # A leftover state dir or export folder also counts as taken.
    (proj.workdir / ".fpa" / "sets" / "Beach day-3").mkdir(parents=True)
    (proj.workdir / "Beach day-4_aligned").mkdir()
    assert proj.import_archive(zp) == "Beach day-5"
    names = [s["name"] for s in proj.list_sets()]
    assert {"Beach day", "Beach day-2", "Beach day-5"} <= set(names)


def test_root_level_files_use_zip_stem(tmp_path):
    files = {n: b for n, b in _photos().items()}
    files["focal_points.json"] = json.dumps(_focal_json()).encode()
    files["notes.txt"] = b"not media"
    zp = _zip(tmp_path / "Market.zip", files)
    proj = Project(tmp_path / "work")
    report: dict = {}
    assert proj.import_archive(zp, report=report) == "Market"
    assert report["skipped"] == ["notes.txt"]
    core = FocalPointAlignerCore(proj.core_config("Market", 40, 30))
    assert [f.name for f in core.image_files] == NAMES


def test_deeper_folders_are_skipped(tmp_path):
    files = {f"Trip/{n}": b for n, b in _photos().items()}
    files["Trip/sub/extra.jpg"] = _jpeg((1, 2, 3))
    proj = Project(tmp_path / "work")
    report: dict = {}
    name = proj.import_archive(_zip(tmp_path / "Trip.zip", files), report=report)
    assert report["skipped"] == ["sub/extra.jpg"]
    assert not (proj.workdir / name / "sub").exists()


@pytest.mark.parametrize("member", ["../evil.jpg", "Set/../../evil.jpg", "/tmp/evil.jpg"])
def test_unsafe_paths_refuse_the_archive(tmp_path, member):
    files = {f"Set/{n}": b for n, b in _photos().items()}
    files[member] = _jpeg((9, 9, 9))
    zp = _zip(tmp_path / "zips" / "Set.zip", files)
    work = tmp_path / "work"
    proj = Project(work)
    before = _tree(tmp_path)
    with pytest.raises(ValueError):
        proj.import_archive(zp)
    assert _tree(tmp_path) == before  # nothing written anywhere
    assert not (tmp_path / "evil.jpg").exists()


def test_symlink_member_refuses_the_archive(tmp_path):
    files = {f"Set/{n}": b for n, b in _photos().items()}
    zp = _zip(tmp_path / "zips" / "Set.zip", files, links={"Set/link.jpg": "/etc/passwd"})
    proj = Project(tmp_path / "work")
    before = _tree(tmp_path)
    with pytest.raises(ValueError, match="link"):
        proj.import_archive(zp)
    assert _tree(tmp_path) == before


def test_no_media_or_bad_zip_leaves_nothing(tmp_path):
    proj = Project(tmp_path / "work")
    zp = _zip(tmp_path / "Empty.zip", {
        "Empty/focal_points.json": json.dumps(_focal_json()).encode(),
        "Empty/readme.txt": b"hi",
    })
    before = _tree(proj.workdir)
    with pytest.raises(ValueError, match="No photos or videos"):
        proj.import_archive(zp)
    bad = tmp_path / "Broken.zip"
    bad.write_bytes(b"not a zip at all")
    with pytest.raises(ValueError, match="not a zip"):
        proj.import_archive(bad)
    with pytest.raises(ValueError):
        proj.import_archive(tmp_path / "missing.zip")
    assert _tree(proj.workdir) == before
    assert proj.list_sets() == []


def test_damaged_member_leaves_nothing(tmp_path):
    zp = _phone_zip(tmp_path / "Beach day.zip", tags=False)
    raw = bytearray(zp.read_bytes())
    # Corrupt the bytes of the last photo stored (CRC check fails while extracting).
    data = _photos()["IMG_0002.png"]
    at = bytes(raw).find(data[100:140])
    raw[at:at + 8] = b"\x00" * 8
    zp.write_bytes(bytes(raw))
    proj = Project(tmp_path / "work")
    before = _tree(proj.workdir)
    with pytest.raises(ValueError, match="Could not import"):
        proj.import_archive(zp)
    assert _tree(proj.workdir) == before


def test_set_name_is_made_safe(tmp_path):
    proj = Project(tmp_path / "work")
    files = {f"photos_aligned/{n}": b for n, b in _photos().items()}
    assert proj.import_archive(_zip(tmp_path / "a.zip", files)) == "photos"
    files = {f".hidden/{n}": b for n, b in _photos().items()}
    assert proj.import_archive(_zip(tmp_path / "b.zip", files)) == "hidden"
    assert {"photos", "hidden"} <= {s["name"] for s in proj.list_sets()}


def test_api_import_archive(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import api.app as api_app

    monkeypatch.setattr(api_app, "PREFS_PATH", tmp_path / "prefs.json")
    client = TestClient(api_app.app)
    r = client.post("/workdir/open", json={"path": str(tmp_path / "work")})
    assert r.status_code == 200, r.text
    zp = _phone_zip(tmp_path / "Downloads" / "Beach day.zip")
    r = client.post("/workdir/import-archive", json={"path": str(zp)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["name"] == "Beach day" and body["added"] == ["Beach day"]
    assert body["media"] == 3 and body["focal_points"] is True and body["tags"] is True
    assert [s["name"] for s in body["sets"]] == ["Beach day"]
    assert body["sets"][0]["focal_count"] == 3
    r = client.post("/workdir/open-set", json={"name": "Beach day"})
    assert r.status_code == 200, r.text
    session = r.json()["session"]
    assert session["arrangement_active"] == "1"
    r = client.get("/tags")
    assert r.json()["files"]["IMG_0001.jpg"] == ["beach", "sun"]

    bad = tmp_path / "Broken.zip"
    bad.write_bytes(b"nope")
    r = client.post("/workdir/import-archive", json={"path": str(bad)})
    assert r.status_code == 400
    assert "not a zip" in r.json()["detail"]
