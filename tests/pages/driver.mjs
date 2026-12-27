// Drives the real pages in one headless Chrome or Edge over the DevTools protocol (no extra packages).
// Each scenario gets a page in a browser context of its own: storage, service workers and sizes are not shared.
import { spawn } from 'node:child_process'
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

/** How long a wait may take before it counts as failed: long, so a slow computer passes too. */
export const PATIENCE = 30000

// Before the page's own scripts. Requests whose URL holds __net.match are slowed (`slow` ms), refused
// (`fail`), never answered (`hang`) or answered long after they were done (`late` ms). __net.busy counts the ones on their way.
const NET = `(() => {
  const real = window.fetch.bind(window)
  window.__net = { log: [], busy: 0, slow: 0, fail: '', match: '', hang: '', late: 0, told: 0 }
  window.fetch = async (url, opts = {}) => {
    const n = window.__net
    const path = String(url?.url || url)
    const method = opts.method || 'GET'
    n.log.push(method + ' ' + path + (opts.body ? ' ' + opts.body : ''))
    n.busy += 1
    try {
      if (n.slow && method !== 'GET' && path.includes(n.match)) await new Promise((r) => setTimeout(r, n.slow))
      if (n.hang && path.includes(n.hang)) await new Promise(() => {})
      if (n.fail && path.includes(n.fail)) throw new TypeError('Failed to fetch')
      const res = await real(url, opts)
      if (n.late && method !== 'GET') { n.answered = true; await new Promise((r) => setTimeout(r, n.late)) }
      // Progress told by the engine: count the ones told to the end.
      if ((res.headers.get('content-type') || '').includes('event-stream')) res.clone().text().then(() => { n.told += 1 })
      return res
    } finally { n.busy -= 1 }
  }
})()`

// Nothing on its way for several frames in a row (between two keys the page needs a frame or two).
const IDLE = `new Promise((ok) => {
  let quiet = 0
  let since = performance.now()
  const look = () => {
    if (window.__net.busy) { quiet = 0; since = performance.now() } else quiet += 1
    if (quiet > 6 && performance.now() - since > 120) ok(true)
    else requestAnimationFrame(look)
  }
  look()
})`

const read = (file) => { try { return readFileSync(file, 'utf8') } catch { return '' } }

export async function openBrowser(program) {
  const profile = mkdtempSync(join(tmpdir(), 'fpa-page-'))
  const chrome = spawn(program, [
    '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`, '--use-mock-keychain',
    '--hide-scrollbars', '--no-first-run', '--no-default-browser-check', '--mute-audio',
    // Several pages work at once: none of them may be slowed down as "in the background".
    '--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows',
    'about:blank',
  ], { stdio: 'ignore' })
  let gone = false
  const exited = new Promise((r) => chrome.once('exit', () => { gone = true; r() }))
  chrome.once('error', () => { gone = true })
  // The browser writes its port and address there (its error output is not readable everywhere).
  let address = ''
  for (const t0 = Date.now(); !address; await sleep(50)) {
    const [port, path] = read(join(profile, 'DevToolsActivePort')).split('\n')
    if (path) address = `ws://127.0.0.1:${port}${path.trim()}`
    else if (gone || Date.now() - t0 > 60000) throw new Error(`${program} did not start`)
  }
  const ws = new WebSocket(address)
  await new Promise((ok, fail) => { ws.addEventListener('open', ok, { once: true }); ws.addEventListener('error', () => fail(new Error('no DevTools connection')), { once: true }) })
  let nextId = 1
  const waiting = new Map()
  const listeners = new Map() // session id -> functions
  ws.addEventListener('message', (ev) => {
    const msg = JSON.parse(ev.data)
    if (msg.id && waiting.has(msg.id)) {
      const { ok, fail } = waiting.get(msg.id)
      waiting.delete(msg.id)
      if (msg.error) fail(new Error(msg.error.message))
      else ok(msg.result)
    } else for (const fn of listeners.get(msg.sessionId) || []) fn(msg)
  })
  ws.addEventListener('close', () => {
    for (const { fail } of waiting.values()) fail(new Error('the browser closed'))
    waiting.clear()
  })
  const send = (method, params = {}, sessionId) => new Promise((ok, fail) => {
    const id = nextId++
    const late = setTimeout(() => { waiting.delete(id); fail(new Error(`No answer from the page: ${method} ${params.expression || ''}`)) }, PATIENCE * 2)
    waiting.set(id, { ok: (r) => { clearTimeout(late); ok(r) }, fail: (e) => { clearTimeout(late); fail(e) } })
    ws.send(JSON.stringify({ id, method, params, sessionId }))
  })

  /** A new page with nothing in common with the others. `context`: a second tab beside an open page. */
  const page = async ({ width = 1440, height = 900, mobile = false, scripts = [], context } = {}) => {
    const browserContextId = context || (await send('Target.createBrowserContext')).browserContextId
    const { targetId } = await send('Target.createTarget', { url: 'about:blank', browserContextId, newWindow: true })
    const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true })
    const cmd = (method, params) => send(method, params, sessionId)
    const errors = []
    listeners.set(sessionId, [(m) => {
      if (m.method === 'Runtime.exceptionThrown') {
        const d = m.params.exceptionDetails
        errors.push(d.exception?.description || d.text)
      } else if (m.method === 'Page.javascriptDialogOpening') cmd('Page.handleJavaScriptDialog', { accept: true }).catch(() => {})
    }])
    await cmd('Page.enable')
    await cmd('Runtime.enable')
    await cmd('Emulation.setFocusEmulationEnabled', { enabled: true })
    await cmd('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile })
    if (process.env.SLOW) await cmd('Emulation.setCPUThrottlingRate', { rate: Number(process.env.SLOW) })
    if (mobile) await cmd('Emulation.setTouchEmulationEnabled', { enabled: true, maxTouchPoints: 5 })
    for (const source of [NET, ...scripts]) await cmd('Page.addScriptToEvaluateOnNewDocument', { source })
    return tools({ cmd, errors, context: browserContextId, on: (fn) => listeners.get(sessionId).push(fn),
      close: async () => {
        await send('Target.closeTarget', { targetId }).catch(() => {})
        listeners.delete(sessionId)
        if (!context) await send('Target.disposeBrowserContext', { browserContextId }).catch(() => {})
      } })
  }

  const close = async () => {
    if (!gone) send('Browser.close').catch(() => {})
    await Promise.race([exited, sleep(5000)])
    if (!gone) { chrome.kill('SIGKILL'); await Promise.race([exited, sleep(5000)]) }
    ws.close()
    // On Windows its files stay locked for a moment after it ends.
    try { rmSync(profile, { recursive: true, force: true, maxRetries: 20, retryDelay: 100 }) } catch { /* the system's cleanup takes it */ }
  }
  return { page, close, kill: () => { if (!gone) chrome.kill('SIGKILL') } }
}

function tools({ cmd, errors, context, on, close }) {
  const js = async (expression) => {
    const r = await cmd('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true })
    if (r.exceptionDetails) throw new Error(`${r.exceptionDetails.exception?.description || r.exceptionDetails.text}\n${expression}`)
    return r.result.value
  }
  /** Wait until an expression in the page, or a function here, gives something. */
  const until = async (test, what = String(test), ms = PATIENCE) => {
    const t0 = Date.now()
    for (;;) {
      const v = await (typeof test === 'function' ? test() : js(test)).catch(() => null) // the page may be navigating
      if (v) return v
      if (Date.now() - t0 > ms) throw new Error(`Timed out waiting for ${what}`)
      await sleep(25)
    }
  }
  const q = (sel) => `document.querySelector(${JSON.stringify(sel)})`
  const p = {
    cmd, js, until, errors, context, on, close,
    has: (sel, ms) => until(`!!${q(sel)}`, sel, ms),
    gone: (sel, ms) => until(`!${q(sel)}`, `${sel} to go`, ms),
    /** Load a page (also the one shown: a reload). */
    go: async (url) => {
      await js('window.__left = true').catch(() => {})
      await cmd('Page.navigate', { url })
      await until(`!window.__left && !!${q('#root > *')}`, `${url} to load`)
    },
    /** Every request answered and shown. */
    idle: () => js(IDLE),
    /** The page's own timers of up to `ms` have run, and what they asked for is answered. */
    after: async (ms) => { await js(`new Promise((ok) => setTimeout(ok, ${ms + 20}))`); await p.idle() },
    click: (sel) => js(`(() => { const el = ${q(sel)}; if (!el) throw new Error('no ' + ${JSON.stringify(sel)}); el.click() })()`),
    clickText: (sel, text) => js(`(() => { const el = [...document.querySelectorAll(${JSON.stringify(sel)})].find((e) => (e.textContent + e.title).includes(${JSON.stringify(text)})); if (!el) throw new Error('no ' + ${JSON.stringify(text)}); el.click() })()`),
    text: (sel) => js(`${q(sel)}?.textContent ?? null`),
    box: (sel) => js(`(() => { const r = ${q(sel)}.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height } })()`),
    /** An element that is there and stays where it is for some frames. */
    still: async (sel) => {
      await p.has(sel)
      await js(`new Promise((ok) => { let last = ''; let n = 0; const look = () => { const r = ${q(sel)}?.getBoundingClientRect(); const now = r ? [r.left, r.top, r.width, r.height].join() : ''; n = now && now === last ? n + 1 : 0; last = now; if (n > 5) ok(true); else requestAnimationFrame(look) }; look() })`)
    },
    net: (patch) => js(`Object.assign(window.__net, ${JSON.stringify(patch)}) && 0`),
    log: () => js('window.__net.log'),
    /** Give the page's own timers another length: { 10000: 500 }. */
    timers: (map) => js(`(() => { const set = window.setTimeout; const map = ${JSON.stringify(map)}; window.setTimeout = (f, ms, ...a) => set(f, map[ms] ?? ms, ...a) })()`),
    /** Real key presses, one after another with no pause. A name, or [name, modifiers, repeated]. */
    keys: async (...names) => {
      const codes = { Enter: 13, Escape: 27, ArrowRight: 39, ArrowLeft: 37, Backspace: 8, Delete: 46, ' ': 32 }
      const jobs = []
      for (const name of names) {
        const [key, modifiers = 0, autoRepeat = false] = Array.isArray(name) ? name : [name]
        const e = { key, windowsVirtualKeyCode: codes[key] || key.toUpperCase().charCodeAt(0), modifiers }
        jobs.push(cmd('Input.dispatchKeyEvent', { type: 'rawKeyDown', autoRepeat, ...e }))
        if (!autoRepeat) jobs.push(cmd('Input.dispatchKeyEvent', { type: 'keyUp', ...e }))
      }
      await Promise.all(jobs)
    },
    /** A real mouse press at a fraction of an element's box, dragged to another one if given. */
    mouse: async (sel, [fx, fy], to, { button = 'left' } = {}) => {
      await p.still(sel)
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
      await p.still(sel)
      const r = await p.box(sel)
      await cmd('Input.dispatchMouseEvent', { type: 'mouseWheel', x: r.x + r.w * fx, y: r.y + r.h * fy, deltaX: 0, deltaY })
    },
    shot: async (file) => {
      const { writeFileSync } = await import('node:fs')
      const { data } = await cmd('Page.captureScreenshot', { format: 'png' })
      writeFileSync(file, Buffer.from(data, 'base64'))
    },
  }
  return p
}
