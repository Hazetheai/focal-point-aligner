// Drives the real pages in headless Chrome over the DevTools protocol (no extra packages).
import { spawn } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

// Before the page's own scripts: requests whose URL holds __net.match are slowed or refused.
const NET = `(() => {
  const real = window.fetch.bind(window)
  window.__net = { log: [], slow: 0, fail: '', match: '' }
  window.fetch = async (url, opts = {}) => {
    const n = window.__net
    const path = String(url?.url || url)
    const method = opts.method || 'GET'
    n.log.push(method + ' ' + path + (opts.body ? ' ' + opts.body : ''))
    if (n.slow && method !== 'GET' && path.includes(n.match)) await new Promise((r) => setTimeout(r, n.slow))
    if (n.fail && path.includes(n.fail)) throw new TypeError('Failed to fetch')
    return real(url, opts)
  }
})()`

export async function openBrowser({ width = 1440, height = 900, mobile = false, scale = 1 } = {}) {
  const profile = mkdtempSync(join(tmpdir(), 'fpa-page-'))
  const chrome = spawn(process.env.CHROME, [
    '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`, '--use-mock-keychain',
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
    setTimeout(() => fail(new Error('Chrome did not start')), 20000).unref()
  })
  const ws = new WebSocket(wsUrl)
  await new Promise((ok) => ws.addEventListener('open', ok, { once: true }))
  let nextId = 1
  const waiting = new Map()
  const listeners = []
  ws.addEventListener('message', (ev) => {
    const msg = JSON.parse(ev.data)
    if (msg.id && waiting.has(msg.id)) {
      const { ok, fail } = waiting.get(msg.id)
      waiting.delete(msg.id)
      if (msg.error) fail(new Error(msg.error.message))
      else ok(msg.result)
    } else for (const fn of listeners) fn(msg)
  })
  const send = (method, params = {}, sessionId) => new Promise((ok, fail) => {
    const id = nextId++
    waiting.set(id, { ok, fail })
    ws.send(JSON.stringify({ id, method, params, sessionId }))
  })
  const { targetId } = await send('Target.createTarget', { url: 'about:blank' })
  const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true })
  const cmd = (method, params) => send(method, params, sessionId)
  const errors = []
  listeners.push((m) => {
    if (m.method === 'Runtime.exceptionThrown') {
      const d = m.params.exceptionDetails
      errors.push(d.exception?.description || d.text)
    }
  })
  await cmd('Page.enable')
  await cmd('Runtime.enable')
  await cmd('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: scale, mobile })
  if (mobile) await cmd('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 })
  await cmd('Page.addScriptToEvaluateOnNewDocument', { source: NET })

  const js = async (expression) => {
    const r = await cmd('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true })
    if (r.exceptionDetails) throw new Error(`${r.exceptionDetails.exception?.description || r.exceptionDetails.text}\n${expression}`)
    return r.result.value
  }
  const until = async (expression, what = expression, ms = 10000) => {
    const t0 = Date.now()
    while (Date.now() - t0 < ms) {
      const v = await js(expression).catch(() => null) // the page may be navigating
      if (v) return v
      await sleep(40)
    }
    throw new Error(`Timed out waiting for ${what}`)
  }
  const p = {
    cmd, js, until, errors,
    on: (fn) => listeners.push(fn),
    has: (sel, ms) => until(`!!document.querySelector(${JSON.stringify(sel)})`, sel, ms),
    go: async (url) => { await cmd('Page.navigate', { url }); await sleep(100); await p.has('#root > *') },
    click: (sel) => js(`(() => { const el = document.querySelector(${JSON.stringify(sel)}); if (!el) throw new Error('no ' + ${JSON.stringify(sel)}); el.click() })()`),
    clickText: (sel, text) => js(`(() => { const el = [...document.querySelectorAll(${JSON.stringify(sel)})].find((e) => (e.textContent + e.title).includes(${JSON.stringify(text)})); if (!el) throw new Error('no ' + ${JSON.stringify(text)}); el.click() })()`),
    text: (sel) => js(`document.querySelector(${JSON.stringify(sel)})?.textContent ?? null`),
    box: (sel) => js(`(() => { const r = document.querySelector(${JSON.stringify(sel)}).getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height } })()`),
    net: (patch) => js(`Object.assign(window.__net, ${JSON.stringify(patch)}) && 0`),
    log: () => js('window.__net.log'),
    /** Real key presses, one after another with no pause. */
    keys: async (...names) => {
      const codes = { Enter: 13, Escape: 27, ArrowRight: 39, ArrowLeft: 37, Backspace: 8, Delete: 46, ' ': 32 }
      const jobs = []
      for (const name of names) {
        const [key, mods] = Array.isArray(name) ? name : [name, 0]
        const e = { key, windowsVirtualKeyCode: codes[key] || key.toUpperCase().charCodeAt(0), modifiers: mods }
        jobs.push(cmd('Input.dispatchKeyEvent', { type: 'rawKeyDown', ...e }), cmd('Input.dispatchKeyEvent', { type: 'keyUp', ...e }))
      }
      await Promise.all(jobs)
    },
    /** A real mouse press at a fraction of an element's box, dragged to another one if given. */
    mouse: async (sel, [fx, fy], to, { button = 'left' } = {}) => {
      const r = await p.box(sel)
      const at = ([a, b]) => ({ x: r.x + r.w * a, y: r.y + r.h * b })
      const buttons = button === 'right' ? 2 : 1
      await cmd('Input.dispatchMouseEvent', { type: 'mouseMoved', ...at([fx, fy]) })
      await cmd('Input.dispatchMouseEvent', { type: 'mousePressed', ...at([fx, fy]), button, buttons, clickCount: 1 })
      const end = to || [fx, fy]
      if (to) for (let i = 1; i <= 5; i += 1) await cmd('Input.dispatchMouseEvent', { type: 'mouseMoved', ...at([fx + ((to[0] - fx) * i) / 5, fy + ((to[1] - fy) * i) / 5]), button, buttons })
      await cmd('Input.dispatchMouseEvent', { type: 'mouseReleased', ...at(end), button, clickCount: 1 })
    },
    wheel: async (sel, [fx, fy], deltaY) => {
      const r = await p.box(sel)
      await cmd('Input.dispatchMouseEvent', { type: 'mouseWheel', x: r.x + r.w * fx, y: r.y + r.h * fy, deltaX: 0, deltaY })
    },
    shot: async (file) => {
      const { writeFileSync } = await import('node:fs')
      const { data } = await cmd('Page.captureScreenshot', { format: 'png' })
      writeFileSync(file, Buffer.from(data, 'base64'))
    },
    close: async () => {
      const gone = new Promise((r) => chrome.once('exit', r))
      ws.close()
      chrome.kill()
      await Promise.race([gone, sleep(5000)])
      try { rmSync(profile, { recursive: true, force: true, maxRetries: 5 }) } catch { /* the next cleanup takes it */ }
    },
  }
  return p
}

/** Run the scenario named in argv[2]; `scenarios` = { name: async (ctx) => … }. */
export async function main(scenarios, setup) {
  const name = process.argv[2]
  const ctx = await setup()
  try {
    await scenarios[name](ctx)
  } finally {
    await ctx.p.close()
  }
}
