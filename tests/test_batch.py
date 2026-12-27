"""Tests for batch.py - UI-free batch pipeline logic."""
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from batch import (
    BatchManager, IMAGE_EXTENSIONS, merge_folders, move_aligned_outputs,
)


def _img(p: Path, name="0001.jpg"):
    p.mkdir(parents=True, exist_ok=True)
    (p / name).write_bytes(b"xx")


def _make_root(tmp_path):
    root = tmp_path / "photos"
    root.mkdir()
    _img(root / "beach")
    _img(root / "city")
    _img(root / "forest")
    # Output folder that will count as "done"
    _img(root / "city_aligned", "0000.jpg")
    # Things that must be ignored
    (root / "discarded").mkdir()
    (root / "city" / "stray").mkdir()
    (root / "beach_extra.txt").write_text("not image")
    return root


def test_discovery_skips_outputs_and_junk(tmp_path):
    root = _make_root(tmp_path)
    found = BatchManager(root).discover_subfolders()
    names = sorted(p.name for p in found)
    assert names == ["beach", "city", "forest"]


def test_is_done_only_when_aligned_output_has_images(tmp_path):
    root = _make_root(tmp_path)
    bm = BatchManager(root)
    assert not bm.is_done(root / "beach")
    assert not bm.is_done(root / "forest")
    assert bm.is_done(root / "city")


def test_empty_aligned_output_is_not_done(tmp_path):
    root = tmp_path / "r"
    root.mkdir()
    _img(root / "a")
    (root / "a_aligned").mkdir()
    assert not BatchManager(root).is_done(root / "a")


def test_build_queue_marks_done(tmp_path):
    root = _make_root(tmp_path)
    q = BatchManager(root).build_queue()
    by_name = {item["name"]: item for item in q}
    assert by_name["city"]["done"] is True
    assert by_name["beach"]["done"] is False


def test_next_pending_skips_done(tmp_path):
    root = _make_root(tmp_path)
    nxt = BatchManager(root).next_pending()
    assert nxt is not None
    assert nxt.name in ("beach", "forest")


def test_loose_images_in_root_are_an_implicit_batch(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    _img(root, "loose1.jpg")
    _img(root / "sub")
    bm = BatchManager(root)
    names = sorted(p.name for p in bm.discover_subfolders())
    assert "sub" in names
    assert bm.aligned_output_for(root) == root.parent / "root_aligned"


def test_merge_prefixes_and_copies_all(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    _img(root / "fuji", "img_0042.jpg")
    _img(root / "nikon", "img_0007.jpg")
    dest = tmp_path / "merged"
    report = merge_folders([root / "fuji", root / "nikon"], dest, use_aligned=False)
    files = sorted(p.name for p in dest.iterdir())
    assert files == ["fuji_img_0042.jpg", "nikon_img_0007.jpg"]
    assert report["merged_count"] == 2
    assert report["skipped"] == 0


def test_merge_uses_aligned_output_when_flagged(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    folder = root / "set_a"
    _img(folder / "originals", "raw1.jpg")
    _img(root / "set_a_aligned", "0000.jpg")
    dest = tmp_path / "merged"
    report = merge_folders([folder], dest, use_aligned=True)
    files = sorted(p.name for p in dest.iterdir())
    assert files == ["set_a_0000.jpg"]          # aligned image, not originals
    assert report["warnings"] == []


def test_merge_uses_raw_when_no_aligned_output(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    folder = root / "set_b"
    _img(folder, "raw1.jpg")
    dest = tmp_path / "merged"
    report = merge_folders([folder], dest, use_aligned=True)
    assert [p.name for p in dest.iterdir()] == ["set_b_raw1.jpg"]


def test_merge_dedupes_name_collisions(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    a = root / "a"
    b = root / "b"
    _img(a, "img.jpg")
    _img(b, "img.jpg")
    dest = tmp_path / "merged"
    merge_folders([a, b], dest, use_aligned=False)
    files = sorted(p.name for p in dest.iterdir())
    assert files == ["a_img.jpg", "b_img.jpg"]  # prefixes make them unique


def test_move_aligned_outputs(tmp_path):
    root = tmp_path / "photos"
    root.mkdir()
    _img(root / "a_aligned", "0000.jpg")
    _img(root / "b_aligned", "0001.jpg")
    _img(root / "plain")            # untouched raw folder
    report = move_aligned_outputs(root)
    dest = tmp_path / "photos_aligned"
    assert report["dest"] == str(dest)
    assert (dest / "a_aligned" / "0000.jpg").exists()
    assert (dest / "b_aligned" / "0001.jpg").exists()
    assert not (root / "a_aligned").exists()
    assert (root / "plain").exists()


def test_move_aligned_destination_name(tmp_path):
    root = tmp_path / "whatever"
    root.mkdir()
    _img(root / "c_aligned", "0000.jpg")
    report = move_aligned_outputs(root)
    assert tmp_path.joinpath("whatever_aligned").is_dir()
    assert set(report["moved"]) == {str(tmp_path / "whatever_aligned" / "c_aligned")}


def test_discover_all_includes_aligned_folders(tmp_path):
    root = _make_root(tmp_path)
    found = BatchManager(root).discover_all_folders()
    names = sorted(p.name for p in found)
    assert "city_aligned" in names
    assert names == ["beach", "city", "city_aligned", "forest"]


def test_discover_all_excludes_discarded_and_preview(tmp_path):
    root = _make_root(tmp_path)
    _img(root / "preview_cache_preview_landscape")
    found = BatchManager(root).discover_all_folders()
    names = sorted(p.name for p in found)
    assert "discarded" not in names
    assert "preview_cache_preview_landscape" not in names


def test_aligned_folder_in_queue_is_done(tmp_path):
    root = _make_root(tmp_path)
    q = BatchManager(root).build_queue()
    by_name = {item["name"]: item for item in q}
    assert by_name["city_aligned"]["done"] is True


def test_discover_subfolders_still_skips_aligned(tmp_path):
    root = _make_root(tmp_path)
    found = BatchManager(root).discover_subfolders()
    assert sorted(p.name for p in found) == ["beach", "city", "forest"]


def test_folder_is_aligned(tmp_path):
    from batch import folder_is_aligned
    root = _make_root(tmp_path)
    assert folder_is_aligned(root / "city_aligned") is True
    assert folder_is_aligned(root / "city") is True
    assert folder_is_aligned(root / "beach") is False


def test_folder_is_aligned_respects_use_aligned(tmp_path):
    from batch import folder_is_aligned
    root = _make_root(tmp_path)
    # An '*_aligned' folder itself is aligned regardless of the checkbox.
    assert folder_is_aligned(root / "city_aligned", use_aligned=False) is True
    # A raw folder only counts as aligned when use_aligned is on.
    assert folder_is_aligned(root / "city", use_aligned=True) is True
    assert folder_is_aligned(root / "city", use_aligned=False) is False
    assert folder_is_aligned(root / "beach", use_aligned=True) is False


def test_discover_all_includes_folder_with_only_aligned_images(tmp_path):
    root = tmp_path / "photos"
    root.mkdir()
    (root / "gone").mkdir()                    # raw folder with no images left
    _img(root / "gone_aligned")                # but its aligned output has images
    found = BatchManager(root).discover_all_folders()
    assert sorted(p.name for p in found) == ["gone", "gone_aligned"]


def test_build_queue_aligned_folder_output_is_itself(tmp_path):
    root = _make_root(tmp_path)
    q = BatchManager(root).build_queue()
    by_name = {item["name"]: item for item in q}
    assert by_name["city_aligned"]["output"] == str(root / "city_aligned")


def test_merge_delete_sources_when_requested(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    a = root / "a"
    b = root / "b"
    _img(a)
    _img(b)
    dest = tmp_path / "merged"
    report = merge_folders([a, b], dest, use_aligned=False, delete_sources=True)
    files = sorted(p.name for p in dest.iterdir())
    assert files == ["a_0001.jpg", "b_0001.jpg"]
    assert not a.exists() and not b.exists()
    assert sorted(report["deleted"]) == sorted([str(a), str(b)])


def test_merge_delete_keeps_failed_sources(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    ok = root / "ok"
    bad = root / "bad.jpg"                       # a file, not a folder -> read error
    _img(ok)
    bad.write_bytes(b"not a folder")
    dest = tmp_path / "merged"
    report = merge_folders([ok, bad], dest, use_aligned=False, delete_sources=True)
    files = sorted(p.name for p in dest.iterdir())
    assert files == ["ok_0001.jpg"]
    assert not ok.exists()
    assert bad.exists()
    assert report["deleted"] == [str(ok)]
    assert report["skipped"] == 1


def test_merge_all_failed_does_not_create_dest(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    not_a_dir = root / "broken.jpg"              # a file -> read error
    not_a_dir.write_bytes(b"not a folder")
    dest = tmp_path / "merged"
    report = merge_folders([not_a_dir], dest, use_aligned=False, delete_sources=True)
    assert report["merged_count"] == 0
    assert not dest.exists()
    assert not_a_dir.exists()
    assert report["deleted"] == []


def test_merge_delete_never_nukes_dest_inside_source(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    _img(root)
    dest = root / "merged"                       # output nested inside the source
    report = merge_folders([root], dest, use_aligned=False, delete_sources=True)
    files = sorted(p.name for p in dest.iterdir())
    assert files == ["root_0001.jpg"]
    assert root.exists()                         # source kept; dest survived
    assert report["deleted"] == []
    assert any("merged output lies inside it" in w for w in report["warnings"])

def test_merge_keeps_every_file_of_folders_with_the_same_name(tmp_path):
    """Three cameras, each with a DCIM/001.jpg: the third replaced the second (and with
    delete_sources its original was gone too)."""
    folders = [tmp_path / card / "DCIM" for card in ("a", "b", "c", "d")]
    for i, folder in enumerate(folders):
        _img(folder, "001.jpg" if i % 2 else "001.JPG")
        (folder / ("001.jpg" if i % 2 else "001.JPG")).write_bytes(bytes([i]))
    dest = tmp_path / "merged"
    report = merge_folders(folders, dest, use_aligned=False, delete_sources=True)
    assert report["merged_count"] == 4
    assert sorted(p.read_bytes() for p in dest.iterdir()) == [bytes([i]) for i in range(4)]


def test_a_second_merge_into_the_same_folder_replaces_nothing(tmp_path):
    """Two cards with the same folder name, merged one after the other with their sources deleted: the first
    card's pictures were replaced, and they were nowhere else."""
    for card, text in (("one", b"first"), ("two", b"second")):
        folder = tmp_path / card / "DCIM"
        folder.mkdir(parents=True)
        (folder / "001.jpg").write_bytes(text)
        merge_folders([folder], tmp_path / "all", use_aligned=False, delete_sources=True)
        assert not folder.exists()
    assert sorted(f.read_bytes() for f in (tmp_path / "all").iterdir()) == [b"first", b"second"]


def test_a_merge_that_was_stopped_can_be_run_again(tmp_path, monkeypatch):
    """No picture twice, and no half copied one left."""
    src = tmp_path / "DCIM"
    src.mkdir()
    for i in range(3):
        (src / f"{i}.jpg").write_bytes(bytes([i]) * 9)
    real = shutil.copy2

    def stopped(a, b):
        if Path(a).name == "1.jpg":
            Path(b).write_bytes(b"half")
            raise KeyboardInterrupt
        return real(a, b)

    with monkeypatch.context() as m:
        m.setattr(shutil, "copy2", stopped)
        with pytest.raises(KeyboardInterrupt):
            merge_folders([src], tmp_path / "all", use_aligned=False, delete_sources=True)
    merge_folders([src], tmp_path / "all", use_aligned=False, delete_sources=True)
    assert {f.name: f.read_bytes() for f in (tmp_path / "all").iterdir()} == {
        f"DCIM_{i}.jpg": bytes([i]) * 9 for i in range(3)}
