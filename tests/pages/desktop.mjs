// The desktop page, driven in a browser. run.mjs calls setup() and one scenario at a time for each engine;
// every scenario gets a page and a working directory of its own (the sets film, one, two and zed).
import assert from 'node:assert/strict'
import { chmodSync, cpSync, existsSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

let count = 0

export async function setup({ browser, config, url, engine }) {
  const call = async (path, body, method = body ? 'POST' : 'GET') => {
    const res = await fetch(`${engine}${path}`, { method, headers: { 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })
    assert.ok(res.ok, `${path}: ${res.status} ${await res.clone().text()}`)
    return res.json()
  }
  count += 1
  const dir = join(config.work, `run-${count}`)
  cpSync(join(config.media, 'sets'), dir, { recursive: true })
  await call('/session', null, 'DELETE')
  await call('/workdir/open', { path: dir })
  await call('/prefs', { target_width: 1280, target_height: 720 }) // new sets take the size used last

  const p = await browser.page()
  await p.go(url)
  await p.has('.set-row')
  const open = async (name) => {
    await p.click(`.set-open[title="Open ${name}"]`)
    await p.has('.tabs')
    await p.until('document.querySelector(".stage-photo img")?.complete', 'the picture')
  }
  const at = (name) => p.until(`document.querySelector('.header-meta h2')?.textContent === ${JSON.stringify(name)}`, name)
  const tab = async (label) => {
    const button = `[...document.querySelectorAll('.tabs button')].find((b) => b.textContent === ${JSON.stringify(label)})`
    await p.js(`${button}.click()`)
    await p.until(`${button}.getAttribute('aria-selected') === 'true'`, label)
  }
  /** The saved state of a set, read through a fresh session (as after closing and coming back). */
  const saved = async (name) => (await call('/workdir/open-set', { name })).session
  /** Focal points set before the page opens the set: [index, x, y, frame of a clip]. */
  const setFocals = async (name, list) => {
    await call('/workdir/open-set', { name })
    for (const [index, x, y, frame] of list) await call('/focal', { index, x, y, ...(frame != null && { keyframe_frame: frame }) })
    await call('/navigate', { index: 0 })
  }
  /** Preview: pan the picture (a draft until Enter). */
  const pan = async (to = [0.35, 0.5]) => {
    await p.has('.preview-frame.interactive:not(.is-loading)')
    await p.mouse('.preview-base', [0.5, 0.5], to)
  }
  /** Preview: choose a clip's keyframe by its number. */
  const pick = async (n) => {
    const chip = `[title^="Keyframe ${n} "]`
    await p.has('.keyframes-panel .facts-toggle')
    if (!await p.js(`!!document.querySelector('${chip}')`)) await p.click('.keyframes-panel .facts-toggle')
    await p.has(chip)
    await p.click(chip)
    await p.idle()
  }
  /** Preview: this picture's own length, as with the slider. */
  const setHold = async () => {
    await p.has('.hold-control input')
    await p.js(`(() => { const el = document.querySelector('.hold-control input'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, 2); el.dispatchEvent(new Event('input', { bubbles: true })) })()`)
  }
  /** The page as in the desktop app's window: another origin than its engine, which it has to itself. */
  const appWindow = async (own = {}) => {
    const { parent } = await call('/health')
    const { identifier } = await p.cmd('Page.addScriptToEvaluateOnNewDocument', { source: `
      window.fpaEngine = ${JSON.stringify({ port: Number(new URL(engine).port), parent, ...own })}
      window.__TAURI_INTERNALS__ = { invoke: async () => 0, transformCallback: () => 0, metadata: { currentWindow: { label: 'main' }, currentWebview: { label: 'main' } } }
      window.__TAURI_EVENT_PLUGIN_INTERNALS__ = { unregisterListener() {} }` })
    await p.go(url.replace('127.0.0.1', 'localhost'))
    return () => p.cmd('Page.removeScriptToEvaluateOnNewDocument', { identifier })
  }
  return { p, url, engine, call, open, at, tab, saved, setFocals, pan, pick, setHold, appWindow }
}

const STAGE = '.stage-overlay'
const focals = (s) => Object.fromEntries(s.images.map((im) => [im.filename, im.focal]))
const byName = (s, name) => s.images.find((im) => im.filename === name)
const names = (s) => s.images.map((im) => im.filename)

/** What of an open popover cannot be seen: outside the window, cut by something it sits in, or under something. */
const CUT = `(() => {
  const el = [...document.querySelectorAll('.facts-panel, .menu, .video-kf-popover')].pop()
  if (!el) return 'nothing opened'
  const r = el.getBoundingClientRect()
  let [l, t, w, b] = [0, 0, innerWidth, innerHeight]
  for (let e = el.parentElement; e && getComputedStyle(el).position !== 'fixed'; e = e.parentElement) {
    const { overflowX: x, overflowY: y } = getComputedStyle(e)
    if (x === 'visible' && y === 'visible') continue
    const c = e.getBoundingClientRect()
    l = Math.max(l, c.left); t = Math.max(t, c.top); w = Math.min(w, c.right); b = Math.min(b, c.bottom)
  }
  const cut = { left: l - r.left, top: t - r.top, right: r.right - w, bottom: r.bottom - b }
  const bad = Object.entries(cut).filter(([, n]) => n > 1).map(([side, n]) => side + ' ' + Math.round(n))
  for (let i = 1; i < 12 && !bad.length; i += 1) for (let k = 1; k < 12 && !bad.length; k += 1) {
    const over = document.elementFromPoint(r.left + r.width * i / 12, r.top + r.height * k / 12)
    if (over && !el.contains(over)) bad.push('covered by ' + (over.title || over.className || over.tagName))
  }
  return bad.join(', ')
})()`

const COLORS = { 'a1.jpg': [200, 60, 60], 'a2.jpg': [60, 200, 60], 'a3.jpg': [60, 60, 200], 'a4.jpg': [200, 200, 60], 'a5.jpg': [60, 200, 200] }
/** Arrange: for every place [the name it stands for, the picture seen there]. */
const cells = async (p) => {
  await p.until(`[...document.querySelectorAll('.thumb img')].every((i) => i.complete)`, 'the thumbnails')
  const seen = await p.js(`[...document.querySelectorAll('.thumb img')].map((im) => {
    const c = document.createElement('canvas'); c.width = c.height = 1
    const g = c.getContext('2d'); if (im.naturalWidth) g.drawImage(im, im.naturalWidth / 2, im.naturalHeight / 2, 1, 1, 0, 0, 1, 1)
    return [im.alt, [...g.getImageData(0, 0, 1, 1).data]]
  })`)
  const off = (a, b) => Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]) + Math.abs(a[2] - b[2])
  return seen.map(([alt, px]) => [alt, px[3] ? Object.keys(COLORS).sort((a, b) => off(px, COLORS[a]) - off(px, COLORS[b]))[0] : 'nothing'])
}
/** Drag one thumbnail onto another, as fast as the page takes it. */
const dragThumb = async (p, from, to) => {
  const [a, b] = await p.js(`[${JSON.stringify(from)}, ${JSON.stringify(to)}].map((n) => { const r = document.querySelector('.thumb img[alt="' + n + '"]').closest('.thumb').getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 } })`)
  const mouse = (type, at, buttons) => p.cmd('Input.dispatchMouseEvent', { type, ...at, button: buttons === undefined ? 'none' : 'left', buttons: buttons || 0, clickCount: 1 })
  await mouse('mouseMoved', a)
  await mouse('mousePressed', a, 1)
  for (let i = 1; i <= 6; i += 1) await mouse('mouseMoved', { x: a.x + ((b.x - a.x) * i) / 6, y: a.y + ((b.y - a.y) * i) / 6 }, 1)
  await p.js('new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)))')
  await mouse('mouseReleased', b, 0)
  await p.js('new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)))')
}
const GRID = `[...document.querySelectorAll('.thumb img')].map((i) => i.alt)`
/** Notes every order the grid shows. */
const WATCH = `(() => { window.__orders = [${GRID}.join()]; new MutationObserver(() => { const now = ${GRID}.join(); if (now !== window.__orders.at(-1)) window.__orders.push(now) }).observe(document.querySelector('.grid'), { childList: true, subtree: true }) })()`

export const scenarios = {
  // ---- popovers stay inside the window
  async popovers_in_view({ p, open, tab }) {
    const cut = []
    const look = async (where) => {
      const n = await p.js(`(window.__pop = [...document.querySelectorAll('button[aria-expanded="false"]:not(:disabled)')].filter((b) => b.offsetWidth)).length`)
      for (let i = 0; i < n; i += 1) {
        const name = await p.js(`(() => { const b = window.__pop[${i}]; b.click(); return b.title || b.textContent })()`)
        await p.after(30)
        const bad = await p.js(CUT)
        if (bad) cut.push(`${where}, ${name}: ${bad}`)
        await p.keys('Escape')
        await p.after(30)
      }
    }
    for (const [width, height] of [[1440, 900], [1024, 700], [800, 560]]) {
      await p.cmd('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false })
      await look(`${width}, sets`)
      await open('film')
      for (const view of ['Original', 'Preview', 'Arrange']) {
        await tab(view)
        await p.idle()
        await look(`${width}, ${view}`)
      }
      await tab('Original')
      await p.mouse(STAGE, [0.5, 0.5])
      await p.idle()
      for (const end of ['in', 'out']) { // the clip's first and last keyframe, at the ends of the bar
        await p.mouse(`.video-scrubber-handle.${end}`, [0.5, 0.5])
        await p.has('.video-kf-popover')
        await p.idle()
        const bad = await p.js(CUT)
        if (bad) cut.push(`${width}, keyframe at ${end}: ${bad}`)
      }
      await p.keys('Escape')
      await p.has('.set-row')
    }
    assert.deepEqual(cut, [])
  },
  // ---- edits around a clip that plays
  async clip_pause_then_click({ p, open, saved }) {
    await open('film')
    await p.mouse(STAGE, [0.5, 0.5])
    await p.idle()
    const before = JSON.stringify(byName(await saved('film'), 'c1.mp4').keyframes.map((k) => [k.focal_x, k.focal_y]))
    await p.go(await p.js('location.href'))
    await p.has('.set-row')
    await open('film')
    // The paused frame's own picture comes late, as with a real clip.
    await p.js(`(() => { const d = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, 'complete')
      Object.defineProperty(HTMLImageElement.prototype, 'complete', { get() { return window.__late && this.classList.contains('full') ? false : d.get.call(this) } }) })()`)
    await p.click('.video-scrubber-row button')
    await p.until(`!!document.querySelector('.video-scrubber-row [aria-pressed="true"]')`, 'playing')
    await p.after(300)
    await p.js('window.__late = true')
    await p.mouse(STAGE, [0.5, 0.5]) // pauses
    await p.until(`!document.querySelector('.video-scrubber-row [aria-pressed="true"]')`, 'the pause')
    await p.mouse(STAGE, [0.6, 0.6])
    await p.idle()
    await p.js('window.__late = false')
    const after = JSON.stringify(byName(await saved('film'), 'c1.mp4').keyframes.map((k) => [k.focal_x, k.focal_y]))
    assert.equal(after, before, 'a click with no picture there was saved')
  },
  async clip_home_while_playing({ p, open, saved }) {
    await open('film')
    await p.mouse(STAGE, [0.3, 0.3])
    await p.idle()
    await p.click('.video-scrubber-row button')
    await p.after(400)
    await p.keys('h')
    await p.until(`!document.querySelector('.video-scrubber-row [aria-pressed="true"]')`, 'the pause')
    await p.idle()
    await p.after(100)
    await p.keys('Escape')
    await p.has('.set-row')
    const kfs = byName(await saved('film'), 'c1.mp4').keyframes
    assert.ok(kfs.some((k) => Math.abs(k.focal_x - 160) < 2), `Home was lost: ${JSON.stringify(kfs.map((k) => [k.frame, k.focal_x]))}`)
  },
  // ---- a clip plays at its own speed, in Original and in Preview, and stays where it is paused
  async clip_plays({ p, open, tab, saved }) {
    await p.js(`(() => { const draw = CanvasRenderingContext2D.prototype.drawImage; window.__frames = []
      CanvasRenderingContext2D.prototype.drawImage = function (image, ...a) { if (image instanceof ImageBitmap && image !== window.__last) { window.__last = image; window.__frames.push(performance.now()) } return draw.call(this, image, ...a) } })()`)
    const plays = async (button) => {
      await p.js('window.__frames = []')
      await p.click(`${button}[aria-label="Play"], ${button}[title^="Play"]`)
      await p.until('window.__frames.length > 45', 'more than one round of the clip') // it has 30 frames
      const fps = await p.js('(() => { const f = window.__frames; return (f.length - 1) * 1000 / (f[f.length - 1] - f[0]) })()')
      assert.ok(fps > 10 && fps < 40, `${fps} frames a second, not 30`) // (a busy computer leaves some out)
      await p.click(`${button}[title^="Pause"]`)
      await p.idle()
      const n = await p.js('window.__frames.length')
      await p.after(150)
      assert.equal(await p.js('window.__frames.length'), n, 'it went on after Pause')
    }
    await open('film')
    await p.mouse(STAGE, [0.3, 0.5])
    await p.idle()
    await plays('.video-scrubber-row button')
    await tab('Preview')
    await p.has('.preview-frame.interactive:not(.is-loading)')
    await plays('.preview-toolbar-right button')
    const { work_frame: at } = byName(await saved('film'), 'c1.mp4')
    assert.ok(at >= 0 && at < 30)
  },
  async discard_a_playing_clip({ p, open, tab, saved }) {
    await p.js(`(() => { const draw = CanvasRenderingContext2D.prototype.drawImage; window.__frames = 0
      CanvasRenderingContext2D.prototype.drawImage = function (image, ...a) { if (image instanceof ImageBitmap) window.__frames += 1; return draw.call(this, image, ...a) } })()`)
    await open('film')
    await p.mouse(STAGE, [0.5, 0.5])
    await p.idle()
    await tab('Preview')
    await p.has('.preview-frame.interactive:not(.is-loading)')
    await p.click('.preview-toolbar-right button[title^="Play"]')
    await p.until('window.__frames > 3', 'the clip plays')
    await p.keys('x')
    await p.until(`!document.querySelector('button[title^="Pause"]')`, 'the pause')
    await p.idle()
    const drawn = await p.js('window.__frames')
    await p.after(200)
    assert.equal(await p.js('window.__frames'), drawn, 'it still plays')
    assert.ok(!byName(await saved('film'), 'c1.mp4'))
    assert.equal(await p.js(`document.querySelector('.toast[role="alert"]')?.textContent || ''`), '')
  },
  // ---- leaving with an edit not saved yet
  async leave_original({ p, open, saved }) {
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.keys('Escape')
    await p.has('.set-row')
    assert.ok(byName(await saved('one'), 'a1.jpg').focal, 'the focal point placed before Esc was lost')
  },
  async leave_preview({ p, open, tab, saved, setFocals, pan }) {
    await setFocals('one', [[0, 200, 200]])
    await open('one')
    await tab('Preview')
    await pan()
    await p.click('[data-tour="done"]')
    await p.has('.set-row')
    assert.notEqual(byName(await saved('one'), 'a1.jpg').focal[0], 200, 'the framing changed before Done was lost')
  },
  async leave_save_fails({ p, open, saved }) {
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
  /** The engine is gone altogether: a message first, then the way out. */
  async leave_engine_down({ p, open }) {
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.net({ fail: '/' })
    await p.keys('Escape')
    await p.has('.toast')
    await p.keys('Escape')
    await p.has('.opener-body')
  },
  async next_set({ p, at, saved }) {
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
  async next_set_twice({ p, at }) {
    await p.click('[data-tour="work-through"]')
    await at('c1.mp4')
    await p.net({ slow: 200 })
    await p.keys('Escape', 'Escape')
    await at('a1.jpg')
    await p.idle()
    await at('a1.jpg')
  },
  async reload_page({ p, url, open, saved }) {
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.go(url)
    await p.has('.set-row')
    await p.until(async () => byName(await saved('one'), 'a1.jpg').focal, 'the focal point placed before a reload')
  },
  /** Closed while X, Del or Reset is on its way: what it was to remove must not be saved again. */
  async reload_while_dropping({ p, url, call, open }) {
    for (const [key, what] of [['x', 'the picture after the discarded one'], ['Delete', 'a focal point just cleared']]) {
      await open('one')
      await p.mouse(STAGE, [0.4, 0.4])
      await p.net({ late: 60000 }) // done in the engine, the answer still to come
      await p.keys(key)
      await p.until('window.__net.answered', 'the engine to do it')
      await p.go(url)
      await p.has('.set-row')
      await p.idle()
      assert.deepEqual(focals(await call('/session')), Object.fromEntries((await call('/session')).images.map((im) => [im.filename, null])), `closing saved the edit to ${what}`)
    }
  },
  /** The desktop app asks for this before it stops the engine: once it is answered, everything is saved. */
  async close_app({ p, call, open, tab, setFocals, pan, setHold }) {
    await setFocals('one', [[0, 200, 200]])
    await open('one')
    await tab('Preview')
    await pan() // a draft until Enter
    await setHold() // saved a quarter of a second later by itself
    await p.net({ slow: 200 })
    await p.js('window.fpaBeforeClosing()')
    const first = byName(await call('/session'), 'a1.jpg')
    assert.notEqual(first.focal[0], 200, 'the framing changed before closing was lost')
    assert.ok(first.hold_frames, 'the length set before closing was lost')
  },
  /** Enter just before closing: both of its steps are done, saving and going to the next picture. */
  async close_app_after_enter({ p, call, open }) {
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.net({ slow: 200 })
    await p.keys('Enter')
    await p.js('window.fpaBeforeClosing()')
    const now = await call('/session')
    assert.ok(byName(now, 'a1.jpg').focal)
    assert.equal(now.images[now.current_idx].filename, 'a2.jpg', 'Enter had only half happened')
  },
  /** Closing while X is on its way: the edit it drops is not saved. */
  async close_app_while_dropping({ p, call, open }) {
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.net({ late: 600 }) // done in the engine, the answer still to come
    await p.keys('x')
    await p.until('window.__net.answered', 'the engine to do it')
    await p.js('window.fpaBeforeClosing()')
    const now = await call('/session')
    assert.ok(!byName(now, 'a1.jpg'))
    assert.deepEqual(Object.values(focals(now)), [null, null, null, null], 'the edit was saved to the next picture')
  },
  /** An engine that is gone, or nothing to save: the answer comes at once. */
  async close_app_nothing_to_wait_for({ p, open }) {
    await p.js('window.fpaBeforeClosing()')
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.net({ fail: '/' })
    await p.js('window.fpaBeforeClosing()')
  },
  /** Only looking, on every tab and through a clip's keyframes, writes nothing. */
  async only_looked({ p, open, at, tab, setFocals, pick }) {
    await setFocals('film', [[0, 160, 90, 0], [0, 100, 60, 15], [0, 200, 90, 29]])
    await open('film')
    await p.mouse('.video-scrubber-track-wrap', [0.3, 0.5])
    await p.idle()
    await p.click('.video-kf-marker')
    await p.idle()
    await p.mouse('.video-scrubber-handle.out', [0.5, 0.5])
    await p.idle()
    await tab('Preview')
    for (const n of [1, 2, 3, 2]) await pick(n)
    await p.keys(' ')
    await p.until('window.__net.log.length', 'play')
    await p.after(300)
    await p.keys(' ', 'c', 'g', 'n')
    await p.idle()
    await tab('Original')
    await p.keys('ArrowRight', 'ArrowRight', 'ArrowLeft', 'p', 'c', 'p', 'a', 'a')
    await at('c2.mp4')
    await p.keys('Escape')
    await p.has('.set-row')
    const wrote = (await p.log()).filter((l) => /^(POST|DELETE) .*\/(focal|framing|confirm|keyframe)/.test(l))
    assert.deepEqual(wrote, [])
  },
  async export_pending({ p, call, open }) {
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.keys('e')
    await p.has('.export-card')
    await p.until(`/1 JPEG/.test(document.querySelector('.export-card').textContent)`, 'the picture in the export summary')
    assert.ok(byName(await call('/session'), 'a1.jpg').focal)
  },
  async orientation_pending({ p, open, saved }) {
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.keys('o')
    await p.until(`/portrait/.test(document.querySelector('.header-meta .status').textContent)`, 'portrait')
    assert.ok(byName(await saved('one'), 'a1.jpg').focal)
  },

  /** A sort still running when its set is left: its answer must not put that set back on the screen. */
  async leave_while_sorting({ p, open, at, tab }) {
    await open('one')
    await tab('Arrange')
    await p.net({ late: 1500 })
    await p.click('.arrange-action-cluster [title="Color"]')
    await p.until('window.__net.answered', 'the sort')
    await p.net({ late: 0 })
    await p.keys('Escape')
    await p.has('.set-row')
    await open('two')
    await at('b1.jpg')
    await p.until('window.__net.told > 0', "the sort's answer")
    await p.after(200)
    assert.equal(await p.text('.header-meta h2'), 'b1.jpg', 'the set left came back on the screen')
  },

  /** The same for a clip's focal point that is saved slowly. */
  async leave_while_saving({ p, open, at }) {
    await open('film')
    await p.net({ late: 1500 })
    await p.mouse(STAGE, [0.4, 0.4])
    await p.until('window.__net.answered', 'the save')
    await p.net({ late: 0 })
    await p.keys('Escape')
    await p.has('.set-row')
    await open('two')
    await at('b1.jpg')
    await p.after(1600)
    assert.equal(await p.text('.header-meta h2'), 'b1.jpg', 'the set left came back on the screen')
  },

  /** Another set opened in a second window: what is done here must not land on its pictures. */
  async second_window({ p, call, open, saved }) {
    await open('one')
    await call('/workdir/open-set', { name: 'two' }) // the second window
    await p.mouse(STAGE, [0.4, 0.4])
    await p.keys('Enter')
    await p.has('.toast')
    assert.match(await p.text('.toast'), /two was opened in another window/)
    await p.keys('x')
    await p.idle()
    const there = await call('/session')
    assert.equal(there.total, 5, 'X discarded a picture of the set in the other window')
    assert.ok(there.images.every((im) => !im.focal), 'the focal point went to the set in the other window')
    await p.keys('Escape')
    await p.until(`/Leave again/.test(document.querySelector('.toast')?.textContent)`, 'what is not saved')
    await p.keys('Escape')
    await p.has('.set-row')
    assert.equal((await call('/session')).total, 5, 'leaving closed the set in the other window')
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.keys('Enter')
    await p.idle()
    assert.ok(byName(await saved('one'), 'a1.jpg').focal)
  },
  /** A tall size (4:5, as the phone sends): "Portrait" is upright, on the button, in the header and in the file. */
  async export_tall_size({ p, call, open, setFocals }) {
    await setFocals('one', [[0, 200, 200]])
    await call('/session/target', { target_width: 1080, target_height: 1350 })
    await open('one')
    await p.until(`/portrait · 1080×1350/.test(document.querySelector('.header-meta .status').textContent)`, 'the shape in the header')
    await p.keys('e')
    await p.has('.export-card')
    await p.clickText('.export-card button', 'Portrait')
    await p.until(`/Export complete/.test(document.querySelector('.export-card').textContent)`, 'the export')
    const { width, height } = await call('/session').then(async (s) => JSON.parse(readFileSync(join(s.output_folder, 'fpa_export.json'), 'utf8')))
      .then((r) => ({ width: r.target_width, height: r.target_height }))
    assert.deepEqual([width, height], [1080, 1350])
  },
  /** Two pictures that cannot be read: the message says which. */
  async export_missing_pictures({ p, call, open, setFocals }) {
    await setFocals('one', [[0, 200, 200], [1, 200, 200], [2, 200, 200]])
    await open('one')
    const { input_folder: folder } = await call('/session')
    for (const name of ['a2.jpg', 'a3.jpg']) rmSync(join(folder, name))
    await p.keys('e')
    await p.has('.export-card')
    await p.clickText('.export-card button', 'Landscape')
    await p.until(`/Export complete/.test(document.querySelector('.export-card').textContent)`, 'the export')
    assert.match(await p.text('.export-card .error'), /2 not exported.*a2\.jpg: .*a3\.jpg: /)
  },
  /** Exported upright, then Stay: the page shows the set as the engine has it, upright. */
  async export_turned_then_stay({ p, call, open, setFocals }) {
    await setFocals('one', [[0, 200, 200]])
    await open('one')
    await p.keys('e')
    await p.has('.export-card')
    await p.clickText('.export-card button', 'Portrait')
    await p.until(`/Export complete/.test(document.querySelector('.export-card').textContent)`, 'the export')
    await p.clickText('.export-card button', 'Stay')
    await p.gone('.export-card')
    assert.equal((await call('/session')).alignment_mode, 'portrait')
    assert.match(await p.text('.header-meta .status'), /portrait/, 'the page still shows the old shape')
  },

  // ---- keys faster than the server answers
  /** Keys typed after Esc were meant for the set being left. */
  async keys_after_leaving({ p, call, at }) {
    await p.click('[data-tour="work-through"]')
    await at('c1.mp4')
    await p.net({ slow: 300 })
    await p.keys('ArrowRight', 'Escape', 'x')
    await at('a1.jpg')
    await p.idle()
    assert.equal((await call('/session')).total, 5, 'X typed in the last set discarded a picture of the next one')
  },
  /** One request that is never answered must not take the keyboard with it. */
  async hung_request({ p, open, at }) {
    await p.timers({ 10000: 500 })
    await open('one')
    await p.net({ hang: '/navigate' })
    await p.keys('ArrowRight', 'x')
    await p.has('.toast')
    await p.net({ hang: '' })
    await p.keys('ArrowRight')
    await at('a2.jpg')
    await p.keys('Escape')
    await p.has('.set-row')
  },
  /** Leaving while the save is never answered: the same message as for one that fails. */
  async hung_leave({ p, open }) {
    await p.timers({ 10000: 500 })
    await open('one')
    await p.mouse(STAGE, [0.4, 0.4])
    await p.net({ hang: '/focal' })
    await p.click('[data-tour="done"]')
    await p.has('.toast')
    await p.click('[data-tour="done"]')
    await p.has('.set-row')
  },
  /** The engine is stuck for a while and someone presses X again and again: one picture goes. */
  async impatient_discard({ p, open, saved }) {
    await open('one')
    await p.net({ slow: 4000 })
    await p.keys('x')
    await p.js('new Promise((ok) => setTimeout(ok, 2200))')
    await p.keys('x', 'x')
    await p.idle()
    assert.equal((await saved('one')).total, 4)
  },
  async fast_enter({ p, open, at, saved }) {
    await open('one')
    await p.net({ slow: 150 })
    await p.keys('Enter', 'Enter', 'Enter')
    await at('a4.jpg')
    const f = focals(await saved('one'))
    assert.deepEqual(Object.values(f).map(Boolean), [true, true, true, false, false])
  },
  async fast_discard({ p, open, saved }) {
    await open('one')
    await p.net({ slow: 150 })
    await p.keys('ArrowRight', 'x')
    await p.idle()
    assert.deepEqual(names(await saved('one')), ['a1.jpg', 'a3.jpg', 'a4.jpg', 'a5.jpg'])
  },
  async fast_discard_twice({ p, open, saved }) {
    await open('one')
    await p.net({ slow: 150 })
    await p.keys('x', 'x')
    await p.idle()
    assert.deepEqual(names(await saved('one')), ['a3.jpg', 'a4.jpg', 'a5.jpg'])
  },
  async fast_arrows({ p, open, at }) {
    await open('one')
    await p.net({ slow: 150 })
    await p.keys('ArrowRight', 'ArrowRight', 'ArrowRight')
    await at('a4.jpg')
  },
  async failed_then_key({ p, open, saved }) {
    await open('one')
    await p.net({ slow: 150, fail: '/navigate' })
    await p.keys('ArrowRight', 'x')
    await p.idle()
    assert.equal((await saved('one')).total, 5, 'X discarded the picture → could not leave')
  },
  async fast_preview({ p, open, at, tab, saved, setFocals, pan }) {
    await setFocals('one', [[0, 200, 200], [1, 200, 200], [2, 200, 200]])
    await open('one')
    await tab('Preview')
    await pan()
    await p.net({ slow: 150 })
    await p.keys('Enter', 'ArrowRight', 'Enter', 'ArrowRight')
    await at('a3.jpg')
    const f = focals(await saved('one'))
    assert.notEqual(f['a1.jpg'][0], 200)
    assert.deepEqual([f['a2.jpg'][0], f['a3.jpg'][0]], [200, 200])
  },
  async browser_keys({ p, call, open }) {
    await open('one')
    await p.keys(['d', 4])
    await p.idle()
    assert.equal((await call('/session')).total, 5, 'Cmd+D duplicated the picture')
    await p.keys(['x', 2])
    await p.idle()
    assert.equal((await call('/session')).total, 5, 'Ctrl+X discarded the picture')
  },

  /** From one picture to the next the frame keeps its size while the picture loads. */
  async preview_keeps_size({ p, open, at, tab, setFocals }) {
    await setFocals('one', [[0, 300, 200], [1, 300, 200], [2, 300, 200], [3, 300, 200]])
    await open('one')
    await tab('Preview')
    await p.has('.preview-frame.interactive:not(.is-loading)')
    await p.still('.preview-frame canvas')
    await p.js(`(() => { window.__sizes = new Set(); const look = () => { const r = document.querySelector('.preview-frame canvas')?.getBoundingClientRect(); if (r) window.__sizes.add([Math.round(r.width), Math.round(r.height)].join('x')); requestAnimationFrame(look) }; look() })()`)
    for (const n of ['a2.jpg', 'a3.jpg', 'a4.jpg']) { await p.keys('ArrowRight'); await at(n); await p.idle() }
    assert.equal(await p.js('window.__sizes.size'), 1, `the frame jumps: ${await p.js('[...window.__sizes].join(", ")')}`)
  },

  // ---- the next picture takes the discarded one's place
  async discard_in_preview({ p, open, at, tab, saved, setFocals, pan }) {
    await setFocals('one', [[0, 300, 200], [1, 300, 200], [2, 300, 200]])
    await open('one')
    await tab('Preview')
    await pan()
    await p.keys('x')
    await at('a2.jpg')
    await p.idle()
    await p.keys('ArrowRight')
    await at('a3.jpg')
    assert.equal(byName(await saved('one'), 'a2.jpg').focal[0], 300, "the discarded picture's pan was saved to the next one")
  },
  async hold_then_discard({ p, open, at, tab, saved, setHold }) {
    await open('one')
    await tab('Preview')
    await setHold()
    await p.keys('x')
    await at('a2.jpg')
    await p.after(250)
    assert.equal(byName(await saved('one'), 'a2.jpg').hold_frames ?? null, null, "the discarded picture's length went to the next one")
  },
  /** The slider is saving by itself when X comes: the two must not cross in the engine. */
  async hold_saving_then_discard({ p, open, at, tab, saved, setHold }) {
    await open('one')
    await tab('Preview')
    await p.net({ slow: 600, match: '/framing' })
    await setHold()
    await p.until(`window.__net.log.some((l) => l.includes('/framing'))`, 'the slider to save')
    await p.keys('x')
    await at('a2.jpg')
    await p.idle()
    assert.equal(byName(await saved('one'), 'a2.jpg').hold_frames ?? null, null, "the discarded picture's length went to the next one")
  },
  async hold_then_leave({ p, open, tab, saved, setHold }) {
    await open('one')
    await tab('Preview')
    await setHold()
    await p.keys('Escape')
    await p.has('.set-row')
    assert.ok(byName(await saved('one'), 'a1.jpg').hold_frames, 'the length set just before Esc was lost')
  },

  async hold_save_fails({ p, open, tab, saved, setHold }) {
    await open('one')
    await tab('Preview')
    await p.net({ fail: '/framing' })
    await p.timers({ 250: 600000 }) // Esc comes before the slider saves by itself
    await setHold()
    await p.keys('Escape')
    await p.has('.toast')
    assert.ok(await p.js('!!document.querySelector(".tabs")'), 'left the set although the length could not be saved')
    await p.net({ fail: '' })
    await p.keys('Escape')
    await p.has('.set-row')
    assert.ok(byName(await saved('one'), 'a1.jpg').hold_frames, 'the length was not saved by leaving again')
  },
  /** Left without the length: it must not go to the picture of the same name in the next set. */
  async hold_next_set({ p, call, at, tab, setHold }) {
    await p.click('[data-tour="work-through"]')
    await at('c1.mp4')
    await p.keys('Escape')
    await at('a1.jpg')
    await p.keys('Escape')
    await at('b1.jpg')
    await tab('Preview')
    await p.net({ fail: '/framing' })
    await p.timers({ 250: 600000 }) // Esc comes before the slider saves by itself
    await setHold()
    await p.keys('Escape')
    await p.has('.toast')
    await p.js('window.__net.log.length = 0; window.__net.fail = ""; window.__net.hang = "/framing"; 0')
    await p.timers({ 10000: 500 })
    await p.keys('Escape')
    await p.until(async () => (await call('/session')).total === 1, 'the next set')
    await p.js('new Promise((ok) => setTimeout(ok, 300))') // not idle(): one request never ends
    assert.equal((await p.log()).filter((l) => l.includes('/framing')).length, 1, 'the length was sent for the next set')
  },
  async hold_save_keeps_failing({ p, open, tab, setHold }) {
    await open('one')
    await tab('Preview')
    await p.net({ fail: '/framing' })
    await p.timers({ 250: 600000 }) // Esc comes before the slider saves by itself
    await setHold()
    await p.keys('Escape')
    await p.has('.toast')
    await p.keys('Escape')
    await p.has('.set-row')
  },

  async arrange_then_discard({ p, call, open, at, tab }) {
    await open('one')
    await p.keys('ArrowRight')
    await at('a2.jpg')
    await tab('Arrange')
    await p.click('.arrange-action-cluster [title="Color"]')
    await p.until('window.__net.told === 1', 'the new order') // the engine has it and told so
    await p.js('new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(ok))))')
    const shown = await p.text('.header-meta h2')
    await p.keys('x')
    await p.idle()
    assert.ok(!names(await call('/session')).includes(shown), `X on ${shown} discarded another picture`)
  },

  /** One drag, and an engine that takes a moment: no picture is shown twice. */
  async one_drag({ p, open, tab }) {
    await open('one')
    await tab('Arrange')
    await p.idle()
    await p.net({ slow: 500, match: '/order' })
    await dragThumb(p, 'a1.jpg', 'a4.jpg')
    await p.idle()
    assert.deepEqual(await cells(p), ['a2.jpg', 'a3.jpg', 'a4.jpg', 'a1.jpg', 'a5.jpg'].map((n) => [n, n]))
  },
  /** Drags faster than the engine answers: every place shows its own picture, and the order shown last is the one saved. */
  async fast_drags({ p, open, tab, saved, setFocals }) {
    await setFocals('one', [[0, 300, 200], [1, 300, 200], [2, 300, 200], [3, 300, 200], [4, 300, 200]])
    await p.go(await p.js('location.href'))
    await p.has('.set-row')
    await open('one')
    await tab('Arrange')
    let order = ['a1.jpg', 'a2.jpg', 'a3.jpg', 'a4.jpg', 'a5.jpg']
    for (const view of ['Original view', 'Aligned view']) {
      await p.click(`[aria-label="${view}"]`)
      await p.idle()
      await p.js(WATCH)
      await p.net({ slow: 500, match: '/order' })
      const steps = [order.join()]
      for (const [from, to] of [[0, 4], [1, 3], [4, 0], [2, 1]]) {
        const [a, b] = [order[from], order[to]]
        await dragThumb(p, a, b)
        order = order.filter((n) => n !== a)
        order.splice(to, 0, a)
        steps.push(order.join())
      }
      await p.idle()
      assert.deepEqual(await cells(p), order.map((n) => [n, n]), view)
      assert.deepEqual(await p.js('window.__orders'), steps, `${view}: an older order came back for a moment`)
    }
    assert.deepEqual(names(await saved('one')), order)
  },
  /** The order an answer brings is older than the one shown: a picture was chosen just before the drag. */
  async click_then_drag({ p, call, open, tab, saved }) {
    await open('one')
    await tab('Arrange')
    await p.js(WATCH)
    await p.net({ slow: 400, match: '/navigate' })
    await p.click('.thumb:nth-child(3)')
    await dragThumb(p, 'a1.jpg', 'a5.jpg')
    await p.idle()
    assert.equal(await p.text('.header-meta h2'), 'a3.jpg')
    assert.deepEqual(await p.js('window.__orders'), ['a1.jpg,a2.jpg,a3.jpg,a4.jpg,a5.jpg', 'a2.jpg,a3.jpg,a4.jpg,a5.jpg,a1.jpg'])
    assert.equal((await call('/session')).current_idx, 1)
    assert.deepEqual(names(await saved('one')), ['a2.jpg', 'a3.jpg', 'a4.jpg', 'a5.jpg', 'a1.jpg'])
  },
  /** Discards go by position: the one pointed at goes, also before the engine has the new order. */
  async drag_then_discard({ p, open, tab, saved }) {
    await open('one')
    await tab('Arrange')
    await p.net({ slow: 500, match: '/order' })
    await dragThumb(p, 'a1.jpg', 'a5.jpg')
    await p.js(`document.querySelector('.thumb img[alt="a3.jpg"]').dispatchEvent(new PointerEvent('pointerdown', { button: 1, shiftKey: true, bubbles: true, cancelable: true }))`)
    await p.idle()
    assert.deepEqual(names(await saved('one')), ['a2.jpg', 'a4.jpg', 'a5.jpg', 'a1.jpg'])
  },
  /** The new order is not saved: the page shows the saved one again, and what was asked by position meanwhile is not done. */
  async drag_not_saved({ p, open, tab, saved }) {
    await open('one')
    await tab('Arrange')
    await p.net({ slow: 300, match: '/order', fail: '/order' })
    await dragThumb(p, 'a1.jpg', 'a5.jpg')
    await p.js(`document.querySelector('.thumb img[alt="a3.jpg"]').dispatchEvent(new PointerEvent('pointerdown', { button: 1, shiftKey: true, bubbles: true, cancelable: true }))`)
    await p.has('.toast')
    await p.idle()
    const all = ['a1.jpg', 'a2.jpg', 'a3.jpg', 'a4.jpg', 'a5.jpg']
    assert.deepEqual(await cells(p), all.map((n) => [n, n]))
    assert.deepEqual(names(await saved('one')), all)
  },
  /** An order that is never answered keeps nobody in the set. */
  async drag_hangs({ p, open, tab }) {
    await p.timers({ 10000: 500 })
    await open('one')
    await tab('Arrange')
    await p.net({ hang: '/order' })
    await dragThumb(p, 'a1.jpg', 'a5.jpg')
    await p.keys('Escape') // (a click right after a drag is taken for its end)
    await p.has('.set-row')
  },
  /** Montage takes up to 10 s to start: a new order is sent and saved meanwhile. */
  async drag_while_montage_starts({ p, open, tab, saved }) {
    await p.js(`(() => { const f = window.fetch; window.fetch = async (u, o) => (String(u).endsWith('/montage') ? new Response('{"available":true}', { headers: { 'content-type': 'application/json' } }) : f(u, o)) })()`)
    await open('one')
    await tab('Arrange')
    await p.has('[aria-label="Open in Montage"]')
    await p.net({ hang: '/montage/open' })
    await p.click('[aria-label="Open in Montage"]')
    await dragThumb(p, 'a1.jpg', 'a5.jpg')
    const order = ['a2.jpg', 'a3.jpg', 'a4.jpg', 'a5.jpg', 'a1.jpg']
    for (let i = 0; i < 30 && names(await saved('one')).join() !== order.join(); i += 1) await p.after(100)
    assert.deepEqual(names(await saved('one')), order)
  },
  /** A drag while a sort runs: what is shown at the end is what is saved, each place with its own picture. */
  async drag_while_sorting({ p, open, tab, saved }) {
    await open('one')
    await tab('Arrange')
    await p.net({ slow: 300, match: '/order' })
    await p.click('.arrange-action-cluster [title="Color"]')
    await dragThumb(p, 'a1.jpg', 'a5.jpg')
    await p.gone('.arrange-progress-float.busy')
    await p.idle()
    const shown = await cells(p)
    for (const [name, picture] of shown) assert.equal(picture, name)
    assert.deepEqual(names(await saved('one')), shown.map(([n]) => n))
  },
  /** Another window changed the order meanwhile: the pictures here stay the ones they stand for. */
  async order_changed_elsewhere({ p, call, open, tab, saved }) {
    await open('one')
    await call('/order', { order: [4, 3, 2, 1, 0] })
    await tab('Arrange')
    for (const [name, picture] of await cells(p)) assert.equal(picture, name)
    await dragThumb(p, 'a1.jpg', 'a2.jpg')
    await p.idle()
    const shown = await cells(p)
    for (const [name, picture] of shown) assert.equal(picture, name)
    assert.deepEqual(names(await saved('one')), shown.map(([n]) => n))
  },

  // ---- clips
  async clip_zoom_then_seek({ p, open, saved, setFocals }) {
    await setFocals('film', [[0, 160, 90, 0]])
    await open('film')
    await p.wheel(STAGE, [0.5, 0.5], -240)
    await p.idle()
    await p.mouse('.video-scrubber-track-wrap', [0.5, 0.5])
    await p.idle()
    const k = byName(await saved('film'), 'c1.mp4').keyframes
    assert.notEqual(k[0].crop_scale, 1, 'the zoom at In was lost when the playhead moved')
    assert.equal(k[1].crop_scale, 1)
  },
  /** Shift+click on the timeline, then the subject: as Help says, that is the new keyframe's focal point. */
  async clip_add_keyframe({ p, open, saved }) {
    await open('film')
    await p.mouse(STAGE, [0.3, 0.5])
    await p.idle()
    const r = await p.box('.video-scrubber-track-wrap')
    const at = { x: r.x + r.w * 0.5, y: r.y + r.h * 0.5, modifiers: 8, button: 'left', clickCount: 1 }
    for (const type of ['mousePressed', 'mouseReleased']) await p.cmd('Input.dispatchMouseEvent', { type, ...at })
    await p.has('.video-kf-popover')
    await p.idle()
    await p.mouse(STAGE, [0.7, 0.5])
    await p.idle()
    const [first, added] = byName(await saved('film'), 'c1.mp4').keyframes
    assert.ok(first.focal_x < 160, `the click moved the keyframe before: ${first.focal_x}`)
    assert.ok(added.focal_x > 160, `the new keyframe stayed at ${added.focal_x}`)
  },
  async clip_stills_range({ p, call, open, at }) {
    await open('film')
    await p.mouse('.video-scrubber-handle.in', [0.5, 0.5], [12, 0.5]) // In dragged along the track
    await p.until(`/^start [1-9]/.test(document.querySelector('.video-scrubber-meta').textContent.trim())`, 'the new In')
    await p.idle()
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
  async clip_keyframe_draft({ open, tab, saved, setFocals, pan, pick }) {
    await setFocals('film', [[0, 160, 90, 0], [0, 160, 90, 15]])
    await open('film')
    await tab('Preview')
    await pick(1)
    await pan()
    await pick(2)
    const k = byName(await saved('film'), 'c1.mp4').keyframes
    assert.notEqual(k[0].focal_x, 160, "the first keyframe's pan was lost when the second was chosen")
    assert.equal(k[1].focal_x, 160)
  },

  /** Panned, then the keyframe the playhead is on is chosen: the pan stays, on screen and saved. */
  async clip_same_keyframe({ open, tab, saved, setFocals, pan, pick }) {
    await setFocals('film', [[0, 160, 90, 0], [0, 160, 90, 15]])
    await open('film')
    await tab('Preview')
    await pan()
    await pick(1)
    const once = byName(await saved('film'), 'c1.mp4').keyframes[0].focal_x
    assert.notEqual(once, 160)
    await tab('Original') // saves what Preview shows
    assert.equal(byName(await saved('film'), 'c1.mp4').keyframes[0].focal_x, once, 'choosing the keyframe put its old crop back')
  },
  /** Sections typed for the stills stay when the clip is trimmed; the ones that follow the trim move with it. */
  async clip_stills_typed({ p, call, open }) {
    await open('film')
    const field = '.stills-section input[type=number]'
    await p.click('.stills-panel button')
    await p.has(field)
    await p.clickText('.stills-panel button', 'Add')
    await p.until('document.querySelectorAll(".stills-section").length === 2', 'a second section')
    await p.js(`(() => { const el = document.querySelectorAll('.stills-section')[1].querySelector('input'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, 20); el.dispatchEvent(new Event('input', { bubbles: true })) })()`)
    await p.mouse('.video-scrubber-handle.in', [0.5, 0.5], [12, 0.5])
    await p.idle()
    const start = byName(await call('/session'), 'c1.mp4').in_frame
    assert.ok(start > 0)
    if (!await p.js(`!!document.querySelector('${field}')`)) await p.click('.stills-panel button')
    const from = await p.js(`[...document.querySelectorAll('.stills-section')].map((s) => Number(s.querySelector('input').value))`)
    assert.deepEqual(from, [start, 20])
  },

  // ---- narrow windows
  async action_bar_width({ p, call, open, tab, setFocals }) {
    await setFocals('film', [[0, 160, 90, 0]])
    for (let i = 0; i < 9; i += 1) { await call('/duplicate', {}, 'POST'); await call('/navigate', { index: 0 }) }
    await open('film')
    const found = []
    for (const width of [1440, 1320, 1280, 1200, 1100, 1024]) {
      await p.cmd('Emulation.setDeviceMetricsOverride', { width, height: 860, deviceScaleFactor: 1, mobile: false })
      for (const t of ['Original', 'Preview', 'Arrange']) {
        await tab(t)
        await p.idle()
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
  async player_missing_picture({ p, open, tab, setFocals }) {
    await setFocals('one', [[0, 300, 200], [1, 300, 200], [2, 300, 200]])
    await open('one')
    await tab('Arrange')
    await p.js(`(() => { const f = window.fetch; window.fetch = (u, o) => (String(u).includes('n=a2.jpg') ? Promise.resolve(new Response('', { status: 500 })) : f(u, o)) })()`)
    await p.click('[aria-label="Play the sequence"]')
    await p.has('.sequence-player')
    await p.until(`document.querySelector('.sequence-stage img')?.alt === 'a3.jpg'`, 'the picture after the one that failed', 6000)
  },
  async opener_waits({ p, url }) {
    // The desktop app shows its window before the engine answers.
    const { identifier } = await p.cmd('Page.addScriptToEvaluateOnNewDocument', { source: 'window.__net.fail = "/"; setTimeout(() => { window.__net.fail = "" }, 1500)' })
    await p.go(url)
    await p.has('.set-row', 8000)
    await p.cmd('Page.removeScriptToEvaluateOnNewDocument', { identifier })
  },
  /** The note about ffmpeg also comes when the window was there before its engine (every start of the app). */
  async opener_ffmpeg_missing({ p, url }) {
    const { identifier } = await p.cmd('Page.addScriptToEvaluateOnNewDocument', { source: `(() => {
      const real = window.fetch
      window.fetch = async (u, o) => {
        const r = await real(u, o)
        return String(u).endsWith('/health') ? new Response(JSON.stringify({ ...await r.json(), missing_video_tools: ['ffmpeg', 'ffprobe'] }), { headers: { 'Content-Type': 'application/json' } }) : r
      }
      window.__net.fail = '/'
      setTimeout(() => { window.__net.fail = '' }, 1500)
    })()` })
    await p.go(url)
    await p.has('.set-row', 8000)
    await p.has('.video-tools-note', 5000)
    await p.cmd('Page.removeScriptToEvaluateOnNewDocument', { identifier })
  },
  /** What to do about an error can be long: all of it shows, and nothing above it moves. */
  async opener_long_error({ p, url }) {
    await p.go(url)
    await p.has('.set-row')
    const [clipped, moved] = await p.js(`(() => {
      const top = () => document.querySelector('.set-row').getBoundingClientRect().top
      const before = top()
      const line = document.querySelector('.statusbar > span:not(.status-dot)')
      line.className = 'error'
      line.textContent = 'The run was on another computer. '.repeat(12)
      const bar = document.querySelector('.statusbar').getBoundingClientRect()
      const box = line.getBoundingClientRect()
      return [line.scrollWidth > line.clientWidth + 1 || line.scrollHeight > line.clientHeight + 1 || box.bottom > bar.bottom + 1 || bar.bottom > innerHeight + 1, top() - before]
    })()`)
    if (clipped || moved) throw new Error(`clipped ${clipped}, moved ${moved}`)
  },
  /** The last working directory was moved or its disk is away: the start screen says so, and makes no empty one. */
  async opener_workdir_gone({ p, url, call }) {
    const { workdir } = await call('/workdir')
    await call('/workdir/open', { path: `${workdir}-other` })
    renameSync(workdir, `${workdir}-moved`)
    await p.go(url)
    await p.has('[title="Recent working directories"]:not([disabled])')
    await p.click('[title="Recent working directories"]')
    await p.has(`[role=menuitem][title=${JSON.stringify(workdir)}]`)
    await p.click(`[role=menuitem][title=${JSON.stringify(workdir)}]`)
    await p.until(`/is not there/.test(document.querySelector('.statusbar').textContent)`, 'what happened to the folder')
    // The next start: the engine has none open yet, and the page asks for the one used last.
    await call('/prefs', { workdir })
    const { identifier } = await p.cmd('Page.addScriptToEvaluateOnNewDocument', { source: `(() => {
      const real = window.fetch
      window.fetch = (url, opts) => String(url) === '/workdir' ? Promise.resolve(Response.json({ workdir: null, sets: [] })) : real(url, opts)
    })()` })
    await p.go(url)
    await p.until(`/is not there/.test(document.querySelector('.statusbar').textContent)`, 'what happened to the folder, at the start')
    await p.cmd('Page.removeScriptToEvaluateOnNewDocument', { identifier })
    assert.ok(!existsSync(workdir), 'an empty folder was made in its place')
  },
  /** Tools: what could not be done is said, with the reason. */
  async opener_tools_refused({ p, url, call }) {
    const { workdir } = await call('/workdir')
    cpSync(join(workdir, 'one', 'a1.jpg'), join(workdir, 'one', 'wrong.png'))
    writeFileSync(join(workdir, 'one', 'montage.json'), '{damaged')
    await p.go(url)
    await p.has('.set-row')
    const tool = async (label) => {
      await p.idle()
      await p.click('[title="Folder tools"]')
      await p.until(`[...document.querySelectorAll('[role=menuitem]')].some((e) => e.textContent.includes('${label}'))`, label)
      await p.clickText('[role=menuitem]', label)
    }
    await tool('Fix extensions')
    await p.until(`/^one: .*nothing renamed/.test(document.querySelector('.statusbar').textContent)`, 'why nothing was renamed')
    if (process.platform === 'win32') return // no file that cannot be read there
    chmodSync(join(workdir, 'one', 'a2.jpg'), 0)
    await tool('Merge sets')
    await p.until(`[...document.querySelectorAll('button')].some((b) => /^Merge/.test(b.textContent.trim()))`, 'the merge window')
    await p.js(`[...document.querySelectorAll('label')].filter((l) => /^(one|two)/.test(l.textContent)).forEach((l) => l.querySelector('input').click())`)
    await p.clickText('button', 'Merge 2')
    await p.until(`/^Merged 10 file.*Could not copy a2\\.jpg from one/.test(document.querySelector('.statusbar').textContent)`, 'what was left out of the merged set')
  },
  /** Merge sets: runs, duplicates and stills are only in the app's own folder. That they are left out is said. */
  async opener_merge_left_out({ p, url, call }) {
    await call('/workdir/open-set', { name: 'one' })
    for (let i = 0; i < 2; i++) await call('/duplicate', {})
    await p.go(url)
    await p.has('.set-row')
    await p.idle()
    await p.click('[title="Folder tools"]')
    await p.until(`[...document.querySelectorAll('[role=menuitem]')].some((e) => e.textContent.includes('Merge sets'))`, 'Merge sets')
    await p.clickText('[role=menuitem]', 'Merge sets')
    await p.has('[aria-label="Merge sets"]')
    await p.js(`[...document.querySelectorAll('label')].filter((l) => /^(one|two)/.test(l.textContent)).forEach((l) => l.querySelector('input').click())`)
    await p.clickText('button', 'Merge 2')
    await p.until(`/^Merged 10 file.*2 files made in the app.*one [(]2[)]: a1__dup.*jpg, a1__dup.*jpg$/.test(document.querySelector('.statusbar .error:not(.status-dot)')?.textContent)`, 'what was left out of the merged set')
    const clipped = await p.js(`(() => {
      const line = document.querySelector('.statusbar .error:not(.status-dot)')
      return line.scrollWidth > line.clientWidth + 1 || line.scrollHeight > line.clientHeight + 1 || line.getBoundingClientRect().bottom > innerHeight + 1
    })()`)
    assert.ok(!clipped, 'part of the warning does not show')
  },
  /** The app's window works with the engine the app started, on the port it was given, and with no other: another
   *  copy's (an old one does not even say whose it is) was used silently, with its settings. */
  async app_own_engine_only({ p, engine, appWindow }) {
    for (const own of [{ parent: 1 }, { parent: undefined }]) {
      const undo = await appWindow(own)
      await p.until(`/Another Focal Point Aligner/.test(document.querySelector('.statusbar')?.textContent)`, 'whose engine it is')
      assert.deepEqual(await p.js(`[...new Set(window.__net.log)]`), [`GET ${engine}/health`])
      assert.equal(await p.js(`document.querySelectorAll('.set-row').length`), 0)
      await undo()
    }
    const undo = await appWindow()
    await p.has('.set-row')
    assert.ok((await p.js('window.__net.log')).every((line) => line.includes(` ${engine}/`)))
    await undo()
  },
  /** The app's window shows its pictures and clips on every tab; the same address in a page that only names it
   *  shows nothing (any web page could show the open picture and learn its size). */
  async app_pictures_only_there({ p, engine, open, at, tab, setFocals, appWindow }) {
    await setFocals('film', [[0, 100, 100], [1, 160, 90, 5], [2, 200, 200]])
    const undo = await appWindow()
    await p.has('.set-row')
    await open('film')
    const shown = (where) => p.until(`(() => { const all = [...document.querySelectorAll(${JSON.stringify(where)})]; return all.length && all.every((i) => i.complete && i.naturalWidth) })()`, where)
    for (const name of ['c1.mp4', 'c2.mp4', 'c3.jpg']) {
      await at(name)
      await shown('.stage-photo img')
      await shown('.side-frame img')
      if (name !== 'c3.jpg') await p.keys('ArrowRight')
    }
    await tab('Preview')
    await shown('.preview-source')
    await tab('Arrange')
    await shown('.thumb img')
    const strangers = `Promise.all(['original', 'frame', 'thumb', 'preview'].map((kind) => new Promise((done) => {
      const im = new Image()
      im.onload = () => done(kind + ' ' + im.naturalWidth)
      im.onerror = () => done('nothing')
      im.src = '${engine}/media/' + kind + '/0'
    })))`
    assert.deepEqual(await p.js(strangers), Array(4).fill('nothing'))
    await undo()
  },
  /** A first start on a slow computer can take longer than the start screen is willing to stay empty. */
  async opener_waits_long({ p, url }) {
    const { identifier } = await p.cmd('Page.addScriptToEvaluateOnNewDocument', { source: `(() => {
      const set = window.setTimeout
      window.setTimeout = (f, ms, ...a) => set(f, ms === 500 ? 5 : ms, ...a)
      window.__net.fail = '/'
    })()` })
    await p.go(url)
    await p.has('.opener-empty')
    await p.net({ fail: '' })
    await p.has('.set-row', 8000)
    await p.cmd('Page.removeScriptToEvaluateOnNewDocument', { identifier })
  },
}
