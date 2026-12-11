"""0.6.4: format versions of the files other tools also write (td-interop CONTRACTS.md mismatch 4) and
montage.json tags given as one text (mismatch 12). The contract samples themselves: tests/test_contracts.py."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

import file_versions
import tags as montage_tags
from aligner_core import FocalPointAlignerCore
from batch import fix_media_extensions
from project import Project
from tests.test_core_io import _make_images

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = ROOT / "tests" / "contracts"


def _cc():
    import importlib.util
    spec = importlib.util.spec_from_file_location("contract_check", CONTRACTS / "contract_check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _focal_folder(tmp_path, version, extra=None):
    folder = tmp_path / "set"
    _make_images(folder, 3, size=(320, 180))
    data = {"_meta": {"version": version, "written_by": "Other Tool 9.0", "_their_meta": 1},
            "_their_top": {"x": 1},
            "image0000.jpg": {"focal_x": 10, "focal_y": 20, "their_key": "kept"}}
    data.update(extra or {})
    (folder / "focal_points.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    return folder


def _core(folder, tmp_path):
    return FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": 320, "target_height": 180})


def _json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the rule itself

@pytest.mark.parametrize("cid,data", [
    ("fpa.focal", {}), ("fpa.focal", {"_meta": {"version": "2.0"}}), ("fpa.focal", {"_meta": {"version": "2.3"}}),
    ("fpa.focal", {"_meta": {"version": "3.0"}}), ("fpa.focal", {"_meta": {"version": "1"}}),
    ("fpa.focal", {"_meta": {"version": "two"}}), ("fpa.focal", {"_meta": {"version": True}}),
    ("montage.sidecar", {}), ("montage.sidecar", {"_meta": {"version": 0}}),
    ("montage.sidecar", {"_meta": {"version": "0.2"}}), ("montage.sidecar", {"_meta": {"version": 1}}),
    ("montage.sidecar", {"_meta": {"format": "something.else", "version": 0}}), ("montage.sidecar", []),
])
def test_same_rule_as_contract_check(cid, data):
    assert file_versions.check(cid, data)[0] == _cc().version_check(cid, data)[0]


# ---------------------------------------------------------------- focal_points.json

def test_newer_minor_version_is_kept_with_its_keys(tmp_path):
    folder = _focal_folder(tmp_path, "2.3")
    core = _core(folder, tmp_path)
    assert core.write_refused is None and "2.3" in core.version_note
    assert core.session_snapshot()["version_note"]
    core.navigate_to(1)
    core.set_focal_point(30, 40)
    core.save_focal_points()
    data = _json(folder / "focal_points.json")
    assert data["_meta"]["version"] == "2.3", "never written down to 2.0"
    assert data["_meta"]["_their_meta"] == 1 and data["_their_top"] == {"x": 1}
    assert data["image0000.jpg"]["their_key"] == "kept"
    assert data["image0001.jpg"]["focal_x"] == 30


def test_unknown_major_version_is_read_but_never_written(tmp_path):
    folder = _focal_folder(tmp_path, "3.0")
    before = (folder / "focal_points.json").read_bytes()
    core = _core(folder, tmp_path)
    assert core.focal_points[0] == (10, 20), "read as far as it goes"
    assert "3.0" in core.write_refused
    assert core.session_snapshot()["write_refused"] == core.write_refused
    core.navigate_to(1)
    core.set_focal_point(30, 40)
    core.confirm_and_save()
    core.apply_arrange_order([2, 1, 0])
    core.save_focal_points()
    assert (folder / "focal_points.json").read_bytes() == before
    with pytest.raises(RuntimeError, match="not possible"):
        core.export_in_place("landscape", trash=lambda p: None)
    assert (folder / "focal_points.json").read_bytes() == before


def test_unknown_major_written_by_another_program_meanwhile_is_left_alone(tmp_path):
    folder = _focal_folder(tmp_path, "2.0")
    core = _core(folder, tmp_path)
    data = _json(folder / "focal_points.json")
    data["_meta"]["version"] = "3.0"
    (folder / "focal_points.json").write_text(json.dumps(data), encoding="utf-8")
    after_other = (folder / "focal_points.json").read_bytes()
    core.navigate_to(1)
    core.set_focal_point(30, 40)
    core.save_focal_points()
    assert (folder / "focal_points.json").read_bytes() == after_other
    assert core.write_refused and "not saved" in core.external_merge["text"]


def test_fix_extensions_refuses_a_folder_with_an_unknown_major_version(tmp_path):
    folder = _focal_folder(tmp_path, "3.0")
    png = folder / "image0001.png"
    (folder / "image0001.jpg").rename(png)          # JPEG bytes named .png: would be renamed
    report = fix_media_extensions(folder)
    assert "3.0" in report["error"] and not report["renamed"]
    assert png.exists()


def test_working_copy_is_not_refreshed_from_an_unknown_major_source(tmp_path):
    folder = _focal_folder(tmp_path, "2.0")
    proj = Project(tmp_path / "work")
    proj.add_sources([folder])
    proj.list_sets()
    copy = proj.state_dir("set") / "focal_points.json"
    before = copy.read_bytes()
    data = _json(folder / "focal_points.json")
    data["_meta"]["version"] = "3.0"
    data["image0000.jpg"]["focal_x"] = 99
    (folder / "focal_points.json").write_text(json.dumps(data), encoding="utf-8")
    proj.list_sets()
    assert copy.read_bytes() == before


def test_cli_says_so_and_changes_nothing(tmp_path):
    folder = _focal_folder(tmp_path, "3.0")
    before = (folder / "focal_points.json").read_bytes()
    cwd = Path(tempfile.mkdtemp(prefix="fpa-cli-"))
    cli = [sys.executable, str(ROOT / "cli.py")]
    run = lambda *a: subprocess.run(cli + list(a), cwd=cwd, capture_output=True, text=True)  # noqa: E731
    assert run("init", "--input", str(folder), "--json").returncode == 0
    r = run("set-focal", "--index", "1", "--x", "5", "--y", "5", "--json")
    assert r.returncode == 2 and "3.0" in json.loads(r.stdout)["error"]
    assert (folder / "focal_points.json").read_bytes() == before
    assert "3.0" in json.loads(run("status", "--json").stdout)["write_refused"]


# ---------------------------------------------------------------- montage.json

def _sidecar(folder, data):
    (folder / "montage.json").write_text(json.dumps(data), encoding="utf-8")


def test_one_text_tags_are_read_and_written_back_as_lists(tmp_path):
    _sidecar(tmp_path, {"tags": "Golden Hour",
                        "assets": {"a.jpg": {"tags": "Beach", "note": "kept"}, "b.jpg": {"tags": "Dusk"}}})
    info = montage_tags.folder_tags(tmp_path, ["a.jpg", "b.jpg"])
    assert info["available"] is True
    assert info["folder_tags"] == ["golden_hour"]
    assert info["files"] == {"a.jpg": ["beach"], "b.jpg": ["dusk"]}, "one tag, not its letters"
    assert montage_tags.edit_tags(tmp_path, ["a.jpg"], add=["sea"]) == {"a.jpg": ["beach", "sea"]}
    data = _json(tmp_path / "montage.json")
    assert data["tags"] == ["golden_hour"]
    assert data["assets"]["a.jpg"] == {"tags": ["beach", "sea"], "note": "kept"}
    assert data["assets"]["b.jpg"] == {"tags": ["dusk"]}
    assert _cc().validate("montage.sidecar", data, strict=True) == []


def test_sidecar_newer_minor_version_is_kept(tmp_path):
    _sidecar(tmp_path, {"_meta": {"format": "montage.sidecar", "version": "0.2", "their": 1},
                        "_other_tool": {"y": 2}, "assets": {"a.jpg": {"tags": ["x"], "new_key": [1]}}})
    montage_tags.edit_tags(tmp_path, ["a.jpg"], add=["y"])
    data = _json(tmp_path / "montage.json")
    assert data["_meta"]["version"] == "0.2" and data["_meta"]["their"] == 1
    assert data["_other_tool"] == {"y": 2}
    assert data["assets"]["a.jpg"] == {"tags": ["x", "y"], "new_key": [1]}


@pytest.mark.parametrize("meta", [{"format": "montage.sidecar", "version": 1}, {"format": "other.thing"}])
def test_sidecar_of_another_major_version_is_read_only(tmp_path, meta):
    _sidecar(tmp_path, {"_meta": meta, "assets": {"a.jpg": {"tags": ["x"]}}})
    before = (tmp_path / "montage.json").read_bytes()
    info = montage_tags.folder_tags(tmp_path, ["a.jpg"])
    assert info["available"] is False and "read-only" in info["error"]
    assert info["files"] == {"a.jpg": ["x"]}, "its tags are still shown"
    with pytest.raises(montage_tags.SidecarError):
        montage_tags.edit_tags(tmp_path, ["a.jpg"], add=["y"])
    with pytest.raises(montage_tags.SidecarError):
        montage_tags.rename_keys(tmp_path, {"a.jpg": "b.jpg"})
    with pytest.raises(montage_tags.SidecarError):
        montage_tags.check_sidecar(tmp_path)
    assert (tmp_path / "montage.json").read_bytes() == before
