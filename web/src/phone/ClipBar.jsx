// A clip's timeline under the picture: drag anywhere on it to move the playhead (the picture
// follows); In / Out set the trim at the playhead; diamonds are keyframes (focal + frame size
// at that moment, eased to the next). Play runs the trim in a loop. Zoomed in (pinch, or the
// buttons) the bar shows a part of the clip and moves along with the playhead.
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { KEYFRAME_EASES } from '../crop.js'
import { deleteKeyframe, rangeOf, setKeyframeEase, upsertKeyframe, withRange } from '../engine/clip.js'
import {
  STEP, WHOLE, follow, frameAt, lengthText, maxZoom, pan, pxPerFrame, showRange, tickEvery, xOf, zoomAt,
} from '../engine/timeline.js'
import { useElementSize } from './gestures.js'
import { Btn } from './ui.jsx'

const EASE_LABEL = { linear: 'Linear', 'ease-in': 'Ease in', 'ease-out': 'Ease out', 'ease-in-out': 'Ease in-out' }
const EDGE = 32 // px: a finger held this close to an end moves the bar along

export default function ClipBar({ item, head, setHead, updateItem, playing, onPlay, onStills, onReplaceStills }) {
  const track = useRef(null)
  const [menu, setMenu] = useState(false)
  const menuRef = useRef(null)
  useEffect(() => {
    if (!menu) return undefined
    const away = (e) => { if (!menuRef.current?.contains(e.target)) setMenu(false) }
    document.addEventListener('pointerdown', away, true)
    return () => document.removeEventListener('pointerdown', away, true)
  }, [menu])
  const { n, inF, outF } = rangeOf(item)
  const kfs = item.keyframes || []
  const times = item.frame_times || []
  const onKey = kfs.find((k) => k.frame === head)
  const isEnd = head === inF || head === outF
  const inside = head >= inF && head <= outF
  const sec = (f) => (times[f] ?? f / (item.fps || 30)) - (times[0] ?? 0)

  const { w } = useElementSize(track)
  const [shown, setShown] = useState({ id: item.id, view: WHOLE })
  const view = shown.id === item.id ? shown.view : WHOLE
  const fingers = useRef(new Map()) // pointer id -> x on the bar
  const drag = useRef(null) // one finger: {x0, moved, before, work, frame}; two: {pinch}
  const edge = useRef(0)
  const live = useRef(null)
  useLayoutEffect(() => { live.current = { view, w, setHead } })
  const setView = (v) => { live.current.view = v; setShown({ id: item.id, view: v }) }
  const x = (f) => (w ? `${xOf(view, n, w, f)}px` : `${(100 * f) / Math.max(1, n - 1)}%`)
  const ppf = pxPerFrame(view, n, w || 1)
  const top = maxZoom(n, w)
  const zoomBy = (k) => setView(zoomAt(n, w, view.zoom * k, head, w / 2))
  const span = (n - 1) / view.zoom

  // The playhead moved by itself (playing, a step, In or Out): it stays on the bar.
  useEffect(() => {
    if (!w || drag.current) return
    const v = follow(live.current.view, n, w, head)
    if (v !== live.current.view) setView(v)
  }, [head, n, w]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => cancelAnimationFrame(edge.current), [])

  const barX = (e) => e.clientX - track.current.getBoundingClientRect().left
  const aim = (px) => {
    drag.current.frame = frameAt(live.current.view, n, w, px, [...kfs.map((k) => k.frame), inF, outF])
    live.current.setHead(drag.current.frame)
  }
  // Held at an end while zoomed in: the bar moves on under the finger, faster further out.
  const runEdge = (before) => {
    const d = drag.current
    if (!d?.moved || d.pinch) { edge.current = 0; return }
    const [px] = fingers.current.values()
    const deep = px < EDGE ? px - EDGE : px > w - EDGE ? px - (w - EDGE) : 0
    const v = live.current.view
    if (!deep || v.zoom === 1) { edge.current = 0; return }
    edge.current = requestAnimationFrame((now) => {
      if (before) {
        setView(pan(live.current.view, n, w, Math.max(-EDGE, Math.min(EDGE, deep)) * Math.min(50, now - before) * 0.015))
        if (drag.current && !drag.current.pinch) aim(px)
      }
      runEdge(now)
    })
  }
  const two = () => { const [a, b] = [...fingers.current.values()]; return { gap: Math.max(24, Math.abs(a - b)), mid: (a + b) / 2 } }

  const down = (e) => {
    if (fingers.current.size >= 2) return
    if (playing) onPlay(true)
    try { e.currentTarget.setPointerCapture(e.pointerId) } catch { /* already lifted */ }
    const px = barX(e)
    fingers.current.set(e.pointerId, px)
    if (fingers.current.size === 2) {
      // A pinch: the first finger did not mean to move the playhead.
      const { pinch, before, work } = drag.current
      if (!pinch) {
        setHead(before, { final: true })
        if (before < inF || before > outF) updateItem(item.id, (it) => withRange(it, { work_frame: work })) // (setHead saves it only inside the trim)
      }
      const { gap, mid } = two()
      drag.current = { pinch: { gap, zoom: view.zoom, frame: view.start + mid / ppf } }
      return
    }
    drag.current = { x0: px, moved: false, before: head, work: rangeOf(item).work }
    aim(px)
  }
  const move = (e) => {
    if (!fingers.current.has(e.pointerId)) return
    const px = barX(e)
    fingers.current.set(e.pointerId, px)
    const d = drag.current
    if (d?.pinch) {
      if (fingers.current.size < 2) return // one finger left over from a pinch
      const { gap, mid } = two()
      setView(zoomAt(n, w, (d.pinch.zoom * gap) / d.pinch.gap, d.pinch.frame, mid))
      return
    }
    if (Math.abs(px - d.x0) > 4) d.moved = true
    aim(px)
    if (!edge.current) runEdge()
  }
  const up = (e) => {
    if (!fingers.current.delete(e.pointerId) || fingers.current.size) return
    const d = drag.current
    drag.current = null
    cancelAnimationFrame(edge.current)
    edge.current = 0
    if (!d.pinch) setHead(d.frame, { final: true })
  }

  const step = (by) => {
    if (playing) onPlay(true)
    setHead(head + by, { final: true })
  }
  const showChosen = () => {
    setView(showRange(n, w, inF, outF))
    if (!inside) setHead(inF, { final: true })
  }
  const onKeyDown = (e) => {
    const by = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key]
    if (!by) return
    e.preventDefault()
    step(by)
  }

  const chosen = lengthText(times, item.fps, inF, outF)

  const cycleEase = () => {
    const next = KEYFRAME_EASES[(KEYFRAME_EASES.indexOf(onKey.ease) + 1) % KEYFRAME_EASES.length]
    updateItem(item.id, (it) => setKeyframeEase(it, head, next))
  }

  return (
    <div className="clipbar">
      <div ref={track} className="clip-track" role="slider" aria-label="Playhead: drag along the clip"
        aria-valuemin={0} aria-valuemax={n - 1} aria-valuenow={head} aria-valuetext={`Frame ${head + 1} of ${n}, ${sec(head).toFixed(2)} s`}
        title="Drag along the clip to move the playhead"
        tabIndex={0} onKeyDown={onKeyDown} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
        {w > 0 && view.zoom > 1 && <span className="clip-ticks" style={{ backgroundSize: `${tickEvery(ppf) * ppf}px 100%`, backgroundPositionX: x(0) }} />}
        <span className="clip-out" style={{ left: 0, width: w ? Math.max(0, xOf(view, n, w, inF)) : 0 }} />
        <span className="clip-out" style={{ left: w ? Math.max(0, xOf(view, n, w, outF)) : '100%', right: 0 }} />
        <span className="clip-edge in" style={{ left: x(inF) }} />
        <span className="clip-edge out" style={{ left: x(outF) }} />
        {kfs.map((k) => <span key={k.frame} className={`clip-key${k.frame === head ? ' on' : ''}`} style={{ left: x(k.frame) }} />)}
        <span className="clip-head" style={{ left: x(head) }} />
      </div>
      <div className="clip-part" aria-hidden="true">
        {view.zoom > 1 && <span style={{ left: `${(100 * Math.max(0, view.start)) / (n - 1)}%`, width: `${Math.max(1, (100 * span) / (n - 1))}%` }} />}
      </div>
      <div className="clip-controls">
        <Btn icon={playing ? 'pause' : 'play'} label={playing ? 'Pause' : 'Play the trimmed clip'} className={playing ? 'on' : ''} onClick={() => onPlay()} />
        <Btn icon="trimIn" label="Start the clip here (In)" disabled={head > outF || head === inF}
          onClick={() => updateItem(item.id, (it) => withRange(it, { in_frame: head, work_frame: head }))} />
        <Btn icon="trimOut" label="End the clip here (Out)" disabled={head < inF || head === outF}
          onClick={() => updateItem(item.id, (it) => withRange(it, { out_frame: head, work_frame: head }))} />
        {onKey && !isEnd ? (
          <Btn icon="keyframeRemove" label="Remove this keyframe"
            onClick={() => updateItem(item.id, (it) => deleteKeyframe(it, head) || {})} />
        ) : (
          <Btn icon="keyframeAdd" label="Add a keyframe here (the focal and frame size now)" disabled={!inside || !!onKey || !kfs.length}
            onClick={() => updateItem(item.id, (it) => upsertKeyframe(it, head, {}, true))} />
        )}
        {onKey && head !== outF ? (
          <button type="button" className="chip ease" onClick={cycleEase}
            title={`How the move to the next keyframe runs: ${EASE_LABEL[onKey.ease]}. Tap to change`}
            aria-label={`How the move to the next keyframe runs: ${EASE_LABEL[onKey.ease]}. Tap to change`}>
            {EASE_LABEL[onKey.ease]}
          </button>
        ) : <span className="clip-gap" />}
        <span className="clip-time" title={`Frame ${head + 1} of ${n}; the trim is ${chosen}`}>
          {sec(head).toFixed(2)} s{inside ? '' : ' · outside'}
        </span>
        {(onStills || onReplaceStills) && (
          <div className="clip-more" ref={menuRef}>
            <Btn icon="more" label="More for this clip: stills" pressed={menu} aria-expanded={menu} onClick={() => setMenu((v) => !v)} />
            {menu && (
              <div className="clip-menu" role="menu">
                <button type="button" role="menuitem" title="The whole trim becomes stills in the clip’s place; the clip leaves the set (Undo in the message)"
                  onClick={() => { setMenu(false); onReplaceStills() }}>Replace with stills</button>
                <button type="button" role="menuitem" title="Choose frames and where the stills go"
                  onClick={() => { setMenu(false); onStills(head) }}>Stills…</button>
              </div>
            )}
          </div>
        )}
      </div>
      <div className="clip-controls fine">
        <Btn icon="zoomOut" label="Zoom out on the clip (or pinch the bar)" disabled={view.zoom === 1} onClick={() => zoomBy(1 / STEP)} />
        <Btn icon="zoomIn" label="Zoom in on the clip (or pinch the bar)" disabled={view.zoom >= top} onClick={() => zoomBy(STEP)} />
        <button type="button" className="chip clip-chosen" onClick={showChosen}
          title={`Show the chosen part on the bar: ${chosen}`} aria-label={`Show the chosen part on the bar: ${chosen}`}>
          {chosen.split(' · ').map((line) => <span key={line}>{line}</span>)}
        </button>
        <Btn icon="frameBack" label="One frame back" disabled={head <= 0} onClick={() => step(-1)} />
        <Btn icon="frameForward" label="One frame forward" disabled={head >= n - 1} onClick={() => step(1)} />
      </div>
    </div>
  )
}
