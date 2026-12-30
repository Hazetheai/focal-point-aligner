import { useCallback, useEffect, useRef, useState } from 'react'

/** One message at a time. A new one takes the place of the one there, whose onGone runs. */
function useMessage() {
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

/**
 * [toasts, showToast(text, { action?: {label, run}, onGone?, quiet?, ms? })]. A quiet one also goes
 * with the next tap. A message with an action (Undo) has a place of its own: its onGone deletes what
 * was removed, so only its time, or another action by the person, may end it, never a note or an error.
 */
export function useToast() {
  const [undo, showUndo] = useMessage()
  const [note, showNote] = useMessage()
  const show = useCallback((text, opts = {}) => (opts.action ? showUndo : showNote)(text, opts), [showUndo, showNote])
  return [[note, undo].filter(Boolean), show]
}
