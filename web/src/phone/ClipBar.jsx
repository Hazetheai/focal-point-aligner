// A clip's timeline under the picture: drag anywhere on it to move the playhead (the picture
// follows); In / Out set the trim at the playhead; diamonds are keyframes (focal + frame size
// at that moment, eased to the next). Play runs the trim in a loop.
import { useEffect, useRef, useState } from 'react'
import { KEYFRAME_EASES } from '../crop.js'
import { deleteKeyframe, rangeOf, setKeyframeEase, upsertKeyframe, withRange } from '../engine/clip.js'
import { Btn } from './ui.jsx'

const EASE_LABEL = { linear: 'Linear', 'ease-in': 'Ease in', 'ease-out': 'Ease out', 'ease-in-out': 'Ease in-out' }
const SNAP_PX = 10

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
  const x = (f) => `${(100 * f) / Math.max(1, n - 1)}%`
  const onKey = kfs.find((k) => k.frame === head)
  const isEnd = head === inF || head === outF
  const inside = head >= inF && head <= outF
  const sec = (f) => (times[f] ?? f / (item.fps || 30)) - (times[0] ?? 0)

  const frameAtX = (clientX) => {
    const r = track.current.getBoundingClientRect()
    let f = Math.round(((clientX - r.left) / r.width) * (n - 1))
    // Land on a keyframe, In or Out when close.
    for (const k of [...kfs.map((kf) => kf.frame), inF, outF]) {
      if (Math.abs(((k - f) / Math.max(1, n - 1)) * r.width) < SNAP_PX) { f = k; break }
    }
    return f
  }
  const down = (e) => {
    if (playing) onPlay()
    e.currentTarget.setPointerCapture?.(e.pointerId)
    setHead(frameAtX(e.clientX))
  }
  const move = (e) => { if (e.buttons || e.pointerType === 'touch') setHead(frameAtX(e.clientX)) }
  const up = (e) => setHead(frameAtX(e.clientX), { final: true })

  const cycleEase = () => {
    const next = KEYFRAME_EASES[(KEYFRAME_EASES.indexOf(onKey.ease) + 1) % KEYFRAME_EASES.length]
    updateItem(item.id, (it) => setKeyframeEase(it, head, next))
  }

  return (
    <div className="clipbar">
      <div ref={track} className="clip-track" role="slider" aria-label="Playhead: drag along the clip"
        aria-valuemin={0} aria-valuemax={n - 1} aria-valuenow={head} aria-valuetext={`Frame ${head + 1} of ${n}, ${sec(head).toFixed(2)} s`}
        title="Drag along the clip to move the playhead"
        onPointerDown={down} onPointerMove={move} onPointerUp={up}>
        <span className="clip-out" style={{ left: 0, width: x(inF) }} />
        <span className="clip-out" style={{ left: x(outF), right: 0 }} />
        <span className="clip-edge in" style={{ left: x(inF) }} />
        <span className="clip-edge out" style={{ left: x(outF) }} />
        {kfs.map((k) => <span key={k.frame} className={`clip-key${k.frame === head ? ' on' : ''}`} style={{ left: x(k.frame) }} />)}
        <span className="clip-head" style={{ left: x(head) }} />
      </div>
      <div className="clip-controls">
        <Btn icon={playing ? 'pause' : 'play'} label={playing ? 'Pause' : 'Play the trimmed clip'} className={playing ? 'on' : ''} onClick={onPlay} />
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
        <span className="clip-time" title={`Frame ${head + 1} of ${n}; the trim is ${(sec(outF) - sec(inF)).toFixed(1)} s`}>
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
    </div>
  )
}
