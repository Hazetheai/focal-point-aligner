// Clip state shared by Focal and Preview: the playhead (which can sit outside the trim while
// you look for a new In / Out), the frame it shows, and playback of the trim.
import { useEffect, useRef, useState } from 'react'
import { isVideo, rangeOf, withRange } from '../engine/clip.js'
import { frameBitmap, holdBitmap, readerFor, refreshClipThumb, workBitmap } from './store.js'

/** [head, setHead(n, {final})]: inside the trim the head is saved as the work frame. */
export function useClipHead(item, updateItem) {
  const video = isVideo(item)
  const saved = video ? rangeOf(item).work : 0
  const [head, setHeadState] = useState({ id: item?.id, n: saved })
  const thumbTimer = useRef(null)
  const latest = useRef(item)
  useEffect(() => { latest.current = item })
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
      // The thumbnail shows the playhead frame (as on the desktop): re-make it once settled.
      thumbTimer.current = setTimeout(() => { if (latest.current) refreshClipThumb(latest.current) }, 400)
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
    const p = video ? frameBitmap(item, n) : workBitmap(item.id)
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

/**
 * Play the trim in a loop from `start`: onFrame(n, bitmap) at the clip's own timing.
 * Returns stop(): resolves to the last frame shown.
 */
export function playClip(item, start, onFrame, side = 1024) {
  let stopped = false
  let last = start
  const done = (async () => {
    const reader = await readerFor(item, side)
    const times = item.frame_times
    let from = start
    while (!stopped) {
      const { inF, outF } = rangeOf(item)
      if (from < inF || from >= outF) from = inF
      const t0 = performance.now() - times[from] * 1000
      for await (const [n, canvas] of reader.frames(from, outF)) {
        if (stopped) break
        const bmp = await createImageBitmap(canvas)
        const due = t0 + times[n] * 1000
        const wait = due - performance.now()
        if (wait > 1) await new Promise((r) => setTimeout(r, wait))
        if (stopped) { bmp.close(); break }
        last = n
        onFrame(n, bmp)
      }
      from = inF
      if (rangeOf(item).outF === rangeOf(item).inF) break
    }
    return last
  })()
  return () => { stopped = true; return done.catch(() => last) }
}

/** Play the trim on the stage; stopping leaves the playhead where it stopped. */
export function useClipPlay(item, head, setHead) {
  const [state, setState] = useState({ on: false, frame: null, bmp: null })
  const stop = useRef(null)
  const id = item?.id
  useEffect(() => () => { stop.current?.(); stop.current = null; setState({ on: false, frame: null, bmp: null }) }, [id])
  const toggle = async () => {
    if (stop.current) {
      const s = stop.current
      stop.current = null
      const last = await s()
      setState({ on: false, frame: null, bmp: null })
      setHead(last, { final: true })
      return
    }
    setState({ on: true, frame: head, bmp: null })
    stop.current = playClip(item, head, (n, bmp) => {
      setState((old) => {
        if (old.bmp && old.bmp !== bmp) old.bmp.close?.()
        return { on: true, frame: n, bmp }
      })
    })
  }
  return [{ ...state, toggle }]
}
