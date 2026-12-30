// The part of a clip its timeline shows: {zoom, start}. Zoom 1 is the whole clip, start the frame at
// the left edge (it can lie before frame 0: zoomed in, the first and last frame keep clear of the
// screen's edges, where the phone's own swipes begin). `n` frames on a track `w` px wide.

export const FRAME_PX = 48 // zoomed in all the way: this far from one frame to the next
export const STEP = 4 // one tap on Zoom
export const WHOLE = { zoom: 1, start: 0 }
const EDGE_PX = 48
const SNAP_PX = 10

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v))
const last = (n) => Math.max(1, n - 1)

export const maxZoom = (n, w) => (w > 0 ? Math.max(1, (FRAME_PX * last(n)) / w) : 1)
export const pxPerFrame = (view, n, w) => (w / last(n)) * view.zoom
export const xOf = (view, n, w, frame) => (frame - view.start) * pxPerFrame(view, n, w)

function fit(zoom, start, n, w) {
  const z = clamp(zoom, 1, maxZoom(n, w))
  if (!(w > 0) || z === 1) return WHOLE
  const pad = (EDGE_PX * (1 - 1 / z)) / pxPerFrame({ zoom: z }, n, w)
  return { zoom: z, start: clamp(start, -pad, last(n) + pad - last(n) / z) }
}

/** Zoom to `zoom` with `frame` at `x` px. */
export const zoomAt = (n, w, zoom, frame, x) => {
  const z = clamp(zoom, 1, maxZoom(n, w))
  return fit(z, frame - x / pxPerFrame({ zoom: z }, n, w), n, w)
}

/** Move by `px` along the clip. */
export const pan = (view, n, w, px) => fit(view.zoom, view.start + px / pxPerFrame(view, n, w), n, w)

/** The same view when it shows `frame`, else one with it in the middle. */
export function follow(view, n, w, frame) {
  if (view.zoom === 1 || !(w > 0)) return view
  const x = xOf(view, n, w, frame)
  return x >= 0 && x <= w ? view : zoomAt(n, w, view.zoom, frame, w / 2)
}

/** The frames a..b with some room on both sides. */
export function showRange(n, w, a, b) {
  if (a <= 0 && b >= n - 1) return WHOLE
  return zoomAt(n, w, (0.6 * last(n)) / Math.max(1, b - a), (a + b) / 2, w / 2)
}

/** The frame at `x`; on one of `marks` when near it, unless single frames are far enough apart to aim at. */
export function frameAt(view, n, w, x, marks = []) {
  const ppf = pxPerFrame(view, n, w)
  if (ppf < 4) {
    const away = (m) => Math.abs(xOf(view, n, w, m) - x)
    const near = marks.reduce((best, m) => (best == null || away(m) < away(best) ? m : best), null)
    if (near != null && away(near) < SNAP_PX) return near
  }
  return clamp(Math.round(view.start + x / ppf), 0, n - 1)
}

/** Every how many frames a line is drawn, 8 px apart or more. */
export function tickEvery(ppf) {
  for (let ten = 1; ; ten *= 10) for (const k of [1, 2, 5]) if (k * ten * ppf >= 8) return k * ten
}

/** "3 frames · 0.10 s": the last frame counts for as long as it shows. */
export function lengthText(times, fps, a, b) {
  const one = 1 / (fps || 30)
  const s = (times?.[b] ?? b * one) - (times?.[a] ?? a * one) + one
  const count = b - a + 1
  const long = s >= 60 ? `${Math.floor(Math.round(s) / 60)}:${String(Math.round(s) % 60).padStart(2, '0')} min` : `${s.toFixed(s < 10 ? 2 : 1)} s`
  return `${count} frame${count === 1 ? '' : 's'} · ${long}`
}
