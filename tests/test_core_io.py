"""Core I/O: header-only dims, filename-keyed cache, confirm does not write full-res."""

import json
import os
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image, ImageCms

import aligner_core
from aligner_core import FocalPointAlignerCore, probe_image_meta, probe_image_size


def _make_images(img_dir, count=4, size=(1920, 1080)):
    img_dir.mkdir(parents=True, exist_ok=True)
    w, h = size
    for i in range(count):
        img = np.zeros((h, w, 3), dtype=np.uint8)
        img[:, :] = (i * 40, 80, 160)
        cv2.imwrite(str(img_dir / f"image{i:04d}.jpg"), img)


def _make_core(tmp_path, count=4):
    img_dir = tmp_path / "test_images"
    _make_images(img_dir, count)
    return FocalPointAlignerCore({
        "input_folder": str(img_dir),
        "output_folder": str(tmp_path / "output"),
        "target_width": 640,
        "target_height": 360,
    })


def test_probe_image_size_reads_headers(tmp_path):
    img_dir = tmp_path / "imgs"
    _make_images(img_dir, 1, size=(800, 600))
    assert probe_image_size(img_dir / "image0000.jpg") == (800, 600)


def test_probe_image_meta_includes_dpi_and_pixels(tmp_path):
    from PIL import Image as PILImage

    path = tmp_path / "dpi.jpg"
    im = PILImage.new("RGB", (640, 480), (10, 20, 30))
    im.save(path, format="JPEG", dpi=(300, 300), quality=90)
    meta = probe_image_meta(path)
    assert meta["width"] == 640
    assert meta["height"] == 480
    assert meta["bytes"] > 0
    assert meta["dpi"] is not None
    assert abs(meta["dpi"][0] - 300) < 1
    assert meta["format"] in ("jpeg", "jpg")


def test_exif_orientation_matches_displayed_size(tmp_path):
    from PIL import Image as PILImage

    from aligner_core import load_image_safely

    path = tmp_path / "rotated.jpg"
    im = PILImage.new("RGB", (40, 20), (0, 255, 0))
    im.putpixel((0, 0), (255, 0, 0))
    exif = im.getexif()
    exif[0x0112] = 6  # 90° CW
    im.save(path, exif=exif)
    assert probe_image_size(path) == (20, 40)
    img, _ = load_image_safely(path)
    assert img.shape[1] == 20 and img.shape[0] == 40


def test_init_stores_dimensions_without_preview_folders(tmp_path):
    core = _make_core(tmp_path)
    assert core.image_dimensions[0] == (1920, 1080)
    assert not (tmp_path / "test_images_preview_landscape").exists()
    assert (tmp_path / "test_images").exists()


def test_confirm_and_save_does_not_write_full_res_output(tmp_path):
    core = _make_core(tmp_path)
    core.set_focal_point(100, 80)
    idx_before = core.current_idx
    assert core.confirm_and_save() is True
    # No {idx:04d}.jpg dumped into the output folder as a side effect of save.
    leftovers = list((tmp_path / "output").glob("*.jpg"))
    assert leftovers == [], leftovers
    assert core.current_idx == idx_before + 1


def test_ensure_preview_does_not_persist_unset_focal(tmp_path):
    core = _make_core(tmp_path)
    assert 0 not in core.focal_points
    assert core.ensure_preview_for_current("landscape") is True
    assert 0 not in core.focal_points
    assert not core.auto_center_flags.get(0)
    assert core.preview_path(core.image_files[0], "landscape").exists()


def test_thumb_and_preview_keyed_by_filename(tmp_path):
    core = _make_core(tmp_path)
    core.focal_points[0] = (960.0, 540.0)
    thumb = core.ensure_thumbnail(0)
    assert thumb is not None and thumb.exists()
    assert thumb.name.startswith("image0000.jpg_")
    assert ".fpa_cache" in str(thumb)

    assert core.ensure_preview_for_current("landscape") is True
    preview = core.preview_path(core.image_files[0], "landscape")
    assert preview.exists()
    assert preview.name.startswith("image0000.jpg_") and "_landscape_" in preview.name


def test_load_image_safely_scales_10bit_uint16(tmp_path):
    """10-bit data in uint16 must become normal 8-bit BGR, not near-white JPEG."""
    from aligner_core import load_image_safely, render_aligned

    path = tmp_path / "tenbit.png"
    # Synthetic 10-bit image: mid gray + a bright patch
    img16 = np.full((120, 160, 3), 400, dtype=np.uint16)
    img16[40:80, 50:110] = 900
    cv2.imwrite(str(path), img16)
    loaded, method = load_image_safely(path)
    assert method == "opencv"
    assert loaded is not None
    assert loaded.dtype == np.uint8
    assert loaded.shape == (120, 160, 3)
    assert 60 < loaded.mean() < 200
    aligned, _ = render_aligned(loaded, (80, 60), 320, 180)
    assert aligned.dtype == np.uint8
    assert aligned.mean() < 240


def test_reorder_does_not_wipe_filename_previews(tmp_path):
    core = _make_core(tmp_path)
    core.focal_points[0] = (960.0, 540.0)
    core.ensure_preview_for_current("landscape")
    preview = core.preview_path(core.image_files[0], "landscape")
    assert preview.exists()

    assert core.apply_arrange_order([1, 0, 2, 3]) is True
    # Same file still has its preview; cache was not wiped.
    moved = next(f for f in core.image_files if f.name == "image0000.jpg")
    assert core.preview_path(moved, "landscape").exists()


def test_discard_preserves_remaining_order(tmp_path):
    core = _make_core(tmp_path)
    assert core.apply_arrange_order([3, 2, 1, 0]) is True
    core.current_idx = 1  # image0002 after arrange
    core.discard_current()
    names = [f.name for f in core.image_files]
    assert names == ["image0003.jpg", "image0001.jpg", "image0000.jpg"]


def test_pictures_are_written_without_opencvs_file_access(tmp_path, monkeypatch):
    """OpenCV cannot open names with an umlaut on Windows and only answers False / None: the preview
    was missing and the export counted as done with no file written."""
    img_dir = tmp_path / "Käfer"
    img_dir.mkdir()
    _make_images(tmp_path / "src", 1, size=(320, 180))
    (tmp_path / "src" / "image0000.jpg").rename(img_dir / "Grüße.jpg")
    monkeypatch.setattr(cv2, "imwrite", lambda *a, **k: False)
    monkeypatch.setattr(cv2, "imread", lambda *a, **k: None)
    core = FocalPointAlignerCore({"input_folder": str(img_dir), "output_folder": str(tmp_path / "Ausgänge"),
                                  "target_width": 160, "target_height": 90})
    core.set_focal_point(100, 80)
    assert core.ensure_preview_for_current("landscape")
    assert core.preview_path(core.image_files[0]).is_file()
    assert core.export_aligned(core.output_folder) == 1
    assert (core.output_folder / "0000.jpg").is_file()


def test_export_reports_a_picture_it_cannot_read_or_write(tmp_path, monkeypatch):
    """It used to export a grey picture and count it as done."""
    core = _make_core(tmp_path, 3)
    core.focal_points = {i: (100, 100) for i in range(3)}
    core.image_files[1].write_bytes(b"cut off by a failed copy")
    real = Path.write_bytes

    def disk_full(self, data):
        if core.output_folder in self.parents and disk_full.on:
            raise OSError(28, "No space left on device")
        return real(self, data)

    events = []
    disk_full.on = False
    monkeypatch.setattr(Path, "write_bytes", disk_full)
    n = core.export_aligned(core.output_folder, progress_callback=lambda *a, error=None: events.append((a[2], error)))
    assert n == 2
    assert [name for name, error in events if error] == ["image0001.jpg"]
    assert sorted(p.name for p in core.output_folder.glob("*.jpg")) == ["0000.jpg", "0002.jpg"]
    before = {p.name: p.read_bytes() for p in core.output_folder.iterdir() if p.is_file()}
    disk_full.on = True
    with pytest.raises(RuntimeError, match="disk is full"):
        core.export_aligned(core.output_folder)
    assert {p.name: p.read_bytes() for p in core.output_folder.iterdir() if p.is_file()} == before


def test_a_file_that_cannot_be_read_now_stays_where_it_is(tmp_path, monkeypatch):
    """Online-only while offline, locked, or a clip without ffmpeg: not damaged, so never moved."""
    img_dir = tmp_path / "photos"
    _make_images(img_dir, 3)
    core = _make_core_at(img_dir, tmp_path)
    core.focal_points = {i: (100 + i, 50) for i in range(3)}
    core.save_focal_points()
    (img_dir / "clip.mov").write_bytes(b"HAP without ffmpeg")
    (img_dir / "broken.jpg").write_bytes(b"really damaged")
    real_open, blocked = open, img_dir / "image0001.jpg"

    def offline(path, *a, **k):
        if str(path) == str(blocked):
            raise TimeoutError(60, "Operation timed out")
        return real_open(path, *a, **k)

    with monkeypatch.context() as m:
        m.setattr("builtins.open", offline)
        m.setattr(aligner_core, "probe_media_meta",
                  lambda p, real=aligner_core.probe_media_meta: None if Path(p) == blocked else real(p))
        m.setattr(aligner_core, "ffmpeg_available", lambda: False)
        core = _make_core_at(img_dir, tmp_path)
        assert [f.name for f in core.image_files] == ["image0000.jpg", "image0002.jpg"]
        core.save_focal_points()
    assert blocked.is_file() and (img_dir / "clip.mov").is_file()
    assert [p.name for p in (img_dir / "discarded" / "invalid").iterdir()] == ["broken.jpg"]
    (img_dir / "clip.mov").unlink()
    core = _make_core_at(img_dir, tmp_path)
    assert core.focal_points == {i: (100 + i, 50) for i in range(3)}


def _make_core_at(img_dir, tmp_path, **config):
    return FocalPointAlignerCore({"input_folder": str(img_dir), "output_folder": str(tmp_path / "out"),
                                  "target_width": 640, "target_height": 360, **config})


def _colour(path):
    b, g, r = cv2.imread(str(path))[10, 10]
    return "red" if r > 150 and b < 100 else "blue" if b > 150 and r < 100 else (r, g, b)


def test_a_cached_picture_in_use_stops_nothing(tmp_path, monkeypatch):
    """Windows refuses to delete a thumbnail the page is loading. A discard stopped there halfway: an error, the
    picture still in the list, and gone from it at the next start. An export that was done showed an error."""
    core = _make_core(tmp_path, count=3)
    core.navigate_to(1)
    name = core.image_files[1].name
    thumb = core.ensure_thumbnail(1)
    assert core.ensure_preview(1)
    real = os.unlink

    def unlink(path, *args, **kwargs):
        if str(path).endswith(".jpg"):
            raise PermissionError(13, "in use")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", unlink)
    core.discard_current()
    assert name not in [f.name for f in core.image_files] and core.total_images == 2
    saved = json.loads(core.json_path.read_text(encoding="utf-8"))
    assert saved["discarded"] == [name] and name not in saved["order"]
    core.cleanup_preview_folders()
    assert Path(thumb).is_file()
    monkeypatch.undo()
    core.cleanup_preview_folders()
    assert not core.cache_root.exists()


def test_same_name_with_another_ending_is_another_picture(tmp_path):
    """photo.jpg and photo.png (or clip.mov beside clip.mp4) showed each other's thumb and preview."""
    img_dir = tmp_path / "set"
    img_dir.mkdir()
    cv2.imwrite(str(img_dir / "photo.jpg"), np.full((90, 160, 3), (0, 0, 255), np.uint8))
    cv2.imwrite(str(img_dir / "photo.png"), np.full((90, 160, 3), (255, 0, 0), np.uint8))
    core = _make_core_at(img_dir, tmp_path)
    assert [_colour(core.ensure_thumbnail(i)) for i in range(2)] == ["red", "blue"]
    assert core.ensure_preview(0) and core.ensure_preview(1)
    assert [_colour(core.preview_path(f)) for f in core.image_files] == ["red", "blue"]
    assert core.frame_cache_path("clip.mov", 3) != core.frame_cache_path("clip.mp4", 3)
    # A picture replaced by a newer version is drawn again; a very long name works too.
    cv2.imwrite(str(img_dir / "photo.jpg"), np.full((180, 320, 3), (255, 0, 0), np.uint8))
    assert _colour(core.ensure_thumbnail(0)) == "blue"
    # (as long as the system takes it: Windows counts the whole path, up to 259 characters)
    longest = 259 - len(str(img_dir / ".png")) if os.name == "nt" else 240
    (img_dir / "photo.png").rename(img_dir / ("n" * min(longest, 240) + ".png"))
    core = _make_core_at(img_dir, tmp_path)
    assert core.ensure_preview(0) and core.preview_path(core.image_files[0]).is_file()


def test_a_preview_made_before_an_edit_is_never_shown(tmp_path):
    """In the other orientation, or when another program moved the focal point while the set was closed."""
    img_dir = tmp_path / "set"
    img_dir.mkdir()
    half = np.zeros((400, 1600, 3), np.uint8)
    half[:, :800], half[:, 800:] = (0, 0, 255), (255, 0, 0)
    cv2.imwrite(str(img_dir / "a.png"), half)

    def make():
        return FocalPointAlignerCore({"input_folder": str(img_dir), "output_folder": str(tmp_path / "out"),
                                      "target_width": 200, "target_height": 100})

    def shown(core, orientation):
        assert core.ensure_preview(0, orientation)
        return _colour(core.preview_path(core.image_files[0], orientation))

    core = make()
    core.focal_points[0] = (200.0, 200.0)
    core.save_focal_points()
    assert (shown(core, "landscape"), shown(core, "portrait")) == ("red", "red")
    core.focal_points[0] = (1400.0, 200.0)
    core.preview_dirty.add(0)
    assert (shown(core, "landscape"), shown(core, "portrait")) == ("blue", "blue")
    core.save_focal_points()
    data = json.loads(core.json_path.read_text())
    data["a.png"]["focal_x"] = 200.0
    core.json_path.write_text(json.dumps(data))
    core = make()
    assert (shown(core, "landscape"), shown(core, "portrait")) == ("red", "red")
    assert len(list(core.preview_cache_folder.iterdir())) == 2, "the old ones are removed"


def test_drawing_a_preview_does_not_move_the_selection(tmp_path, monkeypatch):
    """Arrange asks for many previews at once; a discard or save meanwhile used to act on the picture
    being drawn, and a drag meanwhile drew it with its neighbour's settings."""
    img_dir = tmp_path / "set"
    img_dir.mkdir()
    half = np.zeros((90, 320, 3), np.uint8)
    half[:, :160], half[:, 160:] = (0, 0, 255), (255, 0, 0)
    for i in range(3):
        cv2.imwrite(str(img_dir / f"{i}.png"), half)
    core = FocalPointAlignerCore({"input_folder": str(img_dir), "output_folder": str(tmp_path / "out"),
                                  "target_width": 40, "target_height": 30})
    core.focal_points = {i: (60.0, 45.0) for i in range(3)}
    core.flip_h[2] = True
    core.focal_points[2] = (60.0, 45.0)
    seen = []
    real = aligner_core.load_image_safely

    def slow(path):
        seen.append(core.current_idx)
        if len(seen) == 1:
            core.apply_arrange_order([2, 1, 0])    # dragged while 0.png is loading
        return real(path)

    monkeypatch.setattr(aligner_core, "load_image_safely", slow)
    core.crop_scales = {0: 1.0, 2: 0.5}
    first = core.image_files[0]
    core.navigate_to(1)
    want = core.preview_path(first)
    assert core.ensure_preview(0)
    assert seen == [1] and core.current_idx == 1
    assert core.preview_path(first) == want and want.is_file()
    drawn = want.read_bytes()
    want.unlink()
    assert core.ensure_preview(2) and want.read_bytes() == drawn


def _other_profile():
    """The sRGB profile with red and green swapped, under another name: stands in for Display P3."""
    icc = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    tags = {bytes(icc[i:i + 4]): i for i in range(132, 132 + 12 * int.from_bytes(icc[128:132], "big"), 12)}
    r, g = tags[b"rXYZ"], tags[b"gXYZ"]
    icc[r + 4:r + 12], icc[g + 4:g + 12] = icc[g + 4:g + 12], icc[r + 4:r + 12]
    return bytes(icc).replace("sRGB".encode("utf-16-be"), "wide".encode("utf-16-be"))


def test_colour_profile_of_a_photo_is_used(tmp_path):
    """iPhone photos are Display P3: Original and Preview showed them right, the export was duller."""
    path = tmp_path / "set" / "photo.png"
    path.parent.mkdir()
    exif = Image.Exif()
    exif[0x0112] = 6
    im = Image.new("RGB", (80, 60), (250, 0, 0))
    im.save(path, icc_profile=_other_profile(), exif=exif)
    img, _ = aligner_core.load_image_safely(path)
    assert img.shape == (80, 60, 3)
    assert abs(img[10, 10].astype(int) - (0, 250, 0)).max() <= 2
    core = _make_core_at(path.parent, tmp_path)
    core.focal_points[0] = (30, 40)
    core.export_aligned(core.output_folder)
    b, g, r = cv2.imread(str(core.output_folder / "0000.jpg"))[50, 50]
    assert g > 240 and r < 10 and b < 10
    # sRGB, no profile or a damaged one: the pixels as they are.
    for icc in (ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes(), None, b"damaged"):
        im.save(path, icc_profile=icc)
        assert tuple(aligner_core.load_image_safely(path)[0][10, 10]) == (0, 0, 250)


def test_export_removes_only_its_own_files(tmp_path):
    """./focalpoint export --output <folder>: pictures there named like 20240512.jpg were deleted,
    and exporting into the set's own folder deleted its originals."""
    imgs = tmp_path / "set"
    imgs.mkdir()
    for i in range(3):
        cv2.imwrite(str(imgs / f"{i:04d}.jpg"), np.full((40, 60, 3), 80, np.uint8))
    core = FocalPointAlignerCore({"input_folder": str(imgs), "output_folder": str(tmp_path / "out"),
                                  "target_width": 30, "target_height": 20})
    core.focal_points = {i: (20, 20) for i in range(3)}
    mine = tmp_path / "mine"
    mine.mkdir()
    for name in ("20240512.jpg", "0007.jpg"):
        (mine / name).write_bytes(b"own")
    assert core.export_aligned(mine) == 3
    del core.focal_points[2]
    assert core.export_aligned(mine) == 2      # its own 0002.jpg goes, the others stay
    assert sorted(p.name for p in mine.iterdir()) == [
        "0000.jpg", "0001.jpg", "0007.jpg", "20240512.jpg", "fpa_export.json"]
    with pytest.raises(ValueError, match="originals"):
        core.export_aligned(imgs)
    assert len(list(imgs.glob("*.jpg"))) == 3


def test_an_old_export_that_cannot_be_removed_does_not_replace_the_new_one(tmp_path, monkeypatch):
    """Fill, then Place, while Montage has 0000.jpg open on Windows: the record named the old file and the
    new 0000.png was removed as left over."""
    imgs = tmp_path / "set"
    _make_images(imgs, 1, size=(640, 360))
    core = FocalPointAlignerCore({"input_folder": str(imgs), "output_folder": str(tmp_path / "out"),
                                  "target_width": 160, "target_height": 90})
    core.set_focal_point(320, 180)
    assert core.export_aligned(core.output_folder) == 1
    core.set_focal_point(320, 180, framing="place", place_x=0.5)
    real = Path.unlink

    def unlink(self, *a, **k):
        if self.name == "0000.jpg":
            raise PermissionError(13, "in use")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", unlink)
    monkeypatch.setattr(Path, "glob", lambda self, pattern, _glob=Path.glob: iter(sorted(_glob(self, pattern))))
    assert core.export_aligned(core.output_folder) == 1
    assert (core.output_folder / "0000.png").is_file()
    record = json.loads((core.output_folder / "fpa_export.json").read_text())
    assert [f["file"] for f in record["files"]] == ["0000.png"]


def test_an_order_with_an_item_twice_is_refused(tmp_path):
    for i in range(3):
        cv2.imwrite(str(tmp_path / f"p{i}.jpg"), np.zeros((8, 8, 3), np.uint8))
    core = FocalPointAlignerCore({"input_folder": str(tmp_path), "output_folder": str(tmp_path / "out")})
    for order in ([0, 0, 1], [0, 1, 3], [-1, 0, 1]):
        assert not core.apply_arrange_order(order)
    assert [f.name for f in core.image_files] == ["p0.jpg", "p1.jpg", "p2.jpg"]


def test_a_wrong_size_saved_by_an_older_version_is_put_right(tmp_path):
    """0.8.1: Enter, then a new order while the preview was still being drawn. The size of the picture that had
    the place before was saved, and the crop box was drawn for it."""
    folder = tmp_path / "set"
    _make_images(folder, 1, size=(640, 360))
    (folder / "focal_points.json").write_text(json.dumps({"_meta": {"version": "2.0"}, "image0000.jpg": {
        "focal_x": 600, "focal_y": 300, "original_width": 300, "original_height": 200}}))
    core = FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": 160, "target_height": 90})
    assert core.image_dimensions == {0: (640, 360)} and core.focal_points == {0: (600, 300)}
    assert core.session_snapshot()["images"][0]["width"] == 640
