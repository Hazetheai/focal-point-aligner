// Play the sequence full screen: aligned pictures in order at a chosen pace (the desktop
// player's paces); a photo with its own length (hold_frames) keeps it, a clip plays its trim.
// Tap pauses / plays; closing goes to the picture shown.
import { useEffect, useRef, useState } from 'react'
import { isVideo, itemAt, rangeOf } from '../engine/clip.js'
import { framePainter } from '../engine/framePainter.js'
import { playFrames } from '../engine/playback.js'
import { canvasBlob, drawFramed } from '../engine/render.js'
import { lookKey, mediaBitmap, readerFor, shownItem } from './store.js'
import { Btn } from './ui.jsx'
import { PACES, holdMs, readPace, writePace } from '../hold.js'

// A clip plays its trim; a weave's still not made yet is a one-frame clip that holds like a picture.
const playsClip = (item) => isVideo(item) && !item.still

/** The window's size, kept current when the phone turns. */
function useViewport() {
  const [vp, setVp] = useState(() => ({ w: window.innerWidth, h: window.innerHeight }))
  useEffect(() => {
    const fn = () => setVp({ w: window.innerWidth, h: window.innerHeight })
    window.addEventListener('resize', fn)
    window.addEventListener('orientationchange', fn)
    return () => { window.removeEventListener('resize', fn); window.removeEventListener('orientationchange', fn) }
  }, [])
  return vp
}

export default function Player({ set, items, start, onClose, title = 'Play the sequence' }) {
  const order = set.order
  const [pos, setPos] = useState(start)
  const [playing, setPlaying] = useState(true)
  const [pace, setPace] = useState(readPace)
  const [urls, setUrls] = useState({})
  const made = useRef(new Map())
  const vp = useViewport()
  const bar = useRef(null)
  const [barH, setBarH] = useState(0)
  useEffect(() => { if (bar.current) setBarH(bar.current.offsetHeight) }, [vp])

  const aspect = set.target_width / set.target_height
  // Shown as large as fits above the bar, upright or sideways: a portrait set fills an upright phone.
  const w = Math.min(vp.w, Math.max(1, vp.h - barH) * aspect)
  const h = w / aspect
  const dpr = Math.min(2, window.devicePixelRatio || 1)
  // Pictures are made once, big enough for either way the phone is held.
  const long = Math.max(window.screen?.width || vp.w, window.screen?.height || vp.h, vp.w, vp.h)
  const rw = aspect >= 1 ? long : long * aspect
  const rh = rw / aspect

  // Render nearest first, two at a time.
  useEffect(() => {
    let alive = true
    const list = order.map((id, i) => [Math.min(Math.abs(i - start), order.length - Math.abs(i - start)), id])
      .sort((a, b) => a[0] - b[0]).map(([, id]) => id)
    const next = async () => {
      while (alive && list.length) {
        const id = list.shift()
        const item = items.get(id)
        const key = lookKey(item, set)
        if (made.current.has(key)) continue
        const bmp = await mediaBitmap(item).catch(() => null)
        if (!alive || !bmp) continue
        const c = document.createElement('canvas')
        c.width = Math.round(rw * dpr)
        c.height = Math.round(rh * dpr)
        drawFramed(c.getContext('2d'), bmp, shownItem(item), set, set.target_width, set.target_height, c.width, c.height)
        const url = URL.createObjectURL(await canvasBlob(c, 'image/jpeg', 0.88))
        made.current.set(key, url)
        if (alive) setUrls((u) => ({ ...u, [id]: url }))
      }
    }
    next()
    next()
    const all = made.current
    return () => {
      alive = false
      for (const u of all.values()) URL.revokeObjectURL(u)
      all.clear()
    }
    // the sequence is fixed while the player is open
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const ready = !!urls[order[pos]]
  const clip = useRef(null)
  const posItem = items.get(order[pos])
  const clipOn = playing && playsClip(posItem)
  // A clip plays its trim on a canvas over the still, then the sequence goes on.
  useEffect(() => {
    if (!clipOn) return undefined
    let alive = true
    const ending = new AbortController()
    const item = posItem
    ;(async () => {
      const reader = await readerFor(item, 1024)
      const { inF, outF } = rangeOf(item)
      const c = clip.current
      if (!c) return
      c.width = Math.round(rw * dpr)
      c.height = Math.round(rh * dpr)
      const ctx = c.getContext('2d')
      const paint = framePainter(reader.width, reader.height)
      await playFrames({
        frames: reader.samples, times: item.frame_times, fps: item.fps, from: inF, inF, outF, signal: ending.signal,
        show: (n, sample) => drawFramed(ctx, paint(sample), itemAt(item, n), set, set.target_width, set.target_height, c.width, c.height),
      }).finally(() => paint.release())
      if (!alive) return
      await new Promise((r) => setTimeout(r, 1000 / (item.fps || 30)))
      if (alive && order.length > 1) setPos((p) => (p + 1) % order.length)
    })().catch(() => { if (alive) setPos((p) => (p + 1) % order.length) })
    return () => { alive = false; ending.abort() }
    // the clip at this position, while playing
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clipOn, pos])
  useEffect(() => {
    if (!playing || !ready || order.length < 2 || playsClip(posItem)) return undefined
    // A photo's own length, else the pace.
    const t = setTimeout(() => setPos((p) => (p + 1) % order.length), holdMs(items.get(order[pos]), pace))
    return () => clearTimeout(t)
  }, [playing, ready, pos, pace, order, items, posItem])

  const step = (d) => { setPlaying(false); setPos((p) => (p + d + order.length) % order.length) }

  return (
    <div className="player" role="dialog" aria-label={title}>
      <div className="player-stage" onClick={() => setPlaying((p) => !p)}
        aria-label={playing ? 'Pause' : 'Play'} title={playing ? 'Tap to pause' : 'Tap to play'}>
        <div className="player-frame checker" style={{ width: w, height: h }}>
          {urls[order[pos]] && <img src={urls[order[pos]]} alt="" />}
          {clipOn && <canvas ref={clip} className="player-clip" style={{ width: w, height: h }} />}
        </div>
      </div>
      <div className="player-bar" ref={bar}>
        <Btn icon="close" label="Close the player" onClick={() => onClose(pos)} />
        <Btn icon="left" label="Previous picture" onClick={() => step(-1)} />
        <Btn icon={playing ? 'pause' : 'play'} label={playing ? 'Pause' : 'Play'} className="accent" onClick={() => setPlaying((p) => !p)} />
        <Btn icon="right" label="Next picture" onClick={() => step(1)} />
        <span className="player-pos">{pos + 1}/{order.length}</span>
        <div className="paces" role="radiogroup" aria-label="Time per picture">
          {PACES.map((p) => (
            <button key={p.id} type="button" role="radio" aria-checked={pace.id === p.id} className={`chip${pace.id === p.id ? ' on' : ''}`}
              title={`${p.label} per picture (photos with their own length keep it)`} aria-label={`${p.label} per picture (photos with their own length keep it)`}
              onClick={() => { setPace(p); writePace(p) }}>
              {p.label}
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}
