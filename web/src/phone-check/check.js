// Phone check: what this phone's browser can do for a phone version of Focal Point Aligner.
// Plain JS (no React, no packages) so it loads fast and tests the browser, not our app.
import './check.css'

const report = {} // section -> [{status, label, detail}]
const $ = (id) => document.getElementById(id)

function add(section, status, label, detail = '') {
  ;(report[section] ||= []).push({ status, label, detail: String(detail) })
  const li = document.createElement('li')
  li.className = status
  const mark = document.createElement('span')
  mark.className = 'mark'
  mark.textContent = status === 'ok' ? '✓' : status === 'warn' ? '!' : status === 'info' ? '·' : '✕'
  const text = document.createElement('span')
  text.innerHTML = `<strong></strong> <span class="detail"></span>`
  text.querySelector('strong').textContent = label
  text.querySelector('.detail').textContent = detail
  li.append(mark, text)
  $(sectionList[section]).append(li)
}

const sectionList = {
  env: 'env', media: 'media', encode: 'encodeOut', storage: 'storageOut', share: 'shareOut', install: 'installOut',
}

const mb = (n) => `${(n / 1048576).toFixed(1)} MB`
const ms = (t) => `${Math.round(t)} ms`
const errText = (e) => (e && (e.name ? `${e.name}: ${e.message}` : String(e))) || 'failed'

// ------------------------------------------------------------------ 1 · environment

const standalone = window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true

function iosVersion() {
  const m = navigator.userAgent.match(/OS (\d+)[_.](\d+)(?:[_.](\d+))? like Mac OS X/)
  return m ? `${m[1]}.${m[2]}${m[3] ? `.${m[3]}` : ''}` : null
}

function checkEnv() {
  const ios = iosVersion()
  add('env', 'info', 'Browser', navigator.userAgent)
  add('env', ios ? 'info' : 'warn', 'iOS', ios || 'not an iPhone / iPad (or the version is hidden)')
  add('env', window.isSecureContext ? 'ok' : 'error', 'Secure page (HTTPS)',
    window.isSecureContext ? 'yes' : 'no: most phone features below only work on an https:// address')
  add('env', standalone ? 'ok' : 'info', 'Opened from the Home Screen', standalone ? 'yes' : 'no (in Safari)')
  add('env', 'info', 'Screen',
    `${screen.width}×${screen.height} @${window.devicePixelRatio}x, window ${innerWidth}×${innerHeight}, ${navigator.hardwareConcurrency || '?'} cores`)
  const has = {
    'Video encoder (WebCodecs)': 'VideoEncoder' in window,
    'Video decoder (WebCodecs)': 'VideoDecoder' in window,
    'Audio encoder (WebCodecs)': 'AudioEncoder' in window,
    OffscreenCanvas: 'OffscreenCanvas' in window,
    createImageBitmap: 'createImageBitmap' in window,
    'Private file storage (OPFS)': !!navigator.storage?.getDirectory,
    'OPFS write from the page': typeof window.FileSystemFileHandle !== 'undefined' && 'createWritable' in FileSystemFileHandle.prototype,
    'Keep screen awake (Wake Lock)': 'wakeLock' in navigator,
    'Share sheet with files': !!navigator.canShare,
    'Offline support (service worker)': 'serviceWorker' in navigator,
    'Exact video frames on screen (requestVideoFrameCallback)': 'requestVideoFrameCallback' in HTMLVideoElement.prototype,
    'Pinch events (GestureEvent)': typeof window.GestureEvent !== 'undefined',
  }
  for (const [label, ok] of Object.entries(has)) add('env', ok ? 'ok' : 'warn', label, ok ? 'yes' : 'no')
}

// ------------------------------------------------------------------ 2 · photos and videos

/** Rejects after ms, naming the stage, so one stuck file never stalls the rest. */
function within(promise, ms, stage) {
  let timer
  return Promise.race([
    promise,
    new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(`no answer after ${ms / 1000} s (${stage})`)), ms) }),
  ]).finally(() => clearTimeout(timer))
}

function loadImage(url) {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.onload = () => resolve(img)
    img.onerror = () => reject(new Error('could not decode'))
    img.src = url
  })
}

function once(target, ok, bad = 'error') {
  return new Promise((resolve, reject) => {
    const done = () => { target.removeEventListener(ok, done); target.removeEventListener(bad, fail); resolve() }
    const fail = () => { target.removeEventListener(ok, done); target.removeEventListener(bad, fail); reject(new Error(target.error?.message || `${bad} event`)) }
    target.addEventListener(ok, done)
    target.addEventListener(bad, fail)
  })
}

const videoHost = () => {
  // iOS loads video data more reliably for an element in the page (kept tiny and invisible).
  let host = document.getElementById('video-host')
  if (!host) {
    host = document.createElement('div')
    host.id = 'video-host'
    document.body.append(host)
  }
  return host
}

async function checkImage(file, url, base, stages) {
  const t0 = performance.now()
  stages.push('decode')
  const img = await within(loadImage(url), 15000, 'decoding the picture')
  const t = performance.now() - t0
  let bitmap = ''
  if ('createImageBitmap' in window) {
    stages.push('bitmap')
    try {
      const b = await within(createImageBitmap(file, { imageOrientation: 'from-image' }), 15000, 'createImageBitmap')
      bitmap = `, bitmap ${b.width}×${b.height}`
      b.close()
    } catch (e) { bitmap = `, bitmap failed (${errText(e)})` }
  }
  const heic = /heic|heif/i.test(file.type) || /\.hei[cf]$/i.test(file.name)
  add('media', 'ok', `${file.name}${heic ? ' (HEIC)' : ''}`,
    `${base}, ${img.naturalWidth}×${img.naturalHeight} ${img.naturalHeight > img.naturalWidth ? 'portrait' : img.naturalHeight < img.naturalWidth ? 'landscape' : 'square'}, decoded in ${ms(t)}${bitmap}`)
}

async function checkVideo(file, url, base, stages) {
  const t0 = performance.now()
  const v = document.createElement('video')
  v.muted = true
  v.playsInline = true
  v.setAttribute('playsinline', '')
  v.preload = 'auto'
  videoHost().append(v)
  try {
    stages.push('metadata')
    const meta = once(v, 'loadedmetadata')
    v.src = url
    v.load()
    await within(meta, 15000, 'reading the video header')
    const info = `${base}, ${v.videoWidth}×${v.videoHeight}, ${Number.isFinite(v.duration) ? `${v.duration.toFixed(1)} s` : 'unknown length'}`
    stages.push('first frame')
    if (v.readyState < 2) await within(once(v, 'loadeddata'), 15000, 'loading the first frame')
    stages.push('seek')
    const target = Number.isFinite(v.duration) ? Math.max(0, v.duration / 2) : 0
    if (target > 0.05) {
      const seeked = once(v, 'seeked')
      v.currentTime = target
      await within(seeked, 15000, 'jumping to the middle')
    }
    stages.push('grab')
    const c = document.createElement('canvas')
    c.width = 320
    c.height = Math.max(1, Math.round(320 * (v.videoHeight / Math.max(1, v.videoWidth))))
    const ctx = c.getContext('2d')
    ctx.drawImage(v, 0, 0, c.width, c.height)
    const px = ctx.getImageData(c.width >> 1, c.height >> 1, 1, 1).data
    const blank = px[3] === 0
    add('media', blank ? 'warn' : 'ok', file.name,
      `${info}, middle frame ${blank ? 'came back empty' : 'grabbed'} after ${ms(performance.now() - t0)}`)
  } finally {
    v.removeAttribute('src')
    v.load()
    v.remove()
  }
}

async function checkFile(file) {
  const video = file.type.startsWith('video/') || /\.(mov|mp4|m4v)$/i.test(file.name)
  const base = `${file.type || 'unknown type'}, ${mb(file.size)}`
  const url = URL.createObjectURL(file)
  const stages = []
  try {
    if (video) await checkVideo(file, url, base, stages)
    else await checkImage(file, url, base, stages)
  } catch (e) {
    add('media', 'error', file.name || '(no name)', `${base}: ${errText(e)} [stages: ${stages.join(' → ')}]`)
  } finally {
    URL.revokeObjectURL(url)
  }
}

$('pick').addEventListener('change', async (e) => {
  const files = [...(e.target.files || [])]
  add('media', 'info', 'Picked', `${files.length} file(s): ${files.map((f) => f.type || '?').join(', ')}`)
  for (const f of files) {
    try { await checkFile(f) } catch (err) { add('media', 'error', f.name || '(no name)', errText(err)) }
  }
  add('media', 'info', 'Done', `${files.length} checked`)
  e.target.value = ''
})

// ------------------------------------------------------------------ 3 · video codecs and encoding

const DECODE_CONFIGS = {
  'H.264 (most videos)': { codec: 'avc1.640028', codedWidth: 1920, codedHeight: 1080 },
  'HEVC (iPhone camera)': { codec: 'hvc1.1.6.L123.B0', codedWidth: 3840, codedHeight: 2160 },
  'HEVC 10-bit HDR (iPhone camera)': { codec: 'hvc1.2.4.L153.B0', codedWidth: 3840, codedHeight: 2160 },
}

async function checkEncode() {
  $('encode').disabled = true
  let lock = null
  try {
    if ('wakeLock' in navigator) {
      try {
        lock = await navigator.wakeLock.request('screen')
        add('encode', 'ok', 'Keep screen awake', 'granted')
      } catch (e) { add('encode', 'warn', 'Keep screen awake', errText(e)) }
    }
    if (!('VideoEncoder' in window)) {
      add('encode', 'error', 'Video encoder', 'not available: the phone could not make video files')
      return
    }
    for (const [label, cfg] of Object.entries(DECODE_CONFIGS)) {
      try {
        const r = await VideoDecoder.isConfigSupported(cfg)
        add('encode', r.supported ? 'ok' : 'warn', `Decode ${label}`, r.supported ? 'yes' : 'no')
      } catch (e) { add('encode', 'warn', `Decode ${label}`, errText(e)) }
    }
    const candidates = [
      ['H.264 High 1080p', { codec: 'avc1.640028', width: 1920, height: 1080, bitrate: 8_000_000, framerate: 30 }],
      ['H.264 Baseline 1080p', { codec: 'avc1.42E028', width: 1920, height: 1080, bitrate: 8_000_000, framerate: 30 }],
      ['HEVC 1080p', { codec: 'hvc1.1.6.L120.B0', width: 1920, height: 1080, bitrate: 6_000_000, framerate: 30 }],
    ]
    let chosen = null
    for (const [label, cfg] of candidates) {
      try {
        const r = await VideoEncoder.isConfigSupported(cfg)
        add('encode', r.supported ? 'ok' : 'warn', `Encode ${label}`, r.supported ? 'yes' : 'no')
        if (r.supported && !chosen) chosen = [label, cfg]
      } catch (e) { add('encode', 'warn', `Encode ${label}`, errText(e)) }
    }
    if (!chosen) {
      add('encode', 'error', 'Encode test', 'no video format can be encoded')
      return
    }
    const [label, cfg] = chosen
    const frames = 90
    let bytes = 0
    let chunks = 0
    let failure = null
    const enc = new VideoEncoder({
      output: (chunk) => { bytes += chunk.byteLength; chunks += 1 },
      error: (e) => { failure = e },
    })
    enc.configure(cfg)
    const canvas = 'OffscreenCanvas' in window ? new OffscreenCanvas(cfg.width, cfg.height) : Object.assign(document.createElement('canvas'), { width: cfg.width, height: cfg.height })
    const ctx = canvas.getContext('2d')
    const t0 = performance.now()
    for (let i = 0; i < frames; i++) {
      const hue = (i * 4) % 360
      ctx.fillStyle = `hsl(${hue} 60% 50%)`
      ctx.fillRect(0, 0, cfg.width, cfg.height)
      ctx.fillStyle = '#fff'
      ctx.beginPath()
      ctx.arc(cfg.width * (i / frames), cfg.height / 2, 120, 0, Math.PI * 2)
      ctx.fill()
      const frame = new VideoFrame(canvas, { timestamp: Math.round((i * 1e6) / cfg.framerate) })
      enc.encode(frame, { keyFrame: i % 60 === 0 })
      frame.close()
      while (enc.encodeQueueSize > 8) await new Promise((r) => setTimeout(r, 0))
    }
    await enc.flush()
    enc.close()
    const t = (performance.now() - t0) / 1000
    if (failure) add('encode', 'error', `Encode ${label}`, errText(failure))
    else {
      const speed = frames / t
      add('encode', speed >= 30 ? 'ok' : 'warn', `Encoded ${frames} frames (${label})`,
        `${t.toFixed(2)} s = ${speed.toFixed(0)} frames/s (${(speed / 30).toFixed(1)}× real time), ${chunks} chunks, ${mb(bytes)}`)
    }
  } catch (e) {
    add('encode', 'error', 'Encode test', errText(e))
  } finally {
    if (lock) lock.release().catch(() => {})
    $('encode').disabled = false
  }
}
$('encode').addEventListener('click', checkEncode)

// ------------------------------------------------------------------ 4 · storage

const TEST_BYTES = 50 * 1048576

function idb(op) {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open('fpa-phone-check', 1)
    open.onupgradeneeded = () => open.result.createObjectStore('blobs')
    open.onerror = () => reject(open.error)
    open.onsuccess = () => {
      const db = open.result
      const tx = db.transaction('blobs', 'readwrite')
      const store = tx.objectStore('blobs')
      const req = op(store)
      tx.oncomplete = () => { db.close(); resolve(req?.result) }
      tx.onerror = () => { db.close(); reject(tx.error) }
    }
  })
}

async function checkStorage() {
  $('storage').disabled = true
  try {
    const est = await navigator.storage?.estimate?.()
    if (est) add('storage', 'info', 'Space for this app', `${mb(est.usage || 0)} used of ${mb(est.quota || 0)}`)
    if (navigator.storage?.persist) {
      const before = await navigator.storage.persisted()
      const granted = before || await navigator.storage.persist()
      add('storage', granted ? 'ok' : 'warn', 'Keep data (persistent storage)',
        granted ? 'granted: Safari should not clear it' : 'not granted: Safari may clear unused data (try again from the Home Screen)')
    } else add('storage', 'warn', 'Keep data (persistent storage)', 'not available')

    const blob = new Blob([new Uint8Array(TEST_BYTES)])
    try {
      const t0 = performance.now()
      await idb((s) => s.put(blob, 'test'))
      const back = await idb((s) => s.get('test'))
      add('storage', back?.size === TEST_BYTES ? 'ok' : 'error', 'Database (IndexedDB) 50 MB',
        back?.size === TEST_BYTES ? `written and read back in ${ms(performance.now() - t0)}` : `read back ${back?.size ?? 'nothing'}`)
      await idb((s) => s.delete('test'))
    } catch (e) { add('storage', 'error', 'Database (IndexedDB) 50 MB', errText(e)) }

    if (navigator.storage?.getDirectory) {
      try {
        const root = await navigator.storage.getDirectory()
        const fh = await root.getFileHandle('fpa-check.bin', { create: true })
        if ('createWritable' in fh) {
          const t0 = performance.now()
          const w = await fh.createWritable()
          await w.write(blob)
          await w.close()
          const f = await fh.getFile()
          add('storage', f.size === TEST_BYTES ? 'ok' : 'error', 'Private files (OPFS) 50 MB',
            `written and read back in ${ms(performance.now() - t0)}`)
        } else {
          add('storage', 'warn', 'Private files (OPFS)', 'available, but writing needs a background worker on this Safari')
        }
        await root.removeEntry('fpa-check.bin')
      } catch (e) { add('storage', 'error', 'Private files (OPFS)', errText(e)) }
    }
  } catch (e) {
    add('storage', 'error', 'Storage test', errText(e))
  } finally {
    $('storage').disabled = false
  }
}
$('storage').addEventListener('click', checkStorage)

// ------------------------------------------------------------------ 5 · share sheet

async function checkShare() {
  try {
    const c = document.createElement('canvas')
    c.width = 1080
    c.height = 1080
    const ctx = c.getContext('2d')
    const g = ctx.createLinearGradient(0, 0, 1080, 1080)
    g.addColorStop(0, '#e8a33d')
    g.addColorStop(1, '#3d6ee8')
    ctx.fillStyle = g
    ctx.fillRect(0, 0, 1080, 1080)
    ctx.fillStyle = '#fff'
    ctx.font = 'bold 72px -apple-system, system-ui, sans-serif'
    ctx.textAlign = 'center'
    ctx.fillText('FPA phone check', 540, 560)
    const blob = await new Promise((r) => c.toBlob(r, 'image/jpeg', 0.9))
    const file = new File([blob], 'fpa-phone-check.jpg', { type: 'image/jpeg' })
    if (!navigator.canShare?.({ files: [file] })) {
      add('share', 'error', 'Share sheet with files', 'not possible here')
      return
    }
    await navigator.share({ files: [file], title: 'FPA phone check' })
    add('share', 'ok', 'Share sheet', 'opened and finished (check Photos for the picture)')
  } catch (e) {
    add('share', e?.name === 'AbortError' ? 'warn' : 'error', 'Share sheet', e?.name === 'AbortError' ? 'cancelled' : errText(e))
  }
}
$('share').addEventListener('click', checkShare)

// ------------------------------------------------------------------ 6 · touch

function setupPinch() {
  // Like the Photos app: the spot between your fingers stays under them while you pinch,
  // and moving both fingers moves the picture. One finger drags.
  const box = $('pinch')
  const out = $('pinchOut')
  let scale = 1
  let x = 0
  let y = 0
  const pointers = new Map()
  let pinch = null
  const show = () => {
    out.textContent = `scale ${scale.toFixed(2)} · moved ${Math.round(x)}, ${Math.round(y)}`
    out.style.transform = `translate3d(${x}px, ${y}px, 0) scale(${scale})`
  }
  /** The element's untransformed centre on screen (it is centred in the box). */
  const centre = () => {
    const r = box.getBoundingClientRect()
    return [r.left + r.width / 2, r.top + r.height / 2]
  }
  const startPinch = () => {
    const [a, b] = [...pointers.values()]
    const [cx, cy] = centre()
    const mx = (a[0] + b[0]) / 2
    const my = (a[1] + b[1]) / 2
    // The point of the element under the fingers, in its own (unscaled) coordinates.
    pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1, scale, qx: (mx - cx - x) / scale, qy: (my - cy - y) / scale }
  }
  box.addEventListener('pointerdown', (e) => {
    try { box.setPointerCapture(e.pointerId) } catch { /* not an active pointer */ }
    pointers.set(e.pointerId, [e.clientX, e.clientY])
    if (pointers.size === 2) startPinch()
  })
  box.addEventListener('pointermove', (e) => {
    if (!pointers.has(e.pointerId)) return
    const [px, py] = pointers.get(e.pointerId)
    pointers.set(e.pointerId, [e.clientX, e.clientY])
    if (pointers.size === 1) {
      x += e.clientX - px
      y += e.clientY - py
    } else if (pointers.size === 2 && pinch) {
      const [a, b] = [...pointers.values()]
      const [cx, cy] = centre()
      const mx = (a[0] + b[0]) / 2
      const my = (a[1] + b[1]) / 2
      scale = Math.max(0.2, Math.min(8, pinch.scale * (Math.hypot(a[0] - b[0], a[1] - b[1]) / pinch.d)))
      x = mx - cx - pinch.qx * scale
      y = my - cy - pinch.qy * scale
    }
    show()
  })
  const end = (e) => {
    pointers.delete(e.pointerId)
    pinch = null
    if (pointers.size === 2) startPinch()
  }
  box.addEventListener('pointerup', end)
  box.addEventListener('pointercancel', end)
  // Safari's own pinch events: stop them zooming the page while inside the box.
  box.addEventListener('gesturestart', (e) => e.preventDefault())
  box.addEventListener('gesturechange', (e) => e.preventDefault())
  box.addEventListener('gestureend', (e) => e.preventDefault())
}

// ------------------------------------------------------------------ 7 · home screen / offline

async function checkInstall() {
  add('install', standalone ? 'ok' : 'info', 'Opened from the Home Screen', standalone ? 'yes' : 'not yet')
  if (!('serviceWorker' in navigator)) {
    add('install', 'error', 'Offline support', 'not available')
    return
  }
  if (!window.isSecureContext) {
    add('install', 'error', 'Offline support', 'needs an https:// address')
    return
  }
  try {
    const reg = await navigator.serviceWorker.register('/phone-check-sw.js')
    await navigator.serviceWorker.ready
    add('install', 'ok', 'Offline support', `ready${navigator.serviceWorker.controller ? ', this page came from it' : ' (reload once to use it)'}`)
    void reg
  } catch (e) {
    add('install', 'error', 'Offline support', errText(e))
  }
  add('install', navigator.onLine ? 'info' : 'ok', 'Network', navigator.onLine ? 'online' : 'offline, and the page still opened')
}

// ------------------------------------------------------------------ report

function reportText() {
  const lines = [`FPA phone check · ${new Date().toISOString()}`]
  for (const [section, items] of Object.entries(report)) {
    lines.push('', `[${section}]`)
    for (const it of items) lines.push(`${it.status.toUpperCase().padEnd(5)} ${it.label}${it.detail ? `: ${it.detail}` : ''}`)
  }
  return lines.join('\n')
}

$('copy').addEventListener('click', async () => {
  const text = reportText()
  try {
    await navigator.clipboard.writeText(text)
    $('copied').textContent = 'Copied. Paste it into the chat.'
  } catch {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.className = 'report-fallback'
    document.querySelector('footer').append(ta)
    ta.select()
    $('copied').textContent = 'Select the text below and copy it.'
  }
})

checkEnv()
setupPinch()
checkInstall()
