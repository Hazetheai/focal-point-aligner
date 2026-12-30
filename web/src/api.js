const isTauri = () => typeof window !== 'undefined' && Boolean(window.__TAURI_INTERNALS__)

/** The desktop app's own engine: { port, parent: the app's process } (src-tauri/src/lib.rs). The port is not
 *  always 8765: another copy of the app can have that one. */
const ENGINE = (isTauri() && !import.meta.env.VITE_API_URL && window.fpaEngine) || null

export const API_BASE = isTauri()
  ? (import.meta.env.VITE_API_URL || `http://127.0.0.1:${ENGINE?.port || 8765}`)
  : (import.meta.env.VITE_API_URL || '')

let ownEngine = !ENGINE
/** Two copies opened in the same second can choose the same port, and only one engine gets it: never work with the other's. */
async function checkEngine() {
  const { parent } = await (await fetch(`${API_BASE}/health`)).json()
  if (parent !== ENGINE.parent) {
    throw Object.assign(new Error('Another Focal Point Aligner was opened at the same time and got in the way of this one. '
      + 'Close this window and open the app again.'), { otherEngine: true })
  }
  ownEngine = true
}

/** The set on this page. The engine holds one open set: with another one opened in a second window, a
 *  change made here would land on that one's pictures, so the engine refuses it (api/app.py, SameSet). */
let setHere = null
export function onSet(folder) { setHere = folder || null }

const changes = new Set() // requests that change something, on their way

function req(path, opts = {}) {
  const job = send(path, opts)
  if (opts.method) {
    changes.add(job)
    const done = () => changes.delete(job)
    job.then(done, done)
  }
  return job
}

let lastChange = null
/** `save()` sends the edit in progress when the desktop app closes. Returns a function that forgets it. */
export function onClosing(save) {
  lastChange = save
  return () => { if (lastChange === save) lastChange = null }
}
/** The desktop app calls this before it stops the engine, and waits a moment for it (src-tauri/src/lib.rs). */
if (typeof window !== 'undefined') {
  window.fpaBeforeClosing = async () => {
    await lastChange?.().catch(() => {})
    while (changes.size) {
      await Promise.allSettled(changes)
      await new Promise((r) => { setTimeout(r) }) // what follows from an answer (Enter: save, then the next picture)
    }
  }
}

async function send(path, opts) {
  if (!ownEngine) await checkEngine()
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...(opts.method && setHere && { 'X-Set': encodeURIComponent(setHere) }), ...(opts.headers || {}) },
    ...opts,
  })
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = await res.json()
      detail = body.detail || JSON.stringify(body)
    } catch {
      /* ignore */
    }
    throw new Error(detail)
  }
  const ct = res.headers.get('content-type') || ''
  if (ct.includes('text/event-stream')) return res
  if (ct.includes('application/json')) return res.json()
  return res
}

/** Consume a Server-Sent Events response; calls onEvent for each `data:` payload. Returns the last event. */
export async function readSse(res, onEvent) {
  if (!res.body) {
    const text = await res.text()
    let last = null
    for (const block of text.split('\n\n')) {
      const line = block.split('\n').find((l) => l.startsWith('data: '))
      if (!line) continue
      last = JSON.parse(line.slice(6))
      onEvent?.(last)
    }
    return last
  }
  const reader = res.body.getReader()
  const dec = new TextDecoder()
  let buf = ''
  let last = null
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buf += dec.decode(value, { stream: true })
    const parts = buf.split('\n\n')
    buf = parts.pop() || ''
    for (const chunk of parts) {
      const line = chunk.split('\n').find((l) => l.startsWith('data: '))
      if (!line) continue
      try {
        last = JSON.parse(line.slice(6))
      } catch {
        continue
      }
      onEvent?.(last)
    }
  }
  return last
}

export const api = {
  health: () => req('/health'),
  prefs: () => req('/prefs'),
  savePrefs: (body) => req('/prefs', { method: 'POST', body: JSON.stringify(body) }),
  openSession: (body) => req('/session', { method: 'POST', body: JSON.stringify(body) }),
  session: () => req('/session'),
  closeSession: () => req('/session', { method: 'DELETE' }),
  setTarget: (body) => req('/session/target', { method: 'POST', body: JSON.stringify(body) }),
  setFocal: (body, opts) => req('/focal', { method: 'POST', body: JSON.stringify(body), ...opts }),
  clearFocal: (index) => req(`/focal${index != null ? `?index=${index}` : ''}`, { method: 'DELETE' }),
  confirm: () => req('/confirm', { method: 'POST' }),
  navigate: (body) => req('/navigate', { method: 'POST', body: JSON.stringify(body) }),
  discard: (index) => req(`/discard${index != null ? `?index=${index}` : ''}`, { method: 'POST' }),
  duplicate: () => req('/duplicate', { method: 'POST' }),
  tags: () => req('/tags'),
  editTags: (body) => req('/tags', { method: 'POST', body: JSON.stringify(body) }),
  montage: () => req('/montage'),
  montageOpen: (body = {}) => req('/montage/open', { method: 'POST', body: JSON.stringify(body) }),
  order: (order) => req('/order', { method: 'POST', body: JSON.stringify({ order }) }),
  shift: (direction) => req(`/shift?direction=${direction}`, { method: 'POST' }),
  setMode: (mode) => req('/mode', { method: 'POST', body: JSON.stringify({ mode }) }),
  crop: (idx, orientation) => req(`/crop/${idx}${orientation ? `?orientation=${orientation}` : ''}`),
  export: (body) => req('/export', { method: 'POST', body: JSON.stringify(body) }),
  reset: () => req('/reset', { method: 'POST' }),
  openBatch: (root) => req('/batch', { method: 'POST', body: JSON.stringify({ root }) }),
  getBatch: () => req('/batch'),
  batchNext: () => req('/batch/next', { method: 'POST' }),
  merge: (body) => req('/batch/merge', { method: 'POST', body: JSON.stringify(body) }),
  fixExtensions: (body) => req('/media/fix-extensions', { method: 'POST', body: JSON.stringify(body) }),
  workdir: () => req('/workdir'),
  workdirOpen: (path) => req('/workdir/open', { method: 'POST', body: JSON.stringify({ path }) }),
  workdirAdd: (paths, expand = false) => req('/workdir/add', { method: 'POST', body: JSON.stringify({ paths, expand }) }),
  workdirImportArchive: (path) => req('/workdir/import-archive', { method: 'POST', body: JSON.stringify({ path }) }),
  phoneFind: (everything = false) => req(`/workdir/phone?everything=${everything}`),
  phoneFolders: (body) => req('/workdir/phone/folders', { method: 'POST', body: JSON.stringify(body) }),
  phoneAdd: (body) => req('/workdir/phone/add', { method: 'POST', body: JSON.stringify(body) }),
  phoneCancel: () => req('/workdir/phone/cancel', { method: 'POST', body: '{}' }),
  workdirMode: (mode) => req('/workdir/mode', { method: 'POST', body: JSON.stringify({ mode }) }),
  workdirRemove: (name) => req('/workdir/remove', { method: 'POST', body: JSON.stringify({ name }) }),
  workdirOpenSet: (name) => req('/workdir/open-set', { method: 'POST', body: JSON.stringify({ name }) }),
  workdirNext: (reset = false) => req('/workdir/next', { method: 'POST', body: JSON.stringify({ reset }) }),
  workdirMerge: (names, destName, useAligned = true) => req('/workdir/merge', { method: 'POST', body: JSON.stringify({ names, dest_name: destName, use_aligned: useAligned }) }),
  workdirFixExtensions: (dryRun = false) => req('/workdir/fix-extensions', { method: 'POST', body: JSON.stringify({ dry_run: dryRun }) }),
  setFraming: (body) => req('/framing', { method: 'POST', body: JSON.stringify(body) }),
  diagnostics: () => req('/diagnostics'),
  sessionDefaults: (body) => req('/session/defaults', { method: 'POST', body: JSON.stringify(body) }),
  restoreDiscarded: (name) => req('/discard/restore', { method: 'POST', body: JSON.stringify({ name }) }),
  moveAligned: (root) => req(`/batch/move-aligned${root ? `?root=${encodeURIComponent(root)}` : ''}`, { method: 'POST' }),
  importDownload: (body) => req('/import/download', { method: 'POST', body: JSON.stringify(body) }),
  arrangeAuto: (body) => req('/arrange/auto', { method: 'POST', body: JSON.stringify(body) }),
  arrangeSlot: (body) => req('/arrange/slot', { method: 'POST', body: JSON.stringify(body) }),
  arrangeRecall: (body) => req('/arrange/recall', { method: 'POST', body: JSON.stringify(body) }),
  arrangeLeave: (body) => req('/arrange/leave', { method: 'POST', body: JSON.stringify(body || { commit: true }) }),
  arrangeReverse: () => req('/arrange/reverse', { method: 'POST', body: '{}' }),
  arrangeClear: (body) => req('/arrange/clear', { method: 'POST', body: JSON.stringify(body || {}) }),
  videoRange: (body) => req('/video/range', { method: 'POST', body: JSON.stringify(body) }),
  videoSplit: (body) => req('/video/split', { method: 'POST', body: JSON.stringify(body) }),
  videoStills: (body) => req('/video/stills', { method: 'POST', body: JSON.stringify(body) }),
  videoStillsCancel: () => req('/video/stills/cancel', { method: 'POST', body: '{}' }),
  videoStillsUndo: (token) => req('/video/stills/undo', { method: 'POST', body: JSON.stringify({ token }) }),
  videoKeyframe: (body) => req('/video/keyframe', { method: 'POST', body: JSON.stringify(body) }),
  videoKeyframeMove: (body) => req('/video/keyframe/move', { method: 'POST', body: JSON.stringify(body) }),
  videoKeyframeEase: (body) => req('/video/keyframe/ease', { method: 'POST', body: JSON.stringify(body) }),
  videoKeyframeDelete: (body) => req('/video/keyframe/delete', { method: 'POST', body: JSON.stringify(body) }),
}

/** A picture of the open set. Every <img> and Image() that shows one needs crossOrigin="anonymous": without it the
 *  engine cannot tell the desktop app's window from a web page elsewhere, and refuses (api/app.py, OwnPagesOnly).
 *  cors=1: an address of its own, so that a picture kept by the browser from before is not used for it. */
export function mediaUrl(kind, idx, extra = '') {
  return `${API_BASE}/media/${kind}/${idx}${extra ? `${extra}&` : '?'}cors=1`
}

export async function pickFolder(title = 'Select folder') {
  if (isTauri()) {
    try {
      const { open } = await import('@tauri-apps/plugin-dialog')
      // Cancelled = null: do not open the engine's picker after it (a second window).
      return (await open({ directory: true, multiple: false, title })) || null
    } catch {
      /* no dialog plugin: fall through to the local API picker */
    }
  }
  const data = await req('/dialog/folder', {
    method: 'POST',
    body: JSON.stringify({ title }),
  })
  return data.path || null
}

/** Several folders at once (macOS, Windows, zenity); one folder elsewhere. Returns [] when cancelled. */
export async function pickFolders(title = 'Select folders') {
  if (isTauri()) {
    try {
      const { open } = await import('@tauri-apps/plugin-dialog')
      const picked = await open({ directory: true, multiple: true, title })
      if (picked) return Array.isArray(picked) ? picked : [picked]
      return []
    } catch {
      /* fall through to the local API picker */
    }
  }
  const data = await req('/dialog/folder', {
    method: 'POST',
    body: JSON.stringify({ title, multiple: true }),
  })
  return data.paths || []
}

/** One file; `types` are extensions, `label` names the filter (e.g. 'Zip archive'). */
export async function pickFile(title = 'Select file', types = ['txt'], label = 'Text') {
  if (isTauri()) {
    try {
      const { open } = await import('@tauri-apps/plugin-dialog')
      const path = await open({
        directory: false,
        multiple: false,
        title,
        filters: types?.length ? [{ name: label, extensions: types }] : undefined,
      })
      return path || null
    } catch {
      /* no dialog plugin: fall through to the local API picker */
    }
  }
  const data = await req('/dialog/file', {
    method: 'POST',
    body: JSON.stringify({ title, types, label }),
  })
  return data.path || null
}

export function isTauriApp() {
  return isTauri()
}
