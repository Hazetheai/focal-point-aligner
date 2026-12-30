import { useCallback, useEffect, useRef, useState } from 'react'

/** One toast at a time: { text, action?: {label, run}, onGone?, quiet? }. A quiet one also goes with the next tap. */
export function useToast() {
  const [toast, setToast] = useState(null)
  const timer = useRef(null)
  const current = useRef(null)
  const finish = useCallback(() => {
    const t = current.current
    current.current = null
    clearTimeout(timer.current)
    setToast(null)
    t?.onGone?.()
  }, [])
  const show = useCallback((text, opts = {}) => {
    if (current.current) finish()
    const t = { text, ...opts, id: Date.now() }
    current.current = t
    setToast(t)
    timer.current = setTimeout(finish, opts.ms || (opts.action ? 6000 : 4000))
  }, [finish])
  const act = useCallback(() => {
    const t = current.current
    current.current = null
    clearTimeout(timer.current)
    setToast(null)
    t?.action?.run()
  }, [])
  const quiet = !!toast?.quiet
  useEffect(() => {
    if (!quiet) return undefined
    document.addEventListener('pointerdown', finish, true)
    return () => document.removeEventListener('pointerdown', finish, true)
  }, [quiet, finish])
  useEffect(() => () => { clearTimeout(timer.current); current.current?.onGone?.() }, [])
  return [toast ? { ...toast, act } : null, show]
}
