// Picture size of the set: ratio, a typical size, portrait or landscape, or typed in.
import { useState } from 'react'
import { SIZE_RATIOS, matchRatio, sizeLabel } from '../presets.js'
import { Btn, Sheet } from './ui.jsx'

export default function SizeSheet({ set, updateSet, onClose }) {
  const w = set.target_width
  const h = set.target_height
  const portrait = h > w
  const [ratio, setRatio] = useState(() => matchRatio(Math.max(w, h), Math.min(w, h)) || SIZE_RATIOS[0].id)
  const apply = (a, b) => updateSet((st) => ({ ...st, target_width: Math.max(16, Math.round(a)), target_height: Math.max(16, Math.round(b)) }))
  const pickSize = ([a, b]) => (portrait ? apply(Math.min(a, b), Math.max(a, b)) : apply(Math.max(a, b), Math.min(a, b)))
  const sizes = SIZE_RATIOS.find((r) => r.id === ratio)?.sizes || []

  return (
    <Sheet title="Picture size" onClose={onClose}>
      <div className="size-now">
        <strong>{w}×{h}</strong>
        <Btn icon="refresh" label={portrait ? 'Make it landscape' : 'Make it portrait'} onClick={() => apply(h, w)}>
          <span>{portrait ? 'Portrait' : 'Landscape'}</span>
        </Btn>
      </div>
      <div className="chips" role="radiogroup" aria-label="Ratio">
        {SIZE_RATIOS.map((r) => (
          <button key={r.id} type="button" role="radio" aria-checked={ratio === r.id} className={`chip${ratio === r.id ? ' on' : ''}`}
            onClick={() => setRatio(r.id)}>{r.label}</button>
        ))}
      </div>
      <div className="chips" aria-label="Sizes">
        {sizes.map((sz) => {
          const on = Math.max(w, h) === Math.max(...sz) && Math.min(w, h) === Math.min(...sz)
          return (
            <button key={sizeLabel(sz)} type="button" className={`chip${on ? ' on' : ''}`} onClick={() => pickSize(sz)}>
              {sizeLabel(portrait ? [sz[1], sz[0]] : sz)}
            </button>
          )
        })}
      </div>
      <form className="size-custom" onSubmit={(e) => {
        e.preventDefault()
        const f = new FormData(e.currentTarget)
        const a = Number(f.get('w'))
        const b = Number(f.get('h'))
        if (a > 0 && b > 0) apply(a, b)
      }}>
        <label>Width <input name="w" type="number" inputMode="numeric" defaultValue={w} key={`w${w}`} min="16" max="8192" /></label>
        <label>Height <input name="h" type="number" inputMode="numeric" defaultValue={h} key={`h${h}`} min="16" max="8192" /></label>
        <button type="submit" className="secondary">Set</button>
      </form>
      <p className="hint">Every photo in the set is framed for this size; focal points stay where they are.</p>
    </Sheet>
  )
}
