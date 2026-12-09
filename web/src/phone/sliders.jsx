// Preview's two sliders: the neighbour overlay and this photo's length in the sequence.
import { useEffect, useState } from 'react'
import { Icon } from '../icons.jsx'
import { HOLD_STEPS, PACE_EVENT, holdLabel, msToFrames, normalizeHold, readPace, stepIndex } from '../hold.js'

const SNAP_OFF = 0.08 // the overlay snaps to off near the middle

/** −1…1: previous photo on the left half, next on the right, off in the middle. */
export function OverlaySlider({ value, onChange, hasPrev, hasNext }) {
  const pct = Math.round(Math.abs(value) * 100)
  const side = value < 0 ? 'previous' : value > 0 ? 'next' : null
  const text = side ? `${side === 'previous' ? 'Prev' : 'Next'} ${pct}%` : 'Off'
  const jump = (v) => onChange(Math.sign(value) === Math.sign(v) ? 0 : v)
  return (
    <div className="slider-row" role="group" aria-label="Lay the previous or next photo over this one">
      <button type="button" className={`btn${value < 0 ? ' on' : ''}`} disabled={!hasPrev}
        title="Previous photo over this one (tap again: off)" aria-label="Previous photo over this one (tap again: off)"
        onClick={() => jump(-0.5)}>
        <Icon name="overlayPrev" size={20} />
      </button>
      <input type="range" min={-100} max={100} step={1} value={Math.round(value * 100)}
        aria-label="Overlay: left shows the previous photo, right the next, the further out the stronger"
        title="Overlay: left shows the previous photo, right the next, the further out the stronger"
        aria-valuetext={side ? `${side} photo at ${pct}%` : 'off'}
        onChange={(e) => {
          const v = Number(e.target.value) / 100
          onChange(Math.abs(v) < SNAP_OFF ? 0 : v)
        }} />
      <button type="button" className={`btn${value > 0 ? ' on' : ''}`} disabled={!hasNext}
        title="Next photo over this one (tap again: off)" aria-label="Next photo over this one (tap again: off)"
        onClick={() => jump(0.5)}>
        <Icon name="overlayNext" size={20} />
      </button>
      <span className="slider-value">{text}</span>
    </div>
  )
}

/** How long this photo stays on screen when the set plays; unset follows the player's pace. */
export function HoldSlider({ frames, onChange }) {
  const own = normalizeHold(frames)
  const [pace, setPace] = useState(readPace)
  useEffect(() => {
    const on = () => setPace(readPace())
    window.addEventListener(PACE_EVENT, on)
    return () => window.removeEventListener(PACE_EVENT, on)
  }, [])
  const shown = own ?? msToFrames(pace.ms)
  const label = 'Length of this photo when the set plays (frames at 60 fps)'
  return (
    <div className={`slider-row hold${own ? ' own' : ''}`} role="group" aria-label={label}>
      <span className="slider-icon" title={label}><Icon name="hold" size={20} /></span>
      <input type="range" min={0} max={HOLD_STEPS.length - 1} step={1} value={stepIndex(shown)}
        aria-label={label} title={label} aria-valuetext={holdLabel(HOLD_STEPS[stepIndex(shown)])}
        onChange={(e) => onChange(HOLD_STEPS[Number(e.target.value)])} />
      <button type="button" className="slider-value" disabled={!own}
        title={own ? `Own length. Tap to follow the player's pace (${pace.label}) again` : `Follows the player's pace (${pace.label})`}
        aria-label={own ? `Own length ${holdLabel(own)}. Tap to follow the player's pace again` : `Follows the player's pace, ${pace.label}`}
        onClick={() => onChange(null)}>
        {own ? holdLabel(own) : `Pace ${pace.label}`}
      </button>
    </div>
  )
}
