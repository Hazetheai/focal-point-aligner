"""The phone app's JS engine (web/src/engine/) against the Python core: Color sort,
tag rules, the zip it sends to the Mac, and the focal_points.json / montage.json it writes."""
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import arrange_auto  # noqa: E402
import tags as montage_tags  # noqa: E402
from aligner_core import FocalPointAlignerCore  # noqa: E402

ENGINE = ROOT / "web" / "src" / "engine"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def run_node(script: str, *imports: str):
    head = "".join(f"import * as {alias} from {json.dumps((ENGINE / f).as_uri())};\n" for alias, f in
                   (i.split("=") for i in imports))
    # node reads and writes UTF-8; Python's default here is the locale's (cp1252 on Windows).
    proc = subprocess.run(["node", "--input-type=module"], input=head + script,
                          capture_output=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout) if proc.stdout.strip() else None


def _hsv_samples():
    rng = np.random.default_rng(1)
    rgb = rng.integers(0, 256, size=(1, 4000, 3), dtype=np.uint8)
    # Every grey, every pure channel and some edge cases too, and every (value, diff) pair for
    # the values where OpenCV builds differ.
    extra = [[v, v, v] for v in range(256)] + [[255, 0, 0], [0, 255, 0], [0, 0, 255], [255, 0, 1], [1, 0, 255]]
    extra += [[v, v - d, v - d] for v in arrange_auto.SDIV_ADJUSTED for d in range(v + 1)]
    return np.concatenate([rgb, np.array([extra], dtype=np.uint8)], axis=1)


def test_hsv_matches_python_exactly():
    """The phone's HSV is the desktop Color sort's (arrange_auto.bgr_to_hsv8) on every machine."""
    rgb = _hsv_samples()
    expected = arrange_auto.bgr_to_hsv8(rgb[:, :, ::-1])[0].tolist()
    got = run_node(f"console.log(JSON.stringify({json.dumps(rgb[0].tolist())}.map(([r, g, b]) => c.hsv8(r, g, b))))",
                   "c=color.js")
    assert got == expected


def test_hsv_matches_opencv():
    """bgr_to_hsv8 is OpenCV's 8-bit COLOR_BGR2HSV: exact on the Mac; builds whose saturation
    table is rounded the other way (the Windows PC) are one apart, only at SDIV_ADJUSTED values."""
    allc = np.arange(1 << 24, dtype=np.uint32)
    bgr = np.stack([(allc >> 16) & 255, (allc >> 8) & 255, allc & 255], -1).astype(np.uint8).reshape(4096, 4096, 3)
    ours = arrange_auto.bgr_to_hsv8(bgr)
    cv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    assert np.array_equal(ours[..., 0], cv[..., 0])
    assert np.array_equal(ours[..., 2], cv[..., 2])
    ds = ours[..., 1].astype(int) - cv[..., 1]
    assert np.abs(ds).max() <= 1
    assert set(np.unique(cv[..., 2][ds != 0]).tolist()) <= set(arrange_auto.SDIV_ADJUSTED)


def _images():
    rng = np.random.default_rng(7)
    out = {}
    out["white"] = np.full((60, 80, 3), 235, np.uint8)
    out["black"] = np.full((60, 80, 3), 12, np.uint8)
    out["gray"] = np.full((60, 80, 3), 128, np.uint8) + rng.integers(0, 10, (60, 80, 3), dtype=np.uint8)
    for name, bgr in {"red": (30, 30, 220), "green": (40, 200, 50), "blue": (210, 90, 20),
                      "yellow": (20, 210, 230), "purple": (200, 40, 160), "cyan": (210, 200, 30)}.items():
        img = np.empty((70, 90, 3), np.uint8)
        img[:] = bgr
        noise = rng.integers(-15, 15, img.shape)
        out[name] = np.clip(img.astype(int) + noise, 0, 255).astype(np.uint8)
    mixed = rng.integers(0, 256, (90, 120, 3), dtype=np.uint8)
    out["mixed"] = mixed
    return out


def test_color_sort_matches_python(tmp_path):
    images = _images()
    paths, rgba = [], []
    for name, bgr in images.items():
        p = tmp_path / f"{name}.png"
        cv2.imwrite(str(p), bgr)
        paths.append(p)
        rgb = bgr[:, :, ::-1]
        a = np.concatenate([rgb, np.full(rgb.shape[:2] + (1,), 255, np.uint8)], axis=2)
        rgba.append(a.ravel().tolist())
    expected = [arrange_auto.classify_dominant_color(p) for p in paths]
    expected_order, _ = arrange_auto.sort_indices_by_color(paths)
    got = run_node(f"""
const imgs = {json.dumps(rgba)};
const r = imgs.map((px) => c.classifyColor(Uint8ClampedArray.from(px)));
console.log(JSON.stringify({{ r, order: c.sortByColor(r.map((x) => x.key)) }}));
""", "c=color.js")
    for (label, key), g in zip(expected, got["r"]):
        assert g["label"] == label
        assert g["key"] == pytest.approx(key, abs=1e-4)
    assert got["order"] == expected_order


@pytest.mark.parametrize("raw", ["Beach", "  Golden  Hour ", "night;sky", "a,b , c", "x(y)", "", "Ünïcode Tag", "a|b"])
def test_tags_match_python(raw):
    try:
        expected = {"ok": sorted(montage_tags.parse_tags([raw]))}
    except ValueError:
        expected = {"error": True}
    got = run_node(f"""
try {{ console.log(JSON.stringify({{ ok: t.parseTags([{json.dumps(raw)}]) }})) }}
catch {{ console.log(JSON.stringify({{ error: true }})) }}
""", "t=tags.js")
    assert got == expected


def test_zip_reads_in_python(tmp_path):
    out = tmp_path / "set.zip"
    run_node(f"""
import {{ writeFileSync }} from 'node:fs';
const bytes = new Uint8Array(70000).map((_, i) => (i * 31) & 255);
const blob = await z.makeZip([
  {{ name: 'Café set/IMG_1.jpeg', data: bytes }},
  {{ name: 'Café set/focal_points.json', data: '{{"a": 1}}' }},
  {{ name: 'Café set/empty.txt', data: new Blob([]) }},
]);
writeFileSync({json.dumps(str(out))}, new Uint8Array(await blob.arrayBuffer()));
""", "z=zip.js")
    with zipfile.ZipFile(out) as zf:
        assert zf.testzip() is None
        assert zf.namelist() == ["Café set/IMG_1.jpeg", "Café set/focal_points.json", "Café set/empty.txt"]
        assert zf.read("Café set/IMG_1.jpeg") == bytes((i * 31) & 255 for i in range(70000))
        assert json.loads(zf.read("Café set/focal_points.json")) == {"a": 1}
        assert all(i.compress_type == zipfile.ZIP_STORED for i in zf.infolist())


def test_a_large_zip_goes_in_parts(tmp_path):
    """The parts, put in a row, are the zip; a small one stays one .zip."""
    got = run_node(f"""
import {{ writeFileSync }} from 'node:fs';
const bytes = new Uint8Array(70000).map((_, i) => (i * 31) & 255);
const zip = await z.makeZip([{{ name: 'Set/IMG_1.jpeg', data: new Blob([bytes]) }}]);
const now = new Date(2026, 11, 30, 9, 5, 7);
const files = p.zipParts(zip, '28 Dec', {{ max: 30000, now }});
for (const f of files) writeFileSync({json.dumps(str(tmp_path))} + '/' + f.name, new Uint8Array(await f.arrayBuffer()));
const f = (...sizes) => sizes.map((size) => ({{ size }}));
console.log(JSON.stringify({{
  names: files.map((f) => f.name), sizes: files.map((f) => f.size), all: zip.size,
  small: p.zipParts(zip, '28 Dec', {{ max: zip.size, now }}).map((f) => f.name),
  batches: [
    p.batchSize(f(...Array(66).fill(1)), 0), p.batchSize(f(...Array(66).fill(1)), 60), p.batchSize(f(5, 5, 5), 0, {{ max: 10 }}),
    p.batchSize(f(50, 1), 0, {{ max: 10 }}), p.batchSize(f(1, 50, 1), 0, {{ max: 10 }}), p.batchSize([], 0)],
}}));
""", "z=zip.js", "p=parts.js")
    assert got["names"] == [f"28 Dec at 2026-12-30 09.05.07.zip.00{i}" for i in (1, 2, 3)]
    assert max(got["sizes"]) == 30000 and sum(got["sizes"]) == got["all"]
    assert got["small"] == ["28 Dec.zip"]
    assert got["batches"] == [20, 6, 2, 1, 1, 0]
    from project import open_archive
    with open_archive(tmp_path / got["names"][1]) as zf:
        assert zf.testzip() is None
        assert zf.read("Set/IMG_1.jpeg") == bytes((i * 31) & 255 for i in range(70000))


def test_focal_json_loads_in_core(tmp_path):
    folder = tmp_path / "Phone set"
    folder.mkdir()
    for name, (w, h) in {"a.jpeg": (400, 300), "b.jpeg": (300, 400), "c.png": (200, 200)}.items():
        cv2.imwrite(str(folder / name), np.full((h, w, 3), 128, np.uint8))
    data = run_node("""
const items = [
  { id: 'i1', name: 'a.jpeg', width: 400, height: 300, focal_x: 100, focal_y: 80, crop_scale: 0.8, flip_h: true, tags: ['sea', 'blue'] },
  { id: 'i2', name: 'b.jpeg', width: 300, height: 400, focal_x: 150, focal_y: 300, framing: 'place', place_x: 0.25, place_y: 0.7, hold_frames: 36 },
  { id: 'i3', name: 'c.png', width: 200, height: 200, hold_frames: 2.4 },
];
const set = { target_width: 640, target_height: 360, order: ['i3', 'i1', 'i2'], current_id: 'i1',
  arrangements: { original: ['i1', 'i2', 'i3'], '1': ['i3', 'i1', 'i2'] }, arrangement_active: '1',
  arrangement_methods: { '1': 'color' } };
console.log(JSON.stringify({ focal: f.buildFocalPoints(set, items), sidecar: f.buildMontageSidecar(items),
  text: f.jsonText(f.buildMontageSidecar(items), true) }));
""", "f=focalJson.js")
    (folder / "focal_points.json").write_text(json.dumps(data["focal"], indent=1))
    (folder / "montage.json").write_text(data["text"])
    core = FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": 640, "target_height": 360})
    names = [p.name for p in core.image_files]
    assert names == ["c.png", "a.jpeg", "b.jpeg"]
    assert data["focal"]["current_idx"] == core.current_idx == 1  # the picture open on the phone
    a, b = names.index("a.jpeg"), names.index("b.jpeg")
    assert core.focal_points[a] == pytest.approx((100, 80))
    assert core.crop_scales[a] == pytest.approx(0.8)
    assert core.flip_h[a] is True
    assert names.index("c.png") not in core.focal_points
    assert core.hold_of(b) == 36 and core.hold_of(names.index("c.png")) == 2
    assert core.hold_of(a) is None
    fr = core.framing_for(b)
    assert fr["framing"] == "place"
    assert (fr["place_x"], fr["place_y"]) == pytest.approx((0.25, 0.7))
    assert core.arrangements["original"] == ["a.jpeg", "b.jpeg", "c.png"]
    assert core.arrangement_active == "1"
    assert core.arrangement_methods.get("1") == "color"
    sidecar = montage_tags.load_sidecar(folder) if hasattr(montage_tags, "load_sidecar") else json.loads(
        (folder / "montage.json").read_text())
    assert sidecar["assets"]["a.jpeg"]["tags"] == ["blue", "sea"]


# ------------------------------------------------------------------ clips (phase 4)

needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                  reason="ffmpeg / ffprobe not installed")


def _vfr_clip(path: Path):
    """40 frames at 5 fps then 40 at 25 fps, B-frames on (frame n = n-th in presentation order)."""
    from tests.test_vfr_frames import _pattern  # noqa: PLC0415
    src = path.parent / "vfr_src"
    src.mkdir()
    lines = ["ffconcat version 1.0"]
    for i in range(80):
        cv2.imwrite(str(src / f"{i:04d}.png"), _pattern(i))
        lines += [f"file '{i:04d}.png'", f"duration {0.2 if i < 40 else 0.04}"]
    lines.append("file '0079.png'")
    (src / "list.ffconcat").write_text("\n".join(lines) + "\n")
    subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
                    "-i", str(src / "list.ffconcat"), "-fps_mode", "passthrough", "-frames:v", "80",
                    "-enc_time_base", "1:1000", "-video_track_timescale", "1000", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-g", "30", "-bf", "2", str(path)], check=True, capture_output=True)


@needs_ffmpeg
def test_clip_frame_table_matches_desktop(tmp_path):
    """The phone numbers frames like the desktop: packet timestamps sorted (ffprobe there)."""
    from aligner_core import video_frame_times  # noqa: PLC0415
    clip = tmp_path / "vfr.mp4"
    _vfr_clip(clip)
    got = run_node(f"""
import {{ readFileSync }} from 'node:fs';
const p = await v.probeClip(new Blob([readFileSync({json.dumps(str(clip))})]));
console.log(JSON.stringify(p));
""", "v=videoMedia.js")
    expected = video_frame_times(clip)
    assert got["frame_count"] == len(expected) == 80
    assert got["times"] == pytest.approx(expected, abs=1e-6)
    assert (got["width"], got["height"]) == (cv2.VideoCapture(str(clip)).get(3), cv2.VideoCapture(str(clip)).get(4))
    # Average rate like ffprobe's avg_frame_rate (80 frames over 9.6 s).
    assert got["fps"] == pytest.approx(80 / 9.6, rel=0.02)


def test_clip_keyframe_rules_match_core():
    """engine/clip.js follows aligner_core: first focal seeds In / Out, trim moves the end keys."""
    got = run_node("""
let it = { media_kind: 'video', width: 400, height: 300, frame_count: 100, in_frame: 0, out_frame: 99, work_frame: 50, keyframes: [] };
const step = (p) => { it = { ...it, ...p }; return it };
const out = {};
step(c.upsertKeyframe(it, 50, { focal_x: 100, focal_y: 80, crop_scale: 0.9 }));
out.first = it.keyframes.map((k) => k.frame);
step(c.upsertKeyframe(it, 70, { focal_x: 300, focal_y: 200 }));
out.second = it.keyframes.map((k) => [k.frame, k.focal_x]);
step(c.withRange(it, { in_frame: 10, out_frame: 80 }));
out.trimmed = it.keyframes.map((k) => k.frame);
out.at60 = c.itemAt(it, 60).focal_x;
step(c.setKeyframeEase(it, 50, 'linear'));
out.linear = c.itemAt(it, 60).focal_x;
out.endDelete = c.deleteKeyframe(it, 10);
step(c.deleteKeyframe(it, 70));
out.afterDelete = it.keyframes.map((k) => k.frame);
step(c.editAt(it, 30, { place_x: 0.2, place_y: 0.4, framing: 'place' }));
out.place = it.keyframes.map((k) => [k.frame, k.place_x ?? null]);
out.framing = it.framing;
out.outside = c.editAt(it, 95, { focal_x: 1, focal_y: 1 });
console.log(JSON.stringify(out));
""", "c=clip.js")
    assert got["first"] == [0, 50, 99]
    assert got["second"] == [[0, 100], [50, 100], [70, 300], [99, 100]]
    # Old In (0) → 10 and old Out (99) → 80; 50 and 70 stay.
    assert got["trimmed"] == [10, 50, 70, 80]
    # ease-in-out between 50 and 70 at the middle = halfway.
    assert got["at60"] == pytest.approx(200)
    assert got["linear"] == pytest.approx(200)
    assert got["endDelete"] is None
    assert got["afterDelete"] == [10, 50, 80]
    # Place goes on the key at the frame and on keys that had none (desktop apply_keyframe_place).
    assert got["place"] == [[10, 0.2], [30, 0.2], [50, 0.2], [80, 0.2]]
    assert got["framing"] == "place"
    assert got["outside"] == {}


@needs_ffmpeg
def test_clip_entry_loads_in_core(tmp_path):
    folder = tmp_path / "Clips"
    folder.mkdir()
    _vfr_clip(folder / "walk.mp4")
    cv2.imwrite(str(folder / "a.jpeg"), np.full((300, 400, 3), 128, np.uint8))
    data = run_node("""
let clip = { id: 'v', name: 'walk.mp4', media_kind: 'video', width: 160, height: 120, fps: 8.333,
  frame_count: 80, in_frame: 0, out_frame: 79, work_frame: 40, keyframes: [], crop_scale: 1 };
clip = { ...clip, ...c.withRange(clip, { in_frame: 5, out_frame: 70, work_frame: 20 }) };
clip = { ...clip, ...c.upsertKeyframe(clip, 20, { focal_x: 40, focal_y: 30, crop_scale: 0.8 }) };
clip = { ...clip, ...c.upsertKeyframe(clip, 60, { focal_x: 120, focal_y: 90 }) };
const items = [clip, { id: 'a', name: 'a.jpeg', width: 400, height: 300, focal_x: 10, focal_y: 20, hold_frames: 30 }];
const set = { target_width: 320, target_height: 180, order: ['a', 'v'], arrangements: { original: ['v', 'a'] }, arrangement_active: 'original' };
console.log(JSON.stringify(f.buildFocalPoints(set, items)));
""", "f=focalJson.js", "c=clip.js")
    entry = data["walk.mp4"]
    assert entry["media_kind"] == "video" and "hold_frames" not in entry
    (folder / "focal_points.json").write_text(json.dumps(data, indent=1))
    core = FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": 320, "target_height": 180})
    names = [p.name for p in core.image_files]
    v = names.index("walk.mp4")
    assert core.is_video(v)
    # A keyframe edit leaves the playhead (work frame) on that key, as on the desktop.
    assert (core.in_frames[v], core.out_frames[v], core.work_frames[v]) == (5, 70, 60)
    kfs = core.keyframes_for(v)
    assert [k["frame"] for k in kfs] == [5, 20, 60, 70]
    assert kfs[1]["focal_x"] == pytest.approx(40) and kfs[1]["crop_scale"] == pytest.approx(0.8)
    assert kfs[2]["focal_x"] == pytest.approx(120)
    assert core.focal_points[v] == pytest.approx((120, 90))


# ---------------------------------------------------------------- stills from a clip (TI-34)

def _random_stills_cases():
    import random
    rng = random.Random(7)
    cases = []
    for _ in range(300):
        a, b = rng.randrange(0, 400), rng.randrange(0, 400)
        sec = {"from": a, "to": b}
        if rng.random() < 0.5:
            sec["every"] = rng.choice([1, 5, 6, 12, 24, 30, 77])
        else:
            sec["count"] = rng.randrange(1, 40)
        cases.append({"sec": sec, "fps": rng.choice([24, 25, 29.97, 30, 59.94, 8.333, 240])})
    return cases


def test_stills_frames_and_holds_match_core():
    from aligner_core import section_frames, still_holds  # noqa: PLC0415
    cases = _random_stills_cases()
    got = run_node(f"""
const cases = {json.dumps(cases)};
console.log(JSON.stringify(cases.map(({{ sec, fps }}) => {{
  const frames = s.sectionFrames(sec);
  return [frames, s.stillHolds(sec, frames, fps)];
}})));
""", "s=stills.js")
    for case, (frames, holds) in zip(cases, got):
        exp = section_frames(case["sec"])
        assert frames == exp, case
        assert holds == still_holds(case["sec"], exp, case["fps"]), case


def test_stills_placement_matches_core():
    import random
    from aligner_core import STILL_PLACES, place_stills  # noqa: PLC0415
    rng = random.Random(3)
    cases = []
    for _ in range(400):
        n = rng.randrange(1, 12)
        order = [f"p{i}" for i in range(n)]
        clip = rng.choice(order)
        groups = []
        for g in range(rng.randrange(1, 4)):
            place = rng.choice(STILL_PLACES)
            grp = {"names": [f"s{g}_{k}" for k in range(rng.randrange(1, 6))], "place": place}
            if place == "position":
                grp["position"] = rng.randrange(1, n + 3)
            groups.append(grp)
        cases.append({"order": order, "clip": clip, "groups": groups, "keep": rng.random() < 0.5})
    got = run_node(f"""
const cases = {json.dumps(cases)};
console.log(JSON.stringify(cases.map((c) => s.placeStills(c.order, c.clip, c.groups, c.keep))));
""", "s=stills.js")
    for case, placed in zip(cases, got):
        assert placed == place_stills(case["order"], case["clip"], case["groups"], case["keep"]), case


@pytest.mark.parametrize("stem", ["Walk Home", "IMG_0042", " (x) & y!", "Été à Paris", "!!!"])
def test_thread_name_matches_tags(stem):
    got = run_node(f"console.log(JSON.stringify(s.threadName({json.dumps(stem)})))", "s=stills.js")
    assert got == montage_tags.thread_name(stem)


@needs_ffmpeg
def test_phone_stills_load_in_core_like_the_desktop(tmp_path):
    """Stills the phone makes (stillPlan / stillFields / placeStills) and sends to the Mac: the
    core reads them with the clip's focal, zoom, Place position, flips, trim at each frame, the
    hold and from_clip / from_frame; montage.json carries the thread."""
    folder = tmp_path / "Walk"
    folder.mkdir()
    _vfr_clip(folder / "Walk Home.mp4")
    out = run_node("""
let clip = { id: 'v', name: 'Walk Home.mp4', media_kind: 'video', width: 64, height: 48, fps: 8.333,
  frame_count: 80, in_frame: 0, out_frame: 79, work_frame: 40, keyframes: [], crop_scale: 1,
  framing: 'place', flip_h: true, trim: [2, 2, 60, 44], tags: ['walk'] };
clip = { ...clip, ...c.withRange(clip, { in_frame: 5, out_frame: 70, work_frame: 20 }) };
clip = { ...clip, ...c.upsertKeyframe(clip, 20, { focal_x: 10, focal_y: 12, crop_scale: 0.8 }) };
clip = { ...clip, ...c.upsertKeyframe(clip, 60, { focal_x: 50, focal_y: 30, crop_scale: 1.6 }) };
clip = { ...clip, ...c.withKeyframePlace(clip, 60, 0.8, 0.7) };
const set = { target_width: 64, target_height: 48, order: ['a', 'v'], arrangements: { original: ['a', 'v'] }, arrangement_active: 'original' };
const a = { id: 'a', name: 'a.jpg', width: 64, height: 48 };
const { sections, plan } = s.stillPlan(clip, [{ from: 10, to: 50, every: 12, place: 'start' }, { from: 22, to: 70, count: 3, place: 'after' }], { clipTiming: true });
const plain = s.stillPlan(clip, [{ from: 10, to: 50, every: 12 }]).plan;
const taken = new Set(['a.jpg', clip.name]);
const stills = plan.map((p, k) => ({ id: `s${k}`, name: s.stillName('Walk Home', p.frame, taken), ...s.stillFields(clip, set, p.frame, p.hold) }));
const groups = sections.map((sec, i) => ({ names: stills.filter((_, k) => plan[k].section === i).map((x) => x.id), place: sec.place, position: sec.position }));
const order = s.placeStills(set.order, 'v', groups, true);
const s2 = { ...set, order, arrangements: { original: order } };
const items = [a, clip, ...stills];
console.log(JSON.stringify({ focal: f.buildFocalPoints(s2, items), sidecar: f.buildMontageSidecar(items),
  frames: plan.map((p) => p.frame), names: stills.map((x) => x.name), order: order.map((id) => items.find((x) => x.id === id).name),
  plainHolds: plain.map((p) => p.hold), plainFields: Object.keys(s.stillFields(clip, set, plain[0].frame, plain[0].hold)) }));
""", "f=focalJson.js", "c=clip.js", "s=stills.js")
    assert out["names"][2] == "Walk Home__f00034.jpg" and out["names"][4] == "Walk Home__f00022_2.jpg"
    assert out["order"][:4] == out["names"][:4] and out["order"][4:6] == ["a.jpg", "Walk Home.mp4"]
    for name in ["a.jpg"] + out["names"]:
        cv2.imwrite(str(folder / name), np.full((48, 64, 3), 90, np.uint8))
    (folder / "focal_points.json").write_text(json.dumps(out["focal"], indent=1), encoding="utf-8")
    (folder / "montage.json").write_text(json.dumps(out["sidecar"], indent=1), encoding="utf-8")
    core = FocalPointAlignerCore({"input_folder": str(folder), "output_folder": str(tmp_path / "out"),
                                  "target_width": 64, "target_height": 48})
    names = [p.name for p in core.image_files]
    assert names == out["order"]
    v = names.index("Walk Home.mp4")
    fps = core.video_meta[v]["fps"]
    from aligner_core import still_holds  # noqa: PLC0415
    for name, frame in zip(out["names"], out["frames"]):
        i = names.index(name)
        fx, fy, cs = core.interpolate_focal_at(v, frame)
        assert core.focal_points[i] == pytest.approx((fx, fy)) and core.crop_scales[i] == pytest.approx(cs)
        fr = core.framing_for(i)
        assert fr["framing"] == "place" and fr["trim"] == [2, 2, 60, 44]
        assert (fr["place_x"], fr["place_y"]) == pytest.approx(core.place_at(v, frame), abs=1e-5)
        assert core.flip_h.get(i) is True
        entry = core._entry_for(i)
        assert (entry["from_clip"], entry["from_frame"]) == ("Walk Home.mp4", frame)
        assert out["sidecar"]["assets"][name] == {"tags": ["walk"], "thread": "walk_home"}
    # Holds as the desktop computes them (the phone's fps is its own measure of the same clip).
    assert core.hold_of(names.index(out["names"][0])) == still_holds({"from": 10, "to": 50, "every": 12}, [10], 8.333)[0]
    # Without Keep the clip's timing: no hold, so the player's pace decides.
    assert set(out["plainHolds"]) == {None} and "hold_frames" not in out["plainFields"]
    assert fps > 0


# ---------------------------------------------------------------- weave (phone)

def test_weave_plan_and_run_rules():
    """weave.js: what Done makes / keeps / drops, a changed pick made again under a new id, a
    run's keyframes = the clip's look at its ends, a split keeps the clip's timing like stillHolds."""
    out = run_node("""
const clip = { id: 'c', name: 'walk.mp4', media_kind: 'video', width: 160, height: 120, fps: 30, frame_count: 300,
  frame_times: Array.from({ length: 300 }, (_, i) => i / 30), in_frame: 0, out_frame: 299, work_frame: 150, crop_scale: 1,
  keyframes: [{ frame: 0, focal_x: 0, focal_y: 0, crop_scale: 1, ease: 'linear' }, { frame: 100, focal_x: 100, focal_y: 50, crop_scale: 2, ease: 'linear' }] };
const photo = { id: 'p', name: 'door.jpg', width: 400, height: 300 };
const sources = (id) => ({ c: clip, p: photo }[id] || null);
let n = 0;
const newId = () => `new${++n}`;
const picks = [
  { id: 's1', kind: 'still', src: 'c', a: 10, b: 10, hold: null },
  { id: 'r1', kind: 'run', src: 'c', a: 20, b: 60, hold: null },
  { id: 'x1', kind: 'single', src: 'p', a: 0, b: 0, hold: 45 },
];
const first = w.weavePlan(picks, new Map(), sources, newId);
// After making: items carry `weave`; then the still is painted out into a run, the run trimmed, the photo dropped.
const items = new Map([
  ['s1', { id: 's1', weave: { kind: 'still', src: 'c', a: 10 } }],
  ['r1', { id: 'r1', media_kind: 'video', frame_count: 300, in_frame: 20, out_frame: 60, weave: { kind: 'run', src: 'c' } }],
  ['x1', { id: 'x1', weave: { kind: 'single', src: 'p' }, hold_frames: 45 }],
  ['m1', { id: 'm1', weave_master: true, weave: { kind: 'master', src: 'c' } }],
]);
const again = w.weavePlan([{ ...picks[0], kind: 'run', b: 14 }, { ...picks[1], b: 50 }], items, sources, newId);
const derived = w.picksFromItems(['s1', 'r1', 'x1', 'm1'], items);
const run = w.runFields(clip, 50, 150);
const split = w.splitRun({ id: 'r', kind: 'run', src: 'c', a: 20, b: 50 }, clip, 12, true, newId);
console.log(JSON.stringify({ first, again, derived, kfs: run.keyframes, split, ticks: w.pickTicks(picks[1], clip, 30),
  hold: s.stillHolds({ from: 20, to: 50, every: 12 }, [20, 32, 44], 30), name: w.runName('walk.mp4', 20, new Set(['walk__run00020.mp4'])) }));
""", "w=weave.js", "s=stills.js")
    first = out["first"]
    assert [p["id"] for p in first["make"]["stills"]] == ["s1"] and [p["id"] for p in first["make"]["runs"]] == ["r1"]
    assert first["make"]["masters"] == ["c"] and first["order"] == ["s1", "r1", "x1"] and first["drop"] == []
    again = out["again"]
    new_id = again["ids"]["s1"]
    assert [p["id"] for p in again["make"]["runs"]] == [new_id] and again["order"] == [new_id, "r1"]
    assert again["patch"] == [{"id": "r1", "run": [20, 50]}]
    assert sorted(again["drop"]) == ["s1", "x1"] and again["make"]["masters"] == []  # the master stays
    assert [(p["id"], p["kind"], p["a"], p["b"], p["hold"]) for p in out["derived"]] == [
        ("s1", "still", 10, 10, None), ("r1", "run", 20, 60, None), ("x1", "single", 0, 0, 45)]
    kfs = out["kfs"]
    assert [k["frame"] for k in kfs] == [50, 100, 150]
    assert kfs[0]["focal_x"] == pytest.approx(50) and kfs[0]["crop_scale"] == pytest.approx(1.5)
    assert kfs[2]["focal_x"] == pytest.approx(100)
    assert [p["a"] for p in out["split"]] == [20, 32, 44] and [p["hold"] for p in out["split"]] == out["hold"]
    assert out["ticks"] == round(41 / 30 * 60)
    assert out["name"] == "walk__run00020_2.mp4"



def test_weave_pattern_rules():
    """weave.js patterns: carry on vs one clock, loop / stop / skip at a clip's end, the 300 cap,
    pieces are runs with stable ids, Done makes / patches / drops pieces, and the pieces fold back."""
    out = run_node("""
const counts = { a: 100, b: 50 };
const fc = (id) => counts[id] || 0;
const pat = (extra) => ({ id: 'P', kind: 'pattern', steps: [{ src: 'a', n: 1 }, { src: 'b', n: 2 }], reps: 4, clock: 'carry', runout: 'loop', starts: { a: 10, b: 20 }, ...extra });
const frames = (p) => w.patternFrames(p, fc).out.map((x) => `${x.src}${x.f}`);
const carry = frames(pat());
const clock = frames(pat({ clock: 'clock' }));
const loopEnd = frames(pat({ starts: { a: 10, b: 47 } }));
const stopEnd = w.patternFrames(pat({ starts: { a: 10, b: 47 }, runout: 'stop' }), fc);
const skipEnd = frames(pat({ starts: { a: 10, b: 47 }, runout: 'skip' }));
const cap = w.patternFrames(pat({ steps: [{ src: 'a', n: 1 }], reps: 99, starts: { a: 0 }, ...{} }), (id) => 100000);
const big = w.patternFrames({ ...pat(), reps: 99, steps: [{ src: 'a', n: 1 }, { src: 'b', n: 1 }, { src: 'a', n: 1 }, { src: 'b', n: 1 }] }, () => 100000);
const gone = frames(pat({ steps: [{ src: 'a', n: 1 }, { src: 'x', n: 2 }] }));
const pieces = w.patternPieces(pat(), fc);
const clip = (id, n) => ({ id, name: `walk_${id}.mp4`, media_kind: 'video', width: 160, height: 120, fps: 30, frame_count: n,
  frame_times: Array.from({ length: n }, (_, i) => i / 30), in_frame: 0, out_frame: n - 1, work_frame: 0, crop_scale: 1 });
const src = { a: clip('a', 100), b: clip('b', 50) };
const sources = (id) => src[id] || null;
let k = 0;
const newId = () => `new${++k}`;
const still = { id: 's1', kind: 'still', src: 'a', a: 5, b: 5, hold: null };
const first = w.weavePlan([still, pat()], new Map(), sources, newId);
// Made: the pieces carry weave.pattern. Then one fewer repeat and b gets 3 frames a step.
const made = new Map([['s1', { id: 's1', weave: { kind: 'still', src: 'a', a: 5 } }],
  ...pieces.map((x) => [x.id, { id: x.id, media_kind: 'video', frame_count: counts[x.src], in_frame: x.a, out_frame: x.b, weave: { kind: 'run', src: x.src, pattern: 'P' } }])]);
const second = w.weavePlan([still, pat({ reps: 3, steps: [{ src: 'a', n: 1 }, { src: 'b', n: 3 }] })], made, sources, newId);
const folded = w.picksFromItems(['s1', ...pieces.map((x) => x.id)], made, first.patterns);
const unfolded = w.picksFromItems(['s1', ...pieces.map((x) => x.id)], made, {});
console.log(JSON.stringify({ carry, clock, loopEnd, stop: stopEnd.out.length, stopped: stopEnd.stopped, skipEnd,
  capLen: cap.out.length, capOcc: big.out.length, capped: big.capped, gone, pieces, first, second, folded, unfolded,
  ticks: w.pickTicks(pat(), null, 6, sources), width: w.tileWidth(pat(), null, 'even', 6, sources),
  label: w.patternLabel(pat(), (id) => src[id].name), flat: w.flattenPicks([still, pat()], fc).owner }));
""", "w=weave.js")
    # Carry on: each clip carries on from where it stopped; one clock: a clip passes over what it missed.
    assert out["carry"] == ["a10", "b20", "b21", "a11", "b22", "b23", "a12", "b24", "b25", "a13", "b26", "b27"]
    assert out["clock"] == ["a10", "b21", "b22", "a13", "b24", "b25", "a16", "b27", "b28", "a19", "b30", "b31"]
    # b has frames 0..49: from 47 it loops back to 47, stops the pattern, or drops out.
    assert out["loopEnd"][:9] == ["a10", "b47", "b48", "a11", "b49", "b47", "a12", "b48", "b49"]
    assert out["stop"] == 5 and out["stopped"] is True
    assert out["skipEnd"] == ["a10", "b47", "b48", "a11", "b49", "a12", "a13"]
    assert out["capLen"] == 99 and out["capOcc"] == 300 and out["capped"] is True
    assert out["gone"] == ["a10", "a11", "a12", "a13"]  # a clip that is gone is left out
    pieces = out["pieces"]
    assert len(pieces) == 8 and pieces[0]["id"] == "P~0~a" and pieces[1]["id"] == "P~1~b"
    assert all(p["kind"] == "run" and p["piece"] and p["pattern"] == "P" for p in pieces)
    assert (pieces[1]["a"], pieces[1]["b"]) == (20, 21) and (pieces[0]["a"], pieces[0]["b"]) == (10, 10)
    first = out["first"]
    assert [p["id"] for p in first["make"]["runs"]] == [p["id"] for p in pieces]
    assert first["order"] == ["s1"] + [p["id"] for p in pieces] and first["make"]["masters"] == ["a", "b"]
    assert set(first["patterns"]) == {"P"}
    second = out["second"]
    assert second["make"]["runs"] == []  # same ids, same clips: only patched
    assert {"id": "P~1~b", "run": [20, 22]} in second["patch"]
    assert sorted(second["drop"]) == ["P~6~a", "P~7~b"]
    assert [p["kind"] for p in out["folded"]] == ["still", "pattern"] and out["folded"][1]["reps"] == 4
    assert [p["kind"] for p in out["unfolded"]][:3] == ["still", "run", "run"]
    assert out["ticks"] == 12 * 2 and out["width"] == 132
    assert out["label"] == "a1·b2 ×4"
    assert out["flat"] == [0, 1, 1, 1, 1, 1, 1, 1, 1]

def test_phone_weave_loads_in_core(tmp_path):
    """A weave sent to the Mac: stills, photos and runs load in the weave's order, the master clip is
    set aside (discarded, its entry kept), and the run is a link to it."""
    folder = tmp_path / "Weave"
    folder.mkdir()
    _vfr_clip(folder / "walk.mp4")
    data = run_node("""
const clip = { id: 'c', name: 'walk.mp4', media_kind: 'video', width: 160, height: 120, fps: 8.333, frame_count: 80,
  in_frame: 0, out_frame: 79, work_frame: 40, keyframes: [], crop_scale: 1 };
const master = { ...w.copyFields(clip), id: 'm', name: 'walk.mp4', weave_master: true, weave: { kind: 'master', src: 'c' } };
const st = { id: 's', name: 'walk__f00010.jpg', width: 160, height: 120, focal_x: 80, focal_y: 60, from_clip: 'walk.mp4', from_frame: 10, thread: 'walk' };
const run = { ...w.runFields(clip, 20, 40), id: 'r', name: 'walk__run00020.mp4', from_clip: 'walk.mp4', weave: { kind: 'run', src: 'c' } };
const ph = { id: 'p', name: 'door.jpg', width: 160, height: 120, hold_frames: 30 };
const set = { target_width: 160, target_height: 120, order: ['s', 'r', 'p'], arrangements: { original: ['s', 'r', 'p'] }, arrangement_active: 'original' };
console.log(JSON.stringify(f.buildFocalPoints(set, [master, st, run, ph])));
""", "f=focalJson.js", "w=weave.js")
    assert data["discarded"] == ["walk.mp4"] and data["walk.mp4"]["media_kind"] == "video"
    assert data["walk__run00020.mp4"]["from_clip"] == "walk.mp4"
    assert (data["walk__run00020.mp4"]["in_frame"], data["walk__run00020.mp4"]["out_frame"]) == (20, 40)
    for name in ("walk__f00010.jpg", "door.jpg"):
        cv2.imwrite(str(folder / name), np.full((120, 160, 3), 90, np.uint8))
    # As Add from phone opens it: state kept apart from the media, so a discard is by name.
    state = tmp_path / "state"
    state.mkdir()
    (state / "focal_points.json").write_text(json.dumps(data, indent=1), encoding="utf-8")
    core = FocalPointAlignerCore({"input_folder": str(folder), "state_folder": str(state),
                                  "output_folder": str(tmp_path / "out"), "target_width": 160, "target_height": 120})
    assert [p.name for p in core.image_files] == ["walk__f00010.jpg", "walk__run00020.mp4", "door.jpg"]
    assert core.image_files[1].samefile(folder / "walk.mp4")
    assert "walk.mp4" in core.discarded
    assert core.hold_of(2) == 30


def test_the_save_and_send_sheet_opens(tmp_path):
    """Rendered for real (Vite turns the JSX into JS): a mistake in it takes the whole phone app down, and
    with it the only way a set leaves the phone."""
    web = ROOT / "web"
    if not (web / "node_modules" / "vite").is_dir():
        pytest.skip("web/node_modules not installed")
    script = """
      import { createServer } from 'vite'
      const vite = await createServer({ configFile: false, logLevel: 'error', appType: 'custom',
        cacheDir: process.argv[1], optimizeDeps: { noDiscovery: true }, server: { middlewareMode: true, ws: false, watch: null } })
      const { createElement } = await import('react')
      const { renderToString } = await import('react-dom/server')
      const { default: ExportSheet } = await vite.ssrLoadModule('/src/phone/ExportSheet.jsx')
      const items = new Map(['a', 'b', 'c'].map((id) => [id, { id, name: `${id}.jpg`, w: 40, h: 30, focal: null }]))
      const set = { id: 's', name: 'Canal', order: ['a', 'b', 'c'], target_width: 1920, target_height: 1080 }
      const html = renderToString(createElement(ExportSheet, { set, items, onClose() {}, showToast() {} }))
      console.log(JSON.stringify(html.replace(/<[^>]*>/g, '')))
      await vite.close()
    """
    proc = subprocess.run(["node", "--input-type=module", "-e", script, str(tmp_path)], cwd=web,
                          capture_output=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    text = json.loads(proc.stdout.strip().splitlines()[-1])
    assert "3 aligned pictures at 1920×1080: 3 JPEG" in text and "Send to Mac" in text
