"""Core I/O: header-only dims, filename-keyed cache, confirm does not write full-res."""

from pathlib import Path

import cv2
import numpy as np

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
    assert thumb.name == "image0000.jpg"
    assert ".fpa_cache" in str(thumb)

    assert core.ensure_preview_for_current("landscape") is True
    preview = core.preview_path(core.image_files[0], "landscape")
    assert preview.exists()
    assert preview.name == "image0000_landscape_u8_f00.jpg"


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
        if self.parent == core.output_folder and disk_full.on:
            raise OSError(28, "No space left on device")
        return real(self, data)

    events = []
    disk_full.on = False
    monkeypatch.setattr(Path, "write_bytes", disk_full)
    n = core.export_aligned(core.output_folder, progress_callback=lambda *a, error=None: events.append((a[2], error)))
    assert n == 2
    assert [name for name, error in events if error] == ["image0001.jpg"]
    assert sorted(p.name for p in core.output_folder.glob("*.jpg")) == ["0000.jpg", "0002.jpg"]
    disk_full.on = True
    assert core.export_aligned(core.output_folder) == 0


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
