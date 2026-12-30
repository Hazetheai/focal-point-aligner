// The hidden picker for photos and clips. iOS hands over a pick from the photo library all or
// nothing: when one photo cannot be loaded (still in iCloud, no connection) the page gets
// `cancel`, exactly as when the person closes the picker, and no word about which one it was.
import { useEffect, useRef } from 'react'
import { NOTHING_ARRIVED } from '../engine/importNote.js'

export default function PhotoInput({ inputRef, onFiles, showToast }) {
  const nothing = useRef(null)
  useEffect(() => { nothing.current = () => showToast(NOTHING_ARRIVED, { quiet: true, ms: 8000 }) })
  useEffect(() => {
    const el = inputRef.current
    const cancelled = () => nothing.current()
    el.addEventListener('cancel', cancelled) // React has no onCancel for an input
    return () => el.removeEventListener('cancel', cancelled)
  }, [inputRef])
  return (
    <input ref={inputRef} type="file" accept="image/*,video/*" multiple hidden
      onChange={(e) => {
        const files = [...e.target.files]
        e.target.value = '' // the same pick again is a change again
        if (files.length) onFiles(files)
        else nothing.current()
      }} />
  )
}
