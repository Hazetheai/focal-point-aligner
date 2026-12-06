import { useEffect, useLayoutEffect, useMemo, useState } from 'react'
import { IconClose } from './icons.jsx'

const PAD = 6
const CARD_W = 340

/** Guided tour: dims the window, outlines one control per step and explains it. */
export default function Tour({ steps, onClose }) {
  const visible = useMemo(
    () => steps.filter((s) => !s.target || document.querySelector(s.target)),
    [steps],
  )
  const [i, setI] = useState(0)
  const [rect, setRect] = useState(null)
  const [viewport, setViewport] = useState({ w: window.innerWidth, h: window.innerHeight })
  const step = visible[i]
  const last = i >= visible.length - 1

  useLayoutEffect(() => {
    if (!step?.target) {
      setRect(null)
      return
    }
    const el = document.querySelector(step.target)
    if (!el) {
      setRect(null)
      return
    }
    el.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
    setRect(el.getBoundingClientRect())
  }, [step, viewport])

  useEffect(() => {
    const onResize = () => setViewport({ w: window.innerWidth, h: window.innerHeight })
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])

  useEffect(() => {
    // While the tour is open no key reaches the app (its hotkeys would act behind the tour).
    const onKey = (e) => {
      e.stopPropagation()
      if (e.key === 'Escape') {
        e.preventDefault()
        onClose()
      } else if (e.key === 'ArrowRight' || e.key === 'Enter') {
        e.preventDefault()
        if (last) onClose()
        else setI((n) => n + 1)
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault()
        setI((n) => Math.max(0, n - 1))
      } else if (e.key !== 'Tab') {
        e.preventDefault()
      }
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [last, onClose])

  if (!step) return null

  const spot = rect && {
    left: rect.left - PAD,
    top: rect.top - PAD,
    width: rect.width + PAD * 2,
    height: rect.height + PAD * 2,
  }
  let card
  if (!spot) {
    card = { left: (viewport.w - CARD_W) / 2, top: Math.max(24, viewport.h / 2 - 120) }
  } else {
    const below = spot.top + spot.height + 12
    const roomBelow = viewport.h - below
    const top = roomBelow > 200 ? below : Math.max(12, spot.top - 12 - 200)
    const left = Math.min(Math.max(12, spot.left + spot.width / 2 - CARD_W / 2), viewport.w - CARD_W - 12)
    // A target taller than the window (the stage): put the card inside its top edge.
    card = spot.height > viewport.h - 260
      ? { left, top: Math.max(12, spot.top + 16) }
      : { left, top }
  }

  return (
    <div className="tour-layer" role="dialog" aria-modal="true" aria-label="Tour">
      {spot
        ? <div className="tour-spot" style={spot} />
        : <div className="tour-dim" />}
      <div className="tour-card" style={{ ...card, width: CARD_W }}>
        <div className="tour-card-head">
          <span className="tour-count mono">{i + 1} / {visible.length}</span>
          <button
            type="button"
            className="secondary icon-btn"
            title="End the tour (Esc)"
            aria-label="End the tour"
            onClick={onClose}
          >
            <IconClose />
          </button>
        </div>
        <h3>{step.title}</h3>
        <p>{step.body}</p>
        <div className="btnrow tour-actions">
          <button type="button" className="secondary" disabled={i === 0} onClick={() => setI((n) => n - 1)}>
            Back
          </button>
          <button type="button" autoFocus onClick={() => (last ? onClose() : setI((n) => n + 1))}>
            {last ? 'Finish' : 'Next'}
          </button>
        </div>
      </div>
    </div>
  )
}
