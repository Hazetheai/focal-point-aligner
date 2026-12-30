"""The phone app's clip timeline (web/src/engine/timeline.js): zoom, what stays on the bar, and which frame a finger means."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parent.parent / "web" / "src" / "engine" / "timeline.js"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="needs node")

N, W = 18000, 342  # ten minutes at 30 fps on an iPhone's width


def js(expression: str):
    script = f"import * as t from {json.dumps(MODULE.as_uri())}\nconst n = {N}, w = {W}\nconsole.log(JSON.stringify({expression}))"
    done = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_zoomed_in_all_the_way_every_frame_can_be_hit():
    off = js("""(() => { const v = t.zoomAt(n, w, 1e9, 9000, w / 2); const bad = []
      for (let f = 8998; f <= 9002; f++) if (t.frameAt(v, n, w, t.xOf(v, n, w, f) + 20, [9000]) !== f) bad.push(f)
      return bad })()""")
    assert off == []


def test_zooming_keeps_the_frame_under_the_fingers():
    xs = js("[2, 40, 700, 1e9].map((z) => t.xOf(t.zoomAt(n, w, z, 9000, 100), n, w, 9000))")
    assert xs == pytest.approx([100] * 4, abs=0.01)


def test_the_whole_clip_and_its_ends():
    assert js("t.zoomAt(n, w, 0.2, 9000, 10)") == {"zoom": 1, "start": 0}
    first, last = js("[t.xOf(t.zoomAt(n, w, 1e9, 0, w / 2), n, w, 0), t.xOf(t.zoomAt(n, w, 1e9, n - 1, w / 2), n, w, n - 1)]")
    assert 40 <= first <= 60 and 40 <= W - last <= 60, "the ends sit where the phone's own swipes begin"
    assert js("t.maxZoom(5, 342)") == 1 and js("t.maxZoom(1, 342)") == 1
    assert js("t.maxZoom(100, 0)") == 1  # not laid out yet


def test_the_playhead_stays_on_the_bar():
    same, moved = js("""(() => { const v = t.zoomAt(n, w, 100, 9000, w / 2); const g = t.follow(v, n, w, 12000)
      return [t.follow(v, n, w, 9010) === v, t.xOf(g, n, w, 12000)] })()""")
    assert same and moved == pytest.approx(W / 2)


def test_marks_catch_the_finger_only_from_afar():
    whole, close = js("""[t.frameAt(t.WHOLE, n, w, t.xOf(t.WHOLE, n, w, 9000) + 6, [8000, 9000, 12000]),
      (() => { const v = t.zoomAt(n, w, 1e9, 9000, w / 2); return t.frameAt(v, n, w, t.xOf(v, n, w, 9001), [9000]) })()]""")
    assert whole == 9000 and close == 9001
    assert js("t.frameAt(t.WHOLE, n, w, -50)") == 0 and js("t.frameAt(t.WHOLE, n, w, 900)") == N - 1


@pytest.mark.parametrize("a,b,text", [(9000, 9002, "3 frames · 0.10 s"), (7, 7, "1 frame · 0.03 s"),
                                      (0, 599, "600 frames · 20.0 s"), (0, 17999, "18000 frames · 10:00 min")])
def test_the_length(a, b, text):
    assert js(f"t.lengthText(null, 30, {a}, {b})") == text


def test_the_chosen_part_fills_the_bar():
    a, b = js("(() => { const v = t.showRange(n, w, 6000, 6300); return [t.xOf(v, n, w, 6000), t.xOf(v, n, w, 6300)] })()")
    assert 0 < a < b < W and b - a == pytest.approx(0.6 * W)
    assert js("t.showRange(n, w, 0, n - 1)") == {"zoom": 1, "start": 0}
