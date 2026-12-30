import { useEffect, useState } from 'react'
import { api } from './api.js'

/** Start screen, in the bottom line: ffmpeg is not on this computer, with the way to it. It looks again when the
 *  window gets the focus, so the note goes once ffmpeg can be found. */
export default function VideoToolsNote({ onOpenHelp }) {
  const [missing, setMissing] = useState([])
  useEffect(() => {
    let gone = false
    const look = () => api.health().then((h) => { if (!gone) setMissing(h.missing_video_tools || []) }).catch(() => {})
    look()
    window.addEventListener('focus', look)
    return () => { gone = true; window.removeEventListener('focus', look) }
  }, [])
  if (!missing.length) return null
  return (
    <button
      type="button"
      className="secondary video-tools-note"
      title="Photos work without it. Clips need the free program ffmpeg, which does not come with the app: without it they are not exported, and their frames can be off"
      onClick={() => onOpenHelp('troubleshooting.md')}
    >
      {missing.includes('ffmpeg') ? 'ffmpeg' : 'ffprobe'} is missing: clips need it. How to get it
    </button>
  )
}
