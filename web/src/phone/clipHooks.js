// Clip state shared by Focal and Preview: the playhead (which can sit outside the trim while
// you look for a new In / Out), the frame it shows, and playback of the trim.
import { useEffect, useRef, useState } from 'react'
import { flushSync } from 'react-dom'
import { isVideo, rangeOf, withRange } from '../engine/clip.js'
import { emptyCanvas, framePainter } from '../engine/framePainter.js'
import { playFrames } from '../engine/playback.js'
import { frameBitmap, holdBitmap, readerFor, refreshClipThumb, workBitmap } from './store.js'

/** [head, setHead(n, {final})]: inside the trim the head is saved as the work frame. */
export function useClipHead(item, updateItem) {
  const video = isVideo(item)
  const saved = video ? rangeOf(item).work : 0
  const [head, setHeadState] = useState({ id: item?.id, n: saved })
  const thumbTimer = useRef(null)
  const moved = useRef(null) // the clip whose playhead moved, as it is now
  useEffect(() => { if (item && item.id === moved.current?.id) moved.current = item })
  const n = head.id === item?.id ? head.n : saved
  useEffect(() => () => clearTimeout(thumbTimer.current), [])
  const setHead = (frame, { final = false } = {}) => {
    if (!video) return
    const { n: count, inF, outF } = rangeOf(item)
    const f = Math.max(0, Math.min(count - 1, Math.round(frame)))
    setHeadState({ id: item.id, n: f })
    if (f >= inF && f <= outF && (f !== rangeOf(item).work || final)) {
      updateItem(item.id, (it) => withRange(it, { work_frame: f }))
    }
    if (final) {
      clearTimeout(thumbTimer.current)
      moved.current = item
      // The thumbnail shows the playhead frame (as on the desktop): re-make it once settled, also
      // when another picture is open by then.
      thumbTimer.current = setTimeout(() => refreshClipThumb(moved.current).catch(() => {}), 400) // fails when the clip was removed
    }
  }
  return [n, setHead]
}

/** The bitmap to show: a photo's working copy, or frame `n` of a clip (last one held while decoding). */
export function useFrame(item, n) {
  const [got, setGot] = useState(null)
  const release = useRef(null) // lets go of the bitmap shown now (see holdBitmap)
  const video = isVideo(item)
  const key = item ? (video ? `${item.id}@${n}` : item.id) : ''
  useEffect(() => {
    let alive = true
    if (!key) return undefined
    const p = video ? frameBitmap(item, n) : workBitmap(item)
    p.then((b) => {
      if (!alive || !b || !b.width) return // a closed bitmap has no size
      // Hold the new one before letting go of the old, in the same step as showing it.
      const prev = release.current
      release.current = holdBitmap(b)
      prev?.()
      setGot({ id: item.id, b })
    }).catch(() => {})
    return () => { alive = false }
    // key covers what the picture depends on
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  useEffect(() => () => { release.current?.(); release.current = null }, [])
  return got && got.id === item?.id && got.b.width ? got.b : null
}

const KEEP = 12 // a loop of at most this many frames stays in memory: it comes round too fast to decode each time

/**
 * Play the trim in a loop from `start`: onFrame(n, canvas) at the clip's own timing, from the
 * screen's refresh. The canvas is reused two frames later; when it stops only the last one keeps its picture.
 * Returns stop(): resolves to the last frame shown.
 */
export function playClip(item, start, onFrame, side = 1024) {
  const ending = new AbortController()
  let last = start
  let shown = null
  const done = (async () => {
    const reader = await readerFor(item, side)
    const { inF, outF } = rangeOf(item)
    const paint = framePainter(reader.width, reader.height)
    const kept = outF - inF < KEEP ? new Map() : null // frame -> its picture
    async function* frames(a, b) {
      if (!kept || kept.size <= outF - inF) { yield* reader.samples(a, b); return }
      for (let n = a; n <= b; n += 1) yield [n, { picture: kept.get(n), close() {} }]
    }
    const pictureOf = (n, sample) => {
      if (sample.picture) return sample.picture
      const picture = paint(sample)
      if (!kept || kept.has(n)) return picture
      const own = document.createElement('canvas')
      own.width = picture.width
      own.height = picture.height
      own.getContext('2d', { alpha: false }).drawImage(picture, 0, 0)
      kept.set(n, own)
      return own
    }
    await playFrames({
      frames, times: item.frame_times, fps: item.fps, inF, outF, loop: outF > inF,
      from: start < inF || start >= outF ? inF : start, signal: ending.signal,
      // Drawn within this refresh, not in one of the next.
      show: (n, sample) => { const picture = pictureOf(n, sample); last = n; shown = picture; flushSync(() => onFrame(n, picture)) },
    }).finally(() => { paint.release(shown); for (const c of kept?.values() || []) if (c !== shown) emptyCanvas(c) })
  })()
  return () => { ending.abort(); return done.then(() => last, () => last) }
}

const IDLE = { on: false, frame: null, bmp: null }

/** Play the trim on the stage; stopping leaves the playhead where it stopped. */
export function useClipPlay(item, head, setHead) {
  const [state, setState] = useState(IDLE)
  const stop = useRef(null)
  const id = item?.id
  useEffect(() => () => { stop.current?.(); stop.current = null; setState(IDLE) }, [id])
  /** toggle(true): stop because the playhead is being moved, so it does not go to where playing was. */
  const toggle = async (moving = false) => {
    if (!stop.current) {
      setState({ on: true, frame: head, bmp: null })
      stop.current = playClip(item, head, (n, bmp) => { if (stop.current) setState({ on: true, frame: n, bmp }) })
      return
    }
    const s = stop.current
    stop.current = null
    if (moving === true) { setState(IDLE); s(); return }
    const at = await s()
    // The picture it stopped on stays until that frame is read (not the one from before playing).
    setState((old) => ({ on: false, frame: null, bmp: old.bmp, at }))
    setHead(at, { final: true })
    const read = () => setState((old) => (old.at === at ? IDLE : old))
    frameBitmap(item, at).catch(() => {}).then(() => requestAnimationFrame(() => requestAnimationFrame(read)))
  }
  const bmp = state.on || state.at === head ? state.bmp : null
  return [{ ...state, bmp, toggle }]
}
