// Stills from a clip (phone): a full-screen sheet with sections (From / To frames, every N
// frames or N stills, where they go), Keep the clip, a preview line and Make stills.
// The rules are engine/stills.js, the same as the desktop's.
import { useMemo, useState } from 'react'
import {
  EVERY_CHIPS, PLACE_LABEL, STILL_PLACES, saveLastChoice, stillsPreview, wholeTrim,
} from '../engine/stills.js'
import { rangeOf } from '../engine/clip.js'
import { Btn, Sheet } from './ui.jsx'

const num = (v) => (v === '' ? '' : Math.max(0, Math.trunc(Number(v) || 0)))

function Section({ sec, n, head, max, canRemove, onChange, onRemove }) {
  const count = sec.count != null
  const set = (patch) => onChange({ ...sec, ...patch })
  return (
    <section className="stills-sec" aria-label={`Section ${n}`}>
      <h3>
        Section {n}
        {canRemove && <Btn icon="close" label={`Remove section ${n}`} onClick={onRemove} />}
      </h3>
      <div className="stills-line">
        <label>From
          <input type="number" inputMode="numeric" min={0} max={max} value={sec.from} onChange={(e) => set({ from: num(e.target.value) })} />
        </label>
        <button type="button" className="secondary" onClick={() => set({ from: head })}
          title={`From here: frame ${head}, the clip bar’s playhead`} aria-label={`From here: frame ${head}`}>From here</button>
      </div>
      <div className="stills-line">
        <label>To
          <input type="number" inputMode="numeric" min={0} max={max} value={sec.to} onChange={(e) => set({ to: num(e.target.value) })} />
        </label>
        <button type="button" className="secondary" onClick={() => set({ to: head })}
          title={`To here: frame ${head}, the clip bar’s playhead`} aria-label={`To here: frame ${head}`}>To here</button>
      </div>
      <div className="chips" role="radiogroup" aria-label={`Every how many frames, section ${n}`}>
        {EVERY_CHIPS.map((c) => (
          <button key={c} type="button" role="radio" aria-checked={!count && sec.every === c}
            className={`chip${!count && sec.every === c ? ' on' : ''}`} title={`Every ${c} frames`} aria-label={`Every ${c} frames`}
            onClick={() => set({ every: c, count: undefined })}>{c}</button>
        ))}
      </div>
      <div className="stills-line">
        <label>Every … frames
          <input type="number" inputMode="numeric" min={1} placeholder="any" value={count ? '' : sec.every}
            onChange={(e) => set({ every: num(e.target.value) || '', count: undefined })} />
        </label>
        <label>or … stills
          <input type="number" inputMode="numeric" min={1} placeholder="N" value={count ? sec.count : ''}
            onChange={(e) => set({ count: num(e.target.value) || '', every: undefined })} />
        </label>
      </div>
      <div className="stills-line">
        <label className="grow">Where they go
          <select value={sec.place} onChange={(e) => set({ place: e.target.value })}>
            {STILL_PLACES.map((p) => <option key={p} value={p}>{PLACE_LABEL[p]}</option>)}
          </select>
        </label>
        {sec.place === 'position' && (
          <label>Position
            <input type="number" inputMode="numeric" min={1} value={sec.position ?? 1} onChange={(e) => set({ position: num(e.target.value) || 1 })} />
          </label>
        )}
      </div>
    </section>
  )
}

export default function StillsSheet({ clip, order, head, onMake, onClose }) {
  const [sections, setSections] = useState(() => [wholeTrim(clip, 'after')])
  const [keep, setKeep] = useState(true)
  const [timing, setTiming] = useState(false)
  const max = rangeOf(clip).n - 1
  const clean = (s) => ({ ...s, from: s.from === '' ? 0 : s.from, to: s.to === '' ? max : s.to,
    ...(s.count != null ? { count: s.count || 1 } : { every: s.every || 12 }) })
  const preview = useMemo(
    () => stillsPreview(clip, order, clip.id, sections.map(clean), keep),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [clip, order, sections, keep],
  )
  const make = () => {
    const secs = sections.map(clean)
    saveLastChoice(secs[0])
    onMake(secs, keep, timing)
  }
  return (
    <Sheet title="Stills from this clip" onClose={onClose} full>
      {sections.map((sec, i) => (
        <Section key={i} sec={sec} n={i + 1} head={head} max={max} canRemove={sections.length > 1}
          onChange={(next) => setSections((all) => all.map((s, j) => (j === i ? next : s)))}
          onRemove={() => setSections((all) => all.filter((_, j) => j !== i))} />
      ))}
      <button type="button" className="secondary wide" onClick={() => setSections((all) => [...all, wholeTrim(clip, 'after')])}>
        + Section
      </button>
      <label className="stills-keep">
        Keep the clip
        <input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)}
          aria-label="Keep the clip (off: it leaves the set; Undo in the message brings it back)" />
      </label>
      <label className="stills-keep">
        Keep the clip’s timing
        <input type="checkbox" checked={timing} onChange={(e) => setTiming(e.target.checked)}
          aria-label="Keep the clip’s timing: each still lasts as long as the gap to the next in the clip (off: the player’s pace decides)" />
      </label>
      <p className={`stills-preview${preview.error ? ' error' : ''}`} role="status">{preview.text}</p>
      <button type="button" className="primary wide" disabled={!!preview.error} onClick={make}>Make stills</button>
      <p className="hint">Each still keeps the clip’s focal point, frame size, flips and tags at its frame. They play at the player’s pace (6f, 12f, ½ s…) unless you keep the clip’s timing. Sent to the Mac, Montage plays them as one thread.</p>
    </Sheet>
  )
}
