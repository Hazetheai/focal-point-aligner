// The desktop page, driven in a browser: node desktop.mjs <scenario> <web url> <api url>
// (tests/test_pages.py starts both on made-up pictures and runs one scenario at a time).
import assert from 'node:assert/strict'
import { main, openBrowser, sleep } from './driver.mjs'

const [, , , WEB, API] = process.argv

const call = async (path, body, method = body ? 'POST' : 'GET') => {
  const res = await fetch(`${API}${path}`, { method, headers: { 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
  assert.ok(res.ok, `${path}: ${res.status} ${await res.clone().text()}`)
  return res.json()
}
/** The saved state of a set, read through a fresh session (as after closing and coming back). */
const saved = async (name) => {
  const { session } = await call('/workdir/open-set', { name })
  return session
}
const focals = (s) => Object.fromEntries(s.images.map((im) => [im.filename, im.focal]))
const byName = (s, name) => s.images.find((im) => im.filename === name)

async function setup() {
  const p = await openBrowser()
  await p.go(WEB)
  await p.has('.set-row')
  const open = async (name) => {
    await p.click(`.set-open[title="Open ${name}"]`)
    await p.has('.tabs')
    await p.until('document.querySelector(".stage-photo img")?.complete', 'the picture')
  }
  const title = () => p.text('.header-meta h2')
  const at = (name) => p.until(`document.querySelector('.header-meta h2')?.textContent === ${JSON.stringify(name)}`, `${name}`)
  const tab = async (label) => { await p.js(`[...document.querySelectorAll('.tabs button')].find((b) => b.textContent === ${JSON.stringify(label)}).click()`); await p.until(`[...document.querySelectorAll('.tabs button')].find((b) => b.textContent === ${JSON.stringify(label)}).getAttribute('aria-selected') === 'true'`, label) }
  return { p, open, at, tab, title }
}
export const STAGE = '.stage-overlay'

/** Preview: pan the picture (a draft until Enter). */
const pan = async (p) => {
  await p.has('.preview-frame.interactive:not(.is-loading)')
  await sleep(200)
  await p.mouse('.preview-base', [0.5, 0.5], [0.35, 0.5])
}
const setFocals = async (name, list) => {
  await call('/workdir/open-set', { name })
  for (const [index, x, y, frame] of list) await call('/focal', { index, x, y, ...(frame != null && { keyframe_frame: frame }) })
  await call('/navigate', { index: 0 })
}
const names = (s) => s.images.map((im) => im.filename)

const scenarios = {
  // ---- leaving with an edit not saved yet
  async leave_original({ p, open }) {
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.keys('Escape')
    await p.has('.set-row')
    assert.ok(byName(await saved('one'), 'a1.jpg').focal, 'the focal point placed before Esc was lost')
  },
  async leave_preview({ p, open, tab }) {
    await setFocals('one', [[0, 200, 200]])
    await open('one')
    await tab('Preview')
    await pan(p)
    await p.click('[data-tour="done"]')
    await p.has('.set-row')
    assert.notEqual(byName(await saved('one'), 'a1.jpg').focal[0], 200, 'the framing changed before Done was lost')
  },
  async leave_save_fails({ p, open }) {
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.net({ fail: '/focal' })
    await p.keys('Escape')
    await p.has('.toast')
    assert.ok(await p.js('!!document.querySelector(".tabs")'), 'left the set although the focal point could not be saved')
    await p.net({ fail: '' })
    await p.keys('Escape')
    await p.has('.set-row')
    assert.ok(byName(await saved('one'), 'a1.jpg').focal)
  },
  async leave_save_keeps_failing({ p, open }) {
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.net({ fail: '/focal' })
    await p.keys('Escape')
    await p.has('.toast')
    await p.keys('Escape')
    await p.has('.set-row')
  },
  async next_set({ p, open, at }) {
    await p.click('[data-tour="work-through"]')
    await at('c1.mp4')
    await p.keys('Escape')
    await at('a1.jpg')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.keys('Escape')
    await at('b1.jpg')
    await p.keys('ArrowRight')
    await at('b2.jpg')
    assert.equal(byName(await saved('two'), 'b1.jpg').focal, null, "the last set's focal point was saved to this set")
    assert.ok(byName(await saved('one'), 'a1.jpg').focal)
  },
  async next_set_twice({ p, open, at }) {
    await p.click('[data-tour="work-through"]')
    await at('c1.mp4')
    await p.net({ slow: 200 })
    await p.keys('Escape', 'Escape')
    await sleep(1500)
    await at('a1.jpg')
  },
  async reload_page({ p, open }) {
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.go(WEB)
    await p.has('.set-row')
    await sleep(300)
    assert.ok(byName(await saved('one'), 'a1.jpg').focal, 'the focal point placed before a reload was lost')
  },
  async export_pending({ p, open }) {
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.keys('e')
    await p.has('.export-card')
    await p.until(`/1 JPEG/.test(document.querySelector('.export-card').textContent)`, 'the picture in the export summary')
    assert.ok(byName(await call('/session'), 'a1.jpg').focal)
  },
  async orientation_pending({ p, open }) {
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.keys('o')
    await p.until(`/portrait/.test(document.querySelector('.header-meta .status').textContent)`, 'portrait')
    assert.ok(byName(await saved('one'), 'a1.jpg').focal)
  },

  // ---- keys faster than the server answers
  async fast_enter({ p, open, at }) {
    await open('one')
    await p.net({ slow: 150 })
    await p.keys('Enter', 'Enter', 'Enter')
    await at('a4.jpg')
    const f = focals(await saved('one'))
    assert.deepEqual(Object.values(f).map(Boolean), [true, true, true, false, false])
  },
  async fast_discard({ p, open, at }) {
    await open('one')
    await p.net({ slow: 150 })
    await p.keys('ArrowRight', 'x')
    await sleep(1200)
    assert.deepEqual(names(await saved('one')), ['a1.jpg', 'a3.jpg', 'a4.jpg', 'a5.jpg'])
  },
  async fast_discard_twice({ p, open }) {
    await open('one')
    await p.net({ slow: 150 })
    await p.keys('x', 'x')
    await sleep(1200)
    assert.deepEqual(names(await saved('one')), ['a3.jpg', 'a4.jpg', 'a5.jpg'])
  },
  async fast_arrows({ p, open, at }) {
    await open('one')
    await p.net({ slow: 150 })
    await p.keys('ArrowRight', 'ArrowRight', 'ArrowRight')
    await at('a4.jpg')
  },
  async failed_then_key({ p, open }) {
    await open('one')
    await p.net({ slow: 150, fail: '/navigate' })
    await p.keys('ArrowRight', 'x')
    await sleep(1000)
    assert.equal((await saved('one')).total, 5, 'X discarded the picture → could not leave')
  },
  async fast_preview({ p, open, at, tab }) {
    await setFocals('one', [[0, 200, 200], [1, 200, 200], [2, 200, 200]])
    await open('one')
    await tab('Preview')
    await pan(p)
    await p.net({ slow: 150 })
    await p.keys('Enter', 'ArrowRight', 'Enter', 'ArrowRight')
    await at('a3.jpg')
    const f = focals(await saved('one'))
    assert.notEqual(f['a1.jpg'][0], 200)
    assert.deepEqual([f['a2.jpg'][0], f['a3.jpg'][0]], [200, 200])
  },
  async browser_keys({ p, open }) {
    await open('one')
    await p.keys(['d', 4])
    await sleep(400)
    assert.equal((await call('/session')).total, 5, 'Cmd+D duplicated the picture')
    await p.keys(['x', 2])
    await sleep(400)
    assert.equal((await call('/session')).total, 5, 'Ctrl+X discarded the picture')
  },

  // ---- the next picture takes the discarded one's place
  async discard_in_preview({ p, open, at, tab }) {
    await setFocals('one', [[0, 300, 200], [1, 300, 200], [2, 300, 200]])
    await open('one')
    await tab('Preview')
    await pan(p)
    await p.keys('x')
    await at('a2.jpg')
    await sleep(300)
    await p.keys('ArrowRight')
    await at('a3.jpg')
    assert.equal(byName(await saved('one'), 'a2.jpg').focal[0], 300, "the discarded picture's pan was saved to the next one")
  },
  async hold_then_discard({ p, open, at, tab }) {
    await open('one')
    await tab('Preview')
    await p.has('.hold-control input')
    await p.js(`(() => { const el = document.querySelector('.hold-control input'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, 2); el.dispatchEvent(new Event('input', { bubbles: true })) })()`)
    await p.keys('x')
    await at('a2.jpg')
    await sleep(500)
    assert.equal(byName(await saved('one'), 'a2.jpg').hold_frames ?? null, null, "the discarded picture's length went to the next one")
  },
  async hold_then_leave({ p, open, tab }) {
    await open('one')
    await tab('Preview')
    await p.has('.hold-control input')
    await p.js(`(() => { const el = document.querySelector('.hold-control input'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, 2); el.dispatchEvent(new Event('input', { bubbles: true })) })()`)
    await p.keys('Escape')
    await p.has('.set-row')
    assert.ok(byName(await saved('one'), 'a1.jpg').hold_frames, 'the length set just before Esc was lost')
  },

  async arrange_then_discard({ p, open, tab, at }) {
    await open('one')
    await p.keys('ArrowRight')
    await at('a2.jpg')
    await tab('Arrange')
    await p.click('.arrange-action-cluster [title="Color"]')
    for (let i = 0; i < 100; i += 1) {
      if ((await call('/session')).arrangement_active !== 'original') break
      await sleep(20)
    }
    await sleep(150) // the engine has the new order
    const shown = await p.text('.header-meta h2')
    await p.keys('x')
    await sleep(1500)
    assert.ok(!names(await call('/session')).includes(shown), `X on ${shown} discarded another picture`)
  },

  // ---- clips
  async clip_zoom_then_seek({ p, open }) {
    await setFocals('film', [[0, 160, 90, 0]])
    await open('film')
    await p.wheel(STAGE, [0.5, 0.5], -240)
    await sleep(100)
    await p.mouse('.video-scrubber-track-wrap', [0.5, 0.5])
    await sleep(600)
    const k = byName(await saved('film'), 'c1.mp4').keyframes
    assert.notEqual(k[0].crop_scale, 1, 'the zoom at In was lost when the playhead moved')
    assert.equal(k[1].crop_scale, 1)
  },
  async clip_stills_range({ p, open, at }) {
    await open('film')
    await p.mouse('.video-scrubber-handle.in', [0.5, 0.5], [12, 0.5]) // In dragged along the track
    await p.until(`/^start [1-9]/.test(document.querySelector('.video-scrubber-meta').textContent.trim())`, 'the new In')
    await sleep(300)
    const from = async () => {
      await p.click('.stills-panel button')
      const v = await p.js(`Number(document.querySelector('.stills-section input[type=number]').value)`)
      await p.click('.stills-panel button')
      return v
    }
    assert.equal(await from(), byName(await call('/session'), 'c1.mp4').in_frame, 'the stills start before In')
    await p.keys('x')
    await at('c2.mp4')
    assert.equal(await from(), 0, "the discarded clip's frames were offered for the next clip")
  },
  async clip_keyframe_draft({ p, open, tab }) {
    await setFocals('film', [[0, 160, 90, 0], [0, 160, 90, 15]])
    await open('film')
    await tab('Preview')
    const pick = async (n) => {
      await p.has('.keyframes-panel .facts-toggle')
      if (!await p.js(`!!document.querySelector('[title^="Keyframe ${n} "]')`)) await p.click('.keyframes-panel .facts-toggle')
      await p.has(`[title^="Keyframe ${n} "]`)
      await p.click(`[title^="Keyframe ${n} "]`)
      await sleep(500)
    }
    await pick(1)
    await pan(p)
    await pick(2)
    const k = byName(await saved('film'), 'c1.mp4').keyframes
    assert.notEqual(k[0].focal_x, 160, "the first keyframe's pan was lost when the second was chosen")
    assert.equal(k[1].focal_x, 160)
  },

  // ---- narrow windows
  async action_bar_width({ p, open, tab }) {
    await setFocals('film', [[0, 160, 90, 0]])
    for (let i = 0; i < 9; i += 1) { await call('/duplicate', {}, 'POST'); await call('/navigate', { index: 0 }) }
    await open('film')
    const found = []
    for (const width of [1440, 1320, 1280, 1200, 1100, 1024]) {
      await p.cmd('Emulation.setDeviceMetricsOverride', { width, height: 860, deviceScaleFactor: 1, mobile: false })
      for (const t of ['Original', 'Preview', 'Arrange']) {
        await tab(t)
        await sleep(300)
        found.push(...await p.js(`(() => {
          const els = [...document.querySelectorAll('.action-bar button')].map((e) => [e, e.getBoundingClientRect()]).filter(([, r]) => r.width)
          const out = []
          for (const [e, r] of els) if (r.right > innerWidth + 1) out.push(${width} + ' ${t}: outside: ' + (e.title || e.textContent).slice(0, 40))
          for (let i = 0; i < els.length; i++) for (let j = i + 1; j < els.length; j++) {
            const [a, b] = [els[i][1], els[j][1]]
            if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) out.push(${width} + ' ${t}: ' + [i, j].map((k) => (els[k][0].title || els[k][0].textContent).slice(0, 30)).join(' / '))
          }
          return out
        })()`))
        if (process.env.SHOTS) await p.shot(`${process.env.SHOTS}/bar-${width}-${t}.png`)
      }
    }
    assert.deepEqual(found, [])
  },

  // ---- the player and the opener
  async player_missing_picture({ p, open, tab }) {
    await setFocals('one', [[0, 300, 200], [1, 300, 200], [2, 300, 200]])
    await open('one')
    await tab('Arrange')
    await p.js(`(() => { const f = window.fetch; window.fetch = (u, o) => (String(u).includes('n=a2.jpg') ? Promise.resolve(new Response('', { status: 500 })) : f(u, o)) })()`)
    await p.click('[aria-label="Play the sequence"]')
    await p.has('.sequence-player')
    await p.until(`document.querySelector('.sequence-stage img')?.alt === 'a3.jpg'`, 'the picture after the one that failed', 6000)
  },
  async opener_waits({ p }) {
    // The desktop app shows its window before the engine answers.
    const { identifier } = await p.cmd('Page.addScriptToEvaluateOnNewDocument', { source: 'window.__net.fail = "/"; setTimeout(() => { window.__net.fail = "" }, 1500)' })
    await p.go(WEB)
    await p.has('.set-row', 8000)
    await p.cmd('Page.removeScriptToEvaluateOnNewDocument', { identifier })
  },
}

await main(scenarios, setup)
