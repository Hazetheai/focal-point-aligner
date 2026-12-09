// How long one still stays on screen in a sequence: `hold_frames`, counted in frames at
// Montage's 60 fps. Unset = the player's pace. Shared by the desktop and the phone app.

export const HOLD_FPS = 60
export const HOLD_MIN = 1
export const HOLD_MAX = 600

/** Slider stops: single frames at the fast end, whole seconds at the slow end. */
export const HOLD_STEPS = [1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 18, 24, 30, 36, 45, 60, 75, 90, 120, 150, 180, 240, 300, 360, 480, 600]

/** The player's paces (the default when a still has no hold of its own). */
export const PACES = [
  { id: '6f', label: '6f', ms: 100, title: '6 frames each (0.1 s at 60 fps): a fast cut' },
  { id: '12f', label: '12f', ms: 200, title: '12 frames each (0.2 s at 60 fps)' },
  { id: '0.5s', label: '½ s', ms: 500, title: 'Half a second each' },
  { id: '1s', label: '1 s', ms: 1000, title: 'One second each' },
  { id: '2s', label: '2 s', ms: 2000, title: 'Two seconds each (Montage’s first draft for cutting by hand)' },
]
export const PACE_KEY = 'fpa-play-pace'
export const PACE_EVENT = 'fpa-play-pace'

export function readPace() {
  try {
    const id = localStorage.getItem(PACE_KEY)
    return PACES.find((p) => p.id === id) || PACES[2]
  } catch {
    return PACES[2]
  }
}

export function writePace(p) {
  try { localStorage.setItem(PACE_KEY, p.id) } catch { /* private mode */ }
  window.dispatchEvent(new CustomEvent(PACE_EVENT, { detail: p.id }))
}

export function normalizeHold(frames) {
  const n = Math.round(Number(frames))
  if (!Number.isFinite(n) || frames == null) return null
  return Math.max(HOLD_MIN, Math.min(HOLD_MAX, n))
}

export const framesToMs = (frames) => (frames * 1000) / HOLD_FPS
export const msToFrames = (ms) => Math.max(HOLD_MIN, Math.round((ms * HOLD_FPS) / 1000))

/** How long a still holds: its own hold, else the pace. */
export function holdMs(item, pace) {
  const h = normalizeHold(item?.hold_frames)
  return h ? framesToMs(h) : pace.ms
}

/** Index of the slider stop nearest to `frames`. */
export function stepIndex(frames) {
  let best = 0
  HOLD_STEPS.forEach((v, i) => { if (Math.abs(v - frames) < Math.abs(HOLD_STEPS[best] - frames)) best = i })
  return best
}

/** "12f · 0.2 s", "90f · 1.5 s". */
export function holdLabel(frames) {
  const s = frames / HOLD_FPS
  const sec = s < 1 ? s.toFixed(2).replace(/0$/, '') : String(Math.round(s * 10) / 10)
  return `${frames}f · ${sec} s`
}
