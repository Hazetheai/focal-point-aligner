import { useCallback, useEffect, useRef, useState } from 'react'
import { IconHold } from './icons.jsx'
import { HOLD_STEPS, PACE_EVENT, holdLabel, msToFrames, normalizeHold, readPace, stepIndex } from './hold.js'

const TITLE = 'Length of this picture when the sequence plays (frames at 60 fps)'

/**
 * How long the current still holds when the sequence plays. Without its own length it
 * follows the player's pace (shown dimmed); the value button puts it back on the pace.
 * Drags preview locally and save once the slider settles; `flushRef` saves at once (leaving the set)
 * and throws when that fails. `onChange(frames)` returns a promise and shows its own errors.
 */
export default function HoldControl({ frames, onChange, disabled, flushRef }) {
  const own = normalizeHold(frames)
  const [pace, setPace] = useState(readPace)
  const [draft, setDraft] = useState(null) // frames while dragging
  const timer = useRef(null)
  const pending = useRef(null) // a value not saved yet: saved on unmount too (moving on)
  const saving = useRef(null) // the request on its way

  useEffect(() => {
    const on = () => setPace(readPace())
    window.addEventListener(PACE_EVENT, on)
    window.addEventListener('storage', on)
    return () => { window.removeEventListener(PACE_EVENT, on); window.removeEventListener('storage', on) }
  }, [])
  useEffect(() => () => {
    clearTimeout(timer.current)
    if (pending.current && !saving.current) pending.current.save().catch(() => {})
  }, [])

  /** Save now, after a save already on its way. When it fails the length stays here, for the next try. */
  const flush = useCallback(async () => {
    clearTimeout(timer.current)
    await saving.current?.catch(() => {})
    const now = pending.current
    if (!now) return
    saving.current = now.save()
    try { await saving.current } finally { saving.current = null }
    if (pending.current !== now) return
    pending.current = null
    setDraft(null)
  }, [])

  useEffect(() => {
    if (!flushRef) return undefined
    flushRef.current = flush
    return () => { flushRef.current = null }
  }, [flush, flushRef])

  const shown = draft ?? own ?? msToFrames(pace.ms)
  const set = (v) => {
    setDraft(v)
    clearTimeout(timer.current)
    pending.current = { save: () => onChange(v) }
    timer.current = setTimeout(() => { flush().catch(() => {}) }, 250)
  }
  const isOwn = draft != null || own != null
  return (
    <div className={`hold-control${isOwn ? ' own' : ''}`} title={TITLE}>
      <IconHold />
      <input
        type="range"
        min={0}
        max={HOLD_STEPS.length - 1}
        step={1}
        value={stepIndex(shown)}
        disabled={disabled}
        aria-label={TITLE}
        aria-valuetext={holdLabel(HOLD_STEPS[stepIndex(shown)])}
        onChange={(e) => set(HOLD_STEPS[Number(e.target.value)])}
        onPointerUp={(e) => e.currentTarget.blur()}
      />
      <button
        type="button"
        className="hold-value mono"
        disabled={disabled || !isOwn}
        title={isOwn ? `Own length ${holdLabel(shown)}. Click to follow the player’s pace (${pace.label}) again` : `Follows the player’s pace (${pace.label}); drag the slider to give this picture its own length`}
        aria-label={isOwn ? 'Follow the player’s pace again' : `Follows the player’s pace, ${pace.label}`}
        onClick={() => { clearTimeout(timer.current); pending.current = null; setDraft(null); onChange(null).catch(() => {}) }}
      >
        {isOwn ? holdLabel(shown) : `Pace ${pace.label}`}
      </button>
    </div>
  )
}
