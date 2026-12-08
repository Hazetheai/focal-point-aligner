import { useEffect, useRef, useState } from 'react'
import { IconBtn } from './IconBtn.jsx'
import {
  IconChevronLeft,
  IconChevronRight,
  IconClose,
  IconOpenMontage,
  IconPause,
  IconPlay,
} from './icons.jsx'

/** How long each picture holds (Montage plays at 60 fps: 6 frames = 0.1 s). */
const PACES = [
  { id: '6f', label: '6f', ms: 100, title: '6 frames each (0.1 s at 60 fps): a fast cut' },
  { id: '12f', label: '12f', ms: 200, title: '12 frames each (0.2 s at 60 fps)' },
  { id: '0.5s', label: '½ s', ms: 500, title: 'Half a second each' },
  { id: '1s', label: '1 s', ms: 1000, title: 'One second each' },
  { id: '2s', label: '2 s', ms: 2000, title: 'Two seconds each (Montage’s first draft for cutting by hand)' },
]
const PACE_KEY = 'fpa-play-pace'
const AHEAD = 4 // pictures loaded at the same time

function readPace() {
  try {
    const id = localStorage.getItem(PACE_KEY)
    return PACES.find((p) => p.id === id) || PACES[2]
  } catch {
    return PACES[2]
  }
}

/**
 * Flip through the aligned pictures in the current order, the way a montage would show them.
 * Pictures are fetched once into memory, so playback never waits on the server mid-run.
 * Keys: Space play / pause, ← → step, Esc close (none reach the Aligner behind it).
 */
export default function SequencePlayer({ images, start = 0, urlFor, onClose, onOpenMontage, target }) {
  const [pos, setPos] = useState(Math.min(Math.max(0, start), Math.max(0, images.length - 1)))
  const [playing, setPlaying] = useState(true)
  const [pace, setPace] = useState(readPace)
  const [urls, setUrls] = useState({}) // filename -> object URL
  const urlsRef = useRef({})
  const posRef = useRef(pos)
  posRef.current = pos

  // Load every picture once (a few at a time), nearest to the playhead first.
  useEffect(() => {
    let cancelled = false
    const order = images.map((im, i) => ({ im, d: (i - start + images.length) % images.length }))
      .sort((a, b) => a.d - b.d).map((x) => x.im)
    let next = 0
    async function worker() {
      while (!cancelled && next < order.length) {
        const im = order[next++]
        try {
          const res = await fetch(urlFor(im))
          if (!res.ok) continue
          const url = URL.createObjectURL(await res.blob())
          if (cancelled) { URL.revokeObjectURL(url); return }
          urlsRef.current[im.filename] = url
          setUrls((u) => ({ ...u, [im.filename]: url }))
        } catch { /* a picture that does not load is skipped over */ }
      }
    }
    for (let i = 0; i < AHEAD; i++) worker()
    return () => {
      cancelled = true
      Object.values(urlsRef.current).forEach((u) => URL.revokeObjectURL(u))
      urlsRef.current = {}
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [images])

  // Advance on the pace; wait on a picture that has not arrived yet.
  useEffect(() => {
    if (!playing || images.length < 2) return undefined
    const t = setTimeout(() => {
      const n = (posRef.current + 1) % images.length
      if (urlsRef.current[images[n].filename]) setPos(n) // else wait: `urls` changes when it arrives
    }, pace.ms)
    return () => clearTimeout(t)
  }, [playing, pace, pos, urls, images])

  useEffect(() => {
    function onKey(e) {
      e.stopPropagation()
      if (e.target?.tagName === 'SELECT') return
      if (e.key === 'Escape') { e.preventDefault(); onClose?.(posRef.current) }
      else if (e.key === ' ') { e.preventDefault(); setPlaying((v) => !v) }
      else if (e.key === 'ArrowRight') { e.preventDefault(); setPlaying(false); setPos((p) => Math.min(images.length - 1, p + 1)) }
      else if (e.key === 'ArrowLeft') { e.preventDefault(); setPlaying(false); setPos((p) => Math.max(0, p - 1)) }
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [images.length, onClose])

  function choosePace(p) {
    setPace(p)
    try { localStorage.setItem(PACE_KEY, p.id) } catch { /* private mode */ }
  }

  const im = images[pos]
  const loaded = Object.keys(urls).length
  const src = im && urls[im.filename]
  return (
    <div className="sequence-player" role="dialog" aria-label="Play the sequence">
      <div className="sequence-stage" style={{ '--seq-ratio': target.w / target.h }}>
        {src ? <img src={src} alt={im.filename} /> : <span className="muted">Loading…</span>}
      </div>
      <div className="sequence-bar">
        <IconBtn
          icon={playing ? <IconPause /> : <IconPlay />}
          title={playing ? 'Pause (Space)' : 'Play (Space)'}
          label={playing ? 'Pause' : 'Play'}
          onClick={() => setPlaying((v) => !v)}
        />
        <IconBtn icon={<IconChevronLeft />} title="Previous picture (←)" label="Previous picture"
          disabled={pos === 0} onClick={() => { setPlaying(false); setPos((p) => Math.max(0, p - 1)) }} />
        <IconBtn icon={<IconChevronRight />} title="Next picture (→)" label="Next picture"
          disabled={pos >= images.length - 1} onClick={() => { setPlaying(false); setPos((p) => Math.min(images.length - 1, p + 1)) }} />
        <div className="sequence-pace" role="radiogroup" aria-label="How long each picture shows">
          {PACES.map((p) => (
            <button
              key={p.id}
              type="button"
              role="radio"
              aria-checked={pace.id === p.id}
              className={pace.id === p.id ? '' : 'secondary'}
              title={p.title}
              aria-label={p.title}
              onClick={() => choosePace(p)}
            >
              {p.label}
            </button>
          ))}
        </div>
        <span className="sequence-pos mono" title={im?.filename}>
          {pos + 1}/{images.length}
          {im && !im.focal ? ' · no focal point' : ''}
          {loaded < images.length ? ` · loading ${loaded}/${images.length}` : ''}
        </span>
        <span className="grow" />
        {onOpenMontage && (
          <IconBtn icon={<IconOpenMontage />} title="Open this set in Montage (cut it to music there)"
            label="Open in Montage" onClick={onOpenMontage} />
        )}
        <IconBtn icon={<IconClose />} title="Close (Esc): stay on the picture shown" label="Close player"
          onClick={() => onClose?.(pos)} />
      </div>
    </div>
  )
}
