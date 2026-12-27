#!/usr/bin/env node
// Screenshots for the Help pages (docs/user/img/*.webp), taken with headless Chrome over the
// DevTools protocol (no extra packages). Numbered amber markers are drawn on the page before
// each shot; the docs explain each number.
//
// 1. ./venv/bin/python scripts/make_help_demo.py /tmp/fpa-demo
// 2. Run a copy on that demo (own ports, so a running app is not touched):
//      FPA_PREFS=/tmp/fpa-demo/prefs.json FPA_API_PORT=8775 ./venv/bin/python -m api.app
//      FPA_API_PORT=8775 FPA_WEB_PORT=5183 npm --prefix web run dev
// 3. node scripts/capture_help_screens.mjs http://localhost:5183 docs/user/img /tmp/fpa-demo
// 4. rm -rf web/public/docs/user && cp -R docs/user web/public/docs/user
//
// CHROME=/path/to/chrome overrides the browser.

import { spawn } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

const BASE = process.argv[2] || 'http://localhost:5183'
const OUT = resolve(process.argv[3] || 'docs/user/img')
const DEMO = process.argv[4] ? resolve(process.argv[4]) : ''
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
const VIEW = { width: 1360, height: 860 } // narrower, the action bar's groups slide over each other
const SCALE = 2

mkdirSync(OUT, { recursive: true })
const profile = mkdtempSync(join(tmpdir(), 'fpa-shots-'))
const chrome = spawn(CHROME, [
  '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`,
  '--hide-scrollbars', '--no-first-run', '--no-default-browser-check', 'about:blank',
], { stdio: ['ignore', 'ignore', 'pipe'] })

const wsUrl = await new Promise((ok, fail) => {
  let buf = ''
  chrome.stderr.on('data', (d) => {
    buf += d
    const m = buf.match(/DevTools listening on (ws:\/\/\S+)/)
    if (m) ok(m[1])
  })
  chrome.on('exit', () => fail(new Error(`Chrome exited:\n${buf}`)))
  setTimeout(() => fail(new Error('Chrome did not start')), 15000)
})

const ws = new WebSocket(wsUrl)
await new Promise((ok) => ws.addEventListener('open', ok, { once: true }))
let nextId = 1
const pending = new Map()
ws.addEventListener('message', (ev) => {
  const msg = JSON.parse(ev.data)
  if (msg.id && pending.has(msg.id)) {
    const { ok, fail } = pending.get(msg.id)
    pending.delete(msg.id)
    if (msg.error) fail(new Error(msg.error.message))
    else ok(msg.result)
  }
})
const send = (method, params = {}, sessionId) => new Promise((ok, fail) => {
  const id = nextId++
  pending.set(id, { ok, fail })
  ws.send(JSON.stringify({ id, method, params, sessionId }))
})

const { targetId } = await send('Target.createTarget', { url: 'about:blank' })
const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true })
const cmd = (method, params) => send(method, params, sessionId)
await cmd('Page.enable')
await cmd('Emulation.setDeviceMetricsOverride', { ...VIEW, deviceScaleFactor: SCALE, mobile: false })
await cmd('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'dark' }] })

async function js(expression) {
  const r = await cmd('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true })
  if (r.exceptionDetails) throw new Error(`${r.exceptionDetails.exception?.description || r.exceptionDetails.text}\n${expression}`)
  return r.result.value
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

async function waitFor(sel, ms = 8000) {
  const t0 = Date.now()
  while (Date.now() - t0 < ms) {
    if (await js(`!!document.querySelector(${JSON.stringify(sel)})`)) return
    await sleep(100)
  }
  throw new Error(`Timed out waiting for ${sel}`)
}

async function go(path = '/') {
  await cmd('Page.navigate', { url: BASE + path })
  await waitFor('.app')
  await sleep(600)
}

const click = (sel) => js(`(() => { const el = document.querySelector(${JSON.stringify(sel)}); if (!el) throw new Error('no ' + ${JSON.stringify(sel)}); el.click() })()`)
const clickText = (sel, text) => js(`(() => { const el = [...document.querySelectorAll(${JSON.stringify(sel)})].find((e) => e.textContent.includes(${JSON.stringify(text)})); if (!el) throw new Error('no ' + ${JSON.stringify(text)}); el.click() })()`)
/** A real mouse click at a fraction of an element's box (fx, fy in 0..1). */
async function clickAt(sel, fx = 0.5, fy = 0.5) {
  const r = await js(`(() => { const r = document.querySelector(${JSON.stringify(sel)}).getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height } })()`)
  const x = r.x + r.w * fx
  const y = r.y + r.h * fy
  for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased']) {
    await cmd('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: 1 })
  }
}
const key = (k) => js(`document.body.dispatchEvent(new KeyboardEvent('keydown', { key: ${JSON.stringify(k)}, bubbles: true, cancelable: true }))`)

/** Wait until every <img> on the page has loaded and nothing says Loading. */
async function settle(extra = 400) {
  const t0 = Date.now()
  while (Date.now() - t0 < 8000) {
    const busy = await js(`[...document.images].some((i) => !i.complete) || /Loading/.test(document.body.innerText)`)
    if (!busy) break
    await sleep(150)
  }
  await sleep(extra)
}

/** Replace the demo's temp paths with a tidy example path in the visible text. */
async function tidyPaths() {
  if (!DEMO) return
  await js(`(() => {
    const demo = ${JSON.stringify(DEMO)}
    const tail = demo.split('/').pop()
    const fix = (t) => t
      .split(demo + '/work').join('~/Pictures/Aligner')
      .split(demo + '/photos').join('~/Pictures')
      .replace(new RegExp('\\\\S*' + tail + '/work', 'g'), '~/Pictures/Aligner')
      .replace(new RegExp('\\\\S*' + tail + '/photos', 'g'), '~/Pictures')
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
    for (let n = walk.nextNode(); n; n = walk.nextNode()) {
      if (n.nodeValue.includes(tail)) n.nodeValue = fix(n.nodeValue)
    }
  })()`)
}

/**
 * Numbered markers: [{ sel, n, at }] — at: 'tl' (default), 'tr', 'bl', 'br', 'c', 'l', 'r', 't', 'b'.
 * The element gets an amber outline unless outline: false.
 */
async function mark(list) {
  await js(`(() => {
    document.getElementById('__marks')?.remove()
    const layer = document.createElement('div')
    layer.id = '__marks'
    layer.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483647'
    document.body.appendChild(layer)
    const R = 13
    for (const m of ${JSON.stringify(list)}) {
      const el = document.querySelector(m.sel)
      if (!el) throw new Error('mark: no ' + m.sel)
      const r = el.getBoundingClientRect()
      if (m.outline !== false) {
        const box = document.createElement('div')
        box.style.cssText = 'position:fixed;border:2px solid #f2a93b;border-radius:3px;box-shadow:0 0 0 1px rgba(0,0,0,.6)'
        Object.assign(box.style, { left: (r.left - 3) + 'px', top: (r.top - 3) + 'px', width: (r.width + 6) + 'px', height: (r.height + 6) + 'px' })
        layer.appendChild(box)
      }
      const at = m.at || 'tl'
      const x = at.includes('l') ? r.left : at.includes('r') ? r.right : r.left + r.width / 2
      const y = at.startsWith('t') ? r.top : at.startsWith('b') ? r.bottom : r.top + r.height / 2
      const dot = document.createElement('div')
      dot.textContent = m.n
      dot.style.cssText = 'position:fixed;width:' + 2 * R + 'px;height:' + 2 * R + 'px;border-radius:50%;background:#f2a93b;color:#1a1205;font:700 14px/26px system-ui,sans-serif;text-align:center;box-shadow:0 0 0 2px #1a1205,0 2px 6px rgba(0,0,0,.6)'
      const left = Math.min(Math.max(2, x - R + (m.dx || 0)), innerWidth - 2 * R - 2)
      const top = Math.min(Math.max(2, y - R + (m.dy || 0)), innerHeight - 2 * R - 2)
      Object.assign(dot.style, { left: left + 'px', top: top + 'px' })
      layer.appendChild(dot)
    }
  })()`)
}
const unmark = () => js(`document.getElementById('__marks')?.remove()`)

/** Save a shot; clip: CSS selector(s) whose union (plus pad) is captured. */
async function shot(name, { clip, pad = 12 } = {}) {
  await tidyPaths()
  let rect
  if (clip) {
    rect = await js(`(() => {
      const rs = ${JSON.stringify([].concat(clip))}.flatMap((s) => [...document.querySelectorAll(s)]).map((e) => e.getBoundingClientRect())
      if (!rs.length) throw new Error('clip: nothing for ' + ${JSON.stringify(String(clip))})
      const x0 = Math.max(0, Math.min(...rs.map((r) => r.left)) - ${pad})
      const y0 = Math.max(0, Math.min(...rs.map((r) => r.top)) - ${pad})
      const x1 = Math.min(innerWidth, Math.max(...rs.map((r) => r.right)) + ${pad})
      const y1 = Math.min(innerHeight, Math.max(...rs.map((r) => r.bottom)) + ${pad})
      return { x: x0, y: y0, width: x1 - x0, height: y1 - y0, scale: 1 }
    })()`)
  }
  const { data } = await cmd('Page.captureScreenshot', { format: 'webp', quality: 82, ...(rect ? { clip: rect } : {}) })
  const file = join(OUT, `${name}.webp`)
  writeFileSync(file, Buffer.from(data, 'base64'))
  console.log(`${name}.webp`)
  await unmark()
}

async function openSet(name) {
  await go('/')
  await waitFor('.set-open')
  await click(`.set-open[title="Open ${name}"]`)
  await waitFor('.tabs')
  await settle(800)
}

async function toTab(label) {
  await clickText('.tabs button', label)
  await settle(900)
}

/** Jump to a picture with the nav dots (turning dot pages until its dot is shown). */
async function goToItem(fileName) {
  const dot = `.nav-dots .dot[title*=". ${fileName} "], .nav-dots .dot[aria-label*=". ${fileName} "]`
  const pages = await js(`document.querySelectorAll('.nav-dots .page-chip').length`)
  for (let p = 0; p <= pages; p++) {
    if (await js(`!!document.querySelector(${JSON.stringify(dot)})`)) {
      await click(dot)
      await settle(900)
      return
    }
    if (p < pages) {
      await js(`document.querySelectorAll('.nav-dots .page-chip')[${p}].click()`)
      await sleep(200)
    }
  }
  throw new Error(`no nav dot for ${fileName}`)
}

try {
  // Keep the help level at Medium and no tour while shooting.
  await go('/')
  await js(`localStorage.setItem('fpa-help-level', 'medium'); localStorage.setItem('fpa-theme', 'dark')`)

  // ---- Opener
  await go('/')
  await waitFor('.set-row')
  await settle()
  await mark([
    { sel: '.workdir-path', n: 1 },
    { sel: '.mode-switch', n: 2, at: 'l', dx: -16 },
    { sel: '[data-tour="add-folders"]', n: 3 },
    { sel: '[data-tour="add-urls"]', n: 4 },
    { sel: '.set-row', n: 5, at: 'l', dx: -16 },
    { sel: '.set-row .chip', n: 6, at: 'tr' },
    { sel: '[data-tour="work-through"]', n: 7 },
    { sel: '[data-tour="help"]', n: 8, at: 'bl' },
  ])
  await shot('opener', { clip: ['.opener-header', '.opener-column'], pad: 16 })

  // ---- Work in place (switched on, shot, switched back so the other shots show copies)
  await click('.mode-row .mode-option.in-place')
  await waitFor('.mode-row.in-place')
  await settle(400)
  await shot('opener-in-place', { clip: ['.mode-row', '[data-tour="work-through"]'], pad: 16 })
  await click('.mode-row .mode-option:not(.in-place)')
  await waitFor('.mode-row:not(.in-place)')

  // ---- Add from URLs dialog, naming open
  await click('[data-tour="add-urls"]')
  await waitFor('details.naming')
  await js(`document.querySelector('details.naming').open = true`)
  await sleep(300)
  await mark([
    { sel: '.export-card textarea', n: 1 },
    { sel: 'details.naming summary', n: 2 },
  ])
  await shot('add-from-urls', { clip: ['.export-card > h2', 'details.naming'], pad: 24 })

  // ---- High help level tooltip
  await go('/')
  await waitFor('[data-tour="add-folders"]')
  await js(`localStorage.setItem('fpa-help-level', 'high'); window.dispatchEvent(new CustomEvent('fpa-help-level', { detail: 'high' }))`)
  await sleep(200)
  await js(`document.querySelector('[data-tour="add-folders"]').dispatchEvent(new PointerEvent('pointerover', { bubbles: true }))`)
  await waitFor('.help-tip')
  await sleep(200)
  await shot('help-level-high', { clip: ['[data-tour="add-folders"]', '.help-tip'], pad: 16 })
  await js(`localStorage.setItem('fpa-help-level', 'medium'); window.dispatchEvent(new CustomEvent('fpa-help-level', { detail: 'medium' }))`)

  // ---- Original
  await openSet('balloons')
  await goToItem('balloon-01.jpg')
  await mark([
    { sel: '.tabs', n: 1 },
    { sel: '.stage-photo', n: 2, outline: false, dx: 20, dy: 20 },
    { sel: '.nav-dots', n: 3 },
    { sel: '.size-panel', n: 4 },
    { sel: '.framing-panel', n: 5 },
    { sel: '.tag-strip', n: 6 },
    { sel: '.hotkeys', n: 7, outline: false, dx: 10, dy: 2 },
    { sel: '[data-tour="export"]', n: 8, at: 'bl' },
    { sel: '[data-tour="done"]', n: 9, at: 'br' },
  ])
  await shot('original')

  // ---- Preview
  await toTab('Preview')
  await mark([
    { sel: '[aria-label="Compare"]', n: 1 },
    { sel: '[aria-label="Flip X (upside down)"]', n: 2 },
    { sel: '[aria-label="Zoom in"]', n: 3 },
    { sel: '.preview-toolbar-center', n: 4 },
    { sel: '.preview-frame', n: 5, outline: false, dx: 20, dy: 20 },
  ])
  await shot('preview')

  // ---- Arrange (aligned thumbnails)
  await toTab('Arrange')
  await click('[aria-label="Aligned view"]')
  await settle(900)
  await mark([
    { sel: '[aria-label="Original view"]', n: 1 },
    { sel: '[aria-label="Reverse order"]', n: 2 },
    { sel: '.arrange-slot-btn.is-active', n: 3 },
    { sel: '[aria-label="Color"]', n: 4 },
    { sel: '.grid .thumb:nth-child(3)', n: 5 },
    { sel: '.thumb-video-badge', n: 6, at: 'tr' },
  ])
  await shot('arrange', { clip: ['.header-bar', '.action-bar', '.arrange-toolbar', '.grid .thumb'], pad: 16 })

  // ---- Place (Preview)
  await toTab('Original')
  await goToItem('balloon-04.jpg')
  await toTab('Preview')
  await mark([
    { sel: '.framing-panel', n: 1 },
    { sel: '[aria-label="Fit"]', n: 2 },
    { sel: '[aria-label="Center"]', n: 3, at: 'tr' },
    { sel: '.preview-frame', n: 4, outline: false, dx: 20, dy: 20 },
  ])
  await shot('place-preview')

  // ---- Place (Original, framing panel open)
  await toTab('Original')
  await click('.framing-panel .facts-toggle')
  await sleep(300)
  await mark([
    { sel: '.framing-panel', n: 1 },
    { sel: '[aria-label="Trim"]', n: 2, at: 'bl' },
  ])
  await shot('place-original')

  // ---- Video
  await click('.image-facts.framing-panel .facts-toggle')
  await sleep(200)
  await goToItem('drift.mp4')
  await clickAt('.video-scrubber-track-wrap', 0.7, 0.5)
  await settle(1200)
  await mark([
    { sel: '.video-scrubber-handle.in', n: 1, at: 't', dy: -20, dx: 8 },
    { sel: '.video-kf-marker', n: 2, at: 't', dy: -20, outline: false },
    { sel: '.video-scrubber-handle.work', n: 3, at: 't', dy: -20 },
    { sel: '.video-scrubber-handle.out', n: 4, at: 't', dy: -20, dx: -8 },
    { sel: '.video-scrubber-hint', n: 5, at: 'l', dx: -18 },
  ])
  await shot('video')

  // ---- Stills panel, two sections
  await click('[aria-label="Stills from this clip"]')
  await waitFor('.stills-panel .facts-panel')
  await clickText('.stills-panel button', 'Section')
  await sleep(300)
  await shot('stills')
  await click('[aria-label="Stills from this clip"]')

  // ---- Export dialog
  await key('e')
  await waitFor('.export-card')
  await sleep(300)
  await shot('export', { clip: '.export-card' })
  await click('.export-card .mode-option.in-place')
  await waitFor('.in-place-warning')
  await sleep(200)
  await shot('export-in-place', { clip: '.export-card' })
  await js(`[...document.querySelectorAll('.export-card button')].find((b) => /Cancel|Close/.test(b.textContent))?.click()`)

  // ---- Hotkey strip close-up
  await settle()
  await shot('hotkeys', { clip: '.hotkeys', pad: 6 })
} finally {
  ws.close()
  chrome.kill()
  await sleep(300)
  rmSync(profile, { recursive: true, force: true })
}
// The DevTools socket can keep Node alive after Chrome is gone.
process.exit(0)
