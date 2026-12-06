import { useEffect, useState } from 'react'

// How much the controls explain themselves when pointed at:
//   high   — an explanation pops up at once (title + what it is for)
//   medium — the usual short tooltip from the browser
//   low    — no pop-ups; just the name after a few seconds of hovering
const KEY = 'fpa-help-level'
const EVENT = 'fpa-help-level'

export const HELP_LEVELS = [
  { id: 'high', label: 'High', title: 'High: every button explains itself as soon as you point at it' },
  { id: 'medium', label: 'Medium', title: 'Medium: a short tooltip after a moment (the usual)' },
  { id: 'low', label: 'Low', title: 'Low: no pop-ups; only the name, after a few seconds' },
]

export function getHelpLevel() {
  try {
    const v = localStorage.getItem(KEY)
    return HELP_LEVELS.some((l) => l.id === v) ? v : 'medium'
  } catch {
    return 'medium'
  }
}

export function setHelpLevel(level) {
  try { localStorage.setItem(KEY, level) } catch { /* ignore */ }
  window.dispatchEvent(new CustomEvent(EVENT, { detail: level }))
}

export function useHelpLevel() {
  const [level, setLevel] = useState(getHelpLevel)
  useEffect(() => {
    const on = (e) => setLevel(e.detail)
    window.addEventListener(EVENT, on)
    return () => window.removeEventListener(EVENT, on)
  }, [])
  return [level, setHelpLevel]
}
