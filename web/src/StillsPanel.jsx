// Stills from a clip (desktop, Original action bar): a popover with sections (From / To
// frames, every N frames or N stills, where they go), Keep the clip, a preview line and
// Make stills. The rules live in engine/stills.js (ported from aligner_core).
import { keepInView } from './keepInView.js'
import { useEffect, useMemo, useRef, useState } from 'react'
import { IconBtn } from './IconBtn.jsx'
import { IconAdd, IconClose, IconStills } from './icons.jsx'
import {
  EVERY_CHIPS, PLACE_LABEL, STILL_PLACES, saveLastChoice, stillsPreview, wholeTrim,
} from './engine/stills.js'

const blank = (img) => wholeTrim({ ...img, media_kind: 'video' }, 'after')

function Section({ sec, n, maxFrame, playhead, canRemove, onChange, onRemove }) {
  const count = sec.count != null
  const set = (patch) => onChange({ ...sec, ...patch })
  const num = (v) => (v === '' ? '' : Math.max(0, Math.trunc(Number(v) || 0)))
  return (
    <fieldset className="stills-section">
      <legend>Section {n}</legend>
      <div className="stills-row">
        <label>From <input type="number" min={0} max={maxFrame} value={sec.from} onChange={(e) => set({ from: num(e.target.value) })} /></label>
        <button type="button" className="secondary" title={`From here: frame ${playhead} (the playhead)`} onClick={() => set({ from: playhead })}>From here</button>
        <label>To <input type="number" min={0} max={maxFrame} value={sec.to} onChange={(e) => set({ to: num(e.target.value) })} /></label>
        <button type="button" className="secondary" title={`To here: frame ${playhead} (the playhead)`} onClick={() => set({ to: playhead })}>To here</button>
        {canRemove && (
          <IconBtn icon={<IconClose />} title={`Remove section ${n}`} label={`Remove section ${n}`} onClick={onRemove} />
        )}
      </div>
      <div className="stills-row" role="radiogroup" aria-label={`Which stills, section ${n}`}>
        <label className="stills-choice">
          <input type="radio" checked={!count} onChange={() => set({ count: undefined, every: sec.every || 12 })} />
          Every
        </label>
        {EVERY_CHIPS.map((c) => (
          <button key={c} type="button" className={!count && sec.every === c ? '' : 'secondary'} aria-pressed={!count && sec.every === c}
            title={`Every ${c} frames`} onClick={() => set({ count: undefined, every: c })}>{c}</button>
        ))}
        <input type="number" min={1} aria-label={`Every how many frames, section ${n}`} title="Any step, in frames"
          value={count ? '' : sec.every} placeholder="any" onChange={(e) => set({ count: undefined, every: num(e.target.value) || '' })} />
        <span className="muted">frames</span>
        <label className="stills-choice">
          <input type="radio" checked={count} onChange={() => set({ count: sec.count || 10, every: undefined })} />
          <input type="number" min={1} aria-label={`How many stills, section ${n}`} title="Stills spread evenly from From to To"
            value={count ? sec.count : ''} placeholder="N" onChange={(e) => set({ count: num(e.target.value) || '', every: undefined })} />
          stills
        </label>
      </div>
      <div className="stills-row">
        <label>Where
          <select value={sec.place} onChange={(e) => set({ place: e.target.value })} aria-label={`Where the stills of section ${n} go`}>
            {STILL_PLACES.map((p) => <option key={p} value={p}>{PLACE_LABEL[p]}</option>)}
          </select>
        </label>
        {sec.place === 'position' && (
          <label>at <input type="number" min={1} value={sec.position ?? 1} aria-label={`Position in the set, section ${n}`}
            onChange={(e) => set({ position: num(e.target.value) || 1 })} /></label>
        )}
      </div>
    </fieldset>
  )
}

/** Stills… button and popover. `onMake(sections, keepClip, clipTiming)` runs it (progress is shown by the caller). */
export default function StillsPanel({ img, order, busy, useDismissableOpen, onMake }) {
  const [open, setOpen, rootRef] = useDismissableOpen(false)
  const [sections, setSections] = useState(() => [blank(img)])
  const [keep, setKeep] = useState(true)
  const [timing, setTiming] = useState(false)
  // Another clip (it may take this one's place in the order): start again from its trim. A new trim:
  // the ends that were at the old one move with it, and frames typed by hand stay.
  const last = useRef({ name: img?.filename, trim: blank(img) })
  useEffect(() => {
    const { name, trim } = last.current
    const now = blank(img)
    last.current = { name: img?.filename, trim: now }
    if (name !== img?.filename) setSections([now])
    else if (trim.from !== now.from || trim.to !== now.to) {
      setSections((all) => all.map((s) => ({ ...s, from: s.from === trim.from ? now.from : s.from, to: s.to === trim.to ? now.to : s.to })))
    }
  }, [img])
  const maxFrame = Math.max(0, (img?.frame_count || 1) - 1)
  const playhead = img?.work_frame ?? 0
  const clean = (s) => ({ ...s, from: s.from === '' ? 0 : s.from, to: s.to === '' ? maxFrame : s.to,
    ...(s.count != null ? { count: s.count || 1 } : { every: s.every || 12 }) })
  const preview = useMemo(
    () => stillsPreview({ ...img, media_kind: 'video' }, order, img?.filename, sections.map(clean), keep),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [img, order, sections, keep],
  )
  const make = () => {
    const secs = sections.map(clean)
    saveLastChoice(secs[0])
    setOpen(false)
    onMake(secs, keep, timing)
  }
  return (
    <div className="image-facts stills-panel" ref={rootRef}>
      <IconBtn
        icon={<IconStills />}
        className={open ? '' : 'secondary'}
        title="Stills from this clip: choose frames and where they go"
        label="Stills from this clip"
        aria-expanded={open}
        disabled={busy}
        onClick={() => setOpen((v) => !v)}
      />
      {open && (
        <div ref={keepInView} className="facts-panel stills-facts-panel">
          <div className="panel-section-label">Stills from {img.filename}</div>
          <div className="stills-sections">
            {sections.map((sec, i) => (
              <Section key={i} sec={sec} n={i + 1} maxFrame={maxFrame} playhead={playhead} canRemove={sections.length > 1}
                onChange={(next) => setSections((all) => all.map((s, j) => (j === i ? next : s)))}
                onRemove={() => setSections((all) => all.filter((_, j) => j !== i))} />
            ))}
          </div>
          <div className="stills-row">
            <button type="button" className="secondary" title="Add a section of frames" onClick={() => setSections((all) => [...all, blank(img)])}>
              <IconAdd /> Section
            </button>
            <label className="stills-choice" title="Off: the clip is set aside (Discarded, where it can be brought back)">
              <input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} /> Keep the clip
            </label>
            <label className="stills-choice" title="On: each still lasts as long as the gap to the next in the clip, so they play at the clip’s own speed. Off: the player’s pace decides (6f, 12f, ½ s…)">
              <input type="checkbox" checked={timing} onChange={(e) => setTiming(e.target.checked)} /> Keep the clip’s timing
            </label>
          </div>
          <p className={`stills-preview mono${preview.error ? ' error' : ''}`} role="status">{preview.text}</p>
          <div className="stills-row end">
            <button type="button" disabled={busy || !!preview.error} onClick={make}
              title="Make the stills; they are added to the set and selected">Make stills</button>
          </div>
        </div>
      )}
    </div>
  )
}
