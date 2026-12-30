"""The phone app's clip playback (web/src/engine/playback.js, framePainter.js) on a made-up screen:
which frame each refresh shows when decoding is slow, stops for a moment, or the clip loops."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parent.parent / "web" / "src" / "engine"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="needs node")


def run(module: str, body: str):
    script = f"import * as M from {json.dumps((ENGINE / module).as_uri())}\nconst out = await (async () => {{ {body} }})()\nconsole.log(JSON.stringify(out))"
    done = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


# A screen of 60 refreshes a second in made-up time. Frame n can be used from ready(n, round) on.
PLAY = """
  async function play({ fps = 30, count = 60, from = 0, inF = 0, outF = count - 1, loop = false, ready = () => 0, busy = () => 0, until = 2000, gaps = null }) {
    let now = 0; const waiting = []; const open = new Set(); const shown = []
    const times = Array.from({ length: count }, (_, n) => 5 + (gaps ? gaps(n) : n / fps))
    const ending = new AbortController()
    const at = (t) => new Promise((r) => { if (t <= now) r(); else waiting.push([t, r]) })
    let round = -1
    async function* frames(a, b) {
      round += 1; const mine = round
      for (let n = a; n <= b; n += 1) { await at(ready(n, mine)); const s = { close() { if (!open.delete(s)) throw new Error('closed twice') } }; open.add(s); yield [n, s] }
    }
    const clock = { refresh: async () => {
      for (let i = 0; i < 20; i += 1) await null
      now += 1000 / 60 + busy(shown.length)
      for (const w of waiting.splice(0)) if (w[0] <= now) w[1](); else waiting.push(w)
      for (let i = 0; i < 20; i += 1) await null
      if (now > until) ending.abort()
      return now
    } }
    const last = await M.playFrames({ frames, times, from, inF, outF, fps, loop, signal: ending.signal, clock, show: (n) => shown.push([Math.round(now), n]) })
    for (let i = 0; i < 50; i += 1) await null
    return { shown, last, open: open.size, times }
  }
"""


def gaps(shown):
    return [b[0] - a[0] for a, b in zip(shown, shown[1:])]


@pytest.mark.parametrize("fps,every", [(30, 33), (60, 17)])
def test_every_frame_for_as_long_as_it_lasts(fps, every):
    r = run("playback.js", PLAY + f"return play({{ fps: {fps} }})")
    assert [n for _, n in r["shown"]] == list(range(60))
    assert all(abs(g - every) <= 1 for g in gaps(r["shown"]))
    assert r["last"] == 59 and r["open"] == 0


def test_the_clip_starts_when_its_first_frames_are_there():
    """A long way from the last key frame: the first frame comes late. The rest must not rush to catch up."""
    r = run("playback.js", PLAY + "return play({ ready: () => 400 })")
    assert [n for _, n in r["shown"]] == list(range(len(r["shown"])))
    assert all(abs(g - 33) <= 1 for g in gaps(r["shown"]))


def test_after_a_stop_it_goes_on_from_there():
    r = run("playback.js", PLAY + "return play({ ready: (n) => (n >= 20 ? 1200 : 0) })")
    assert [n for _, n in r["shown"]] == list(range(len(r["shown"]))), "frames left out after the stop"
    after = [g for g, (_, n) in zip(gaps(r["shown"]), r["shown"][1:]) if n > 20]
    assert after and all(abs(g - 33) <= 1 for g in after), "frames rushed by after the stop"


def test_a_slow_screen_leaves_frames_out_and_keeps_the_speed():
    r = run("playback.js", PLAY + "return play({ fps: 60, count: 120, busy: () => 1000 / 60 })")
    first, last = r["shown"][1], r["shown"][-1]
    assert (last[1] - first[1]) / 60 == pytest.approx((last[0] - first[0]) / 1000, rel=0.03)
    assert max(b[1] - a[1] for a, b in zip(r["shown"][1:], r["shown"][2:])) == 2
    assert r["open"] == 0


def test_uneven_times_like_a_phone_records():
    r = run("playback.js", PLAY + "return play({ gaps: (n) => n / 30 + (n % 5 ? 0.011 : 0), until: 3000 })")
    start_t, start_n = r["shown"][0]
    assert [n for _, n in r["shown"]] == list(range(60))
    for t, n in r["shown"]:
        assert abs((t - start_t) - 1000 * (r["times"][n] - r["times"][start_n])) <= 9


def test_a_loop_starts_at_the_playhead_then_goes_round_the_trim():
    r = run("playback.js", PLAY + "return play({ from: 11, inF: 10, outF: 12, loop: true, until: 1000 })")
    order = [n for _, n in r["shown"]]
    assert order[:8] == [11, 12, 10, 11, 12, 10, 11, 12]
    assert all(abs(g - 33) <= 1 for g in gaps(r["shown"])), "a gap between the rounds"
    assert r["open"] == 0


def test_stopped_before_anything_is_there():
    r = run("playback.js", PLAY + "return play({ ready: () => 1e9, until: 100 })")
    assert r["shown"] == [] and r["last"] is None


def test_a_clip_that_cannot_be_read_says_so():
    r = run("playback.js", """
      const s = { close() {} }
      async function* frames() { yield [0, s]; yield [1, s]; throw new Error('cannot decode') }
      let now = 0
      return M.playFrames({ frames, times: [0, .03, .06], from: 0, inF: 0, outF: 2, fps: 30, show() {}, signal: new AbortController().signal,
        clock: { refresh: async () => { await new Promise((r) => setTimeout(r)); return now += 17 } } }).then(() => 'played', (e) => e.message)""")
    assert r == "cannot decode"


def test_turned_and_mirrored_frames():
    """Where each corner of the picture comes from in the frame, against the frame turned clockwise, then mirrored."""
    r = run("framePainter.js", """
      const out = {}
      for (const rotation of [0, 90, 180, 270]) for (const flip of [false, true]) {
        const m = M.turnMatrix(rotation, flip)
        out[`${rotation} ${flip}`] = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([x, y]) => [m[0] * x + m[2] * y, m[1] * x + m[3] * y])
      }
      return out""")
    corners = [[-1, -1], [1, -1], [1, 1], [-1, 1]]  # clockwise from the top left
    for turns in range(4):
        turned = [corners[(i - turns) % 4] for i in range(4)]
        assert r[f"{turns * 90} false"] == turned
        assert r[f"{turns * 90} true"] == [turned[1], turned[0], turned[3], turned[2]]
