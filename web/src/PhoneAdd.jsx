import { useCallback, useEffect, useRef, useState } from 'react'
import { api, pickFolder, readSse } from './api.js'
import { IconFile, IconFolder, IconPhoneImport, IconRefresh } from './icons.jsx'
import { defaultPicks, partsOf, phoneAddMessage, plural, sizeText } from './phoneAdd.js'
import { IS_WINDOWS } from './platform.js'

const IMPORTER = IS_WINDOWS ? 'the Photos app or File Explorer' : 'Image Capture'

function dayLabel(day) {
  return new Date(`${day}T12:00:00`).toLocaleDateString(undefined, {
    weekday: 'short', day: 'numeric', month: 'short', year: 'numeric',
  })
}

/**
 * Add from phone: what is new in the phone folder (filled by cable), by day, and the sets the phone app sent to
 * Downloads. `onDone({payload, info, error})` closes it; `onPickZip` is the old way, a .zip from anywhere.
 */
export default function PhoneAdd({ shortPath, onDone, onClose, onPickZip }) {
  const [found, setFound] = useState(null)
  const [picks, setPicks] = useState({ days: [], zips: [] })
  const [everything, setEverything] = useState(false)
  const [error, setError] = useState('')
  const [looking, setLooking] = useState(false)
  const [progress, setProgress] = useState(null) // while adding: {done, total, label}
  const touched = useRef(false) // ticks changed by hand survive another look
  const latest = useRef(0) // only the newest look counts
  const choosing = useRef(false) // a folder picker is open, or its answer is on the way
  const adding = progress !== null

  const show = useCallback((data) => {
    setFound(data)
    setPicks((cur) => (touched.current
      ? {
          days: cur.days.filter((d) => data.days.some((x) => x.day === d)),
          zips: cur.zips.filter((z) => data.zips.some((x) => x.path === z)),
        }
      : defaultPicks(data)))
  }, [])

  const attempt = useCallback(async (fn, { quiet = false } = {}) => {
    const turn = ++latest.current
    setLooking(true)
    if (!quiet) setError('')
    try {
      const data = await fn()
      if (turn === latest.current) show(data)
    } catch (e) {
      if (turn === latest.current) setError(e.message || String(e))
    } finally {
      if (turn === latest.current) setLooking(false)
    }
  }, [show])

  const look = useCallback(() => attempt(() => api.phoneFind(everything)), [attempt, everything])
  useEffect(() => { look() }, [look])

  // Back from the importer: look again.
  useEffect(() => {
    if (adding) return undefined
    const again = () => { if (!choosing.current) attempt(() => api.phoneFind(everything), { quiet: true }) }
    window.addEventListener('focus', again)
    return () => window.removeEventListener('focus', again)
  }, [attempt, everything, adding])

  function toggle(kind, id) {
    touched.current = true
    setPicks((cur) => ({
      ...cur,
      [kind]: cur[kind].includes(id) ? cur[kind].filter((x) => x !== id) : [...cur[kind], id],
    }))
  }

  async function choose(key, title) {
    choosing.current = true
    try {
      const path = await pickFolder(title)
      if (!path) return
      await attempt(async () => {
        const data = await api.phoneFolders({ [key]: path })
        if (key === 'phone_folder') touched.current = false
        return everything ? api.phoneFind(true) : data
      })
    } catch (e) {
      setError(e.message || String(e))
    } finally {
      choosing.current = false
    }
  }

  async function add() {
    setError('')
    setProgress({ done: 0, total: 0, label: '' })
    try {
      const res = await api.phoneAdd({ ...picks, everything })
      const report = await readSse(res, (ev) => { if (ev.phase === 'copy') setProgress(ev) })
      if (!report?.complete || report.error) throw new Error(report?.error || 'The app stopped answering')
      onDone({ payload: report, ...phoneAddMessage(report) })
    } catch (e) {
      setError(e.message || String(e))
      setProgress(null)
    }
  }

  const count = picks.days.length + picks.zips.length
  const nothing = found && !found.days.length && !found.zips.length
  const notes = found ? [
    ...found.problems,
    !found.heic_available && found.days.some((d) => d.heic)
      && 'HEIC photos cannot be read yet and will be left out: see Help, Check setup.',
    found.online_only > 0 && `${plural(found.online_only, 'file')} only online in Dropbox: make the folder available offline.`,
    Object.keys(found.unreadable).length > 0
      && `Left out, the Aligner cannot read them: ${Object.entries(found.unreadable).map(([ext, n]) => `${n} ${ext}`).join(', ')}.`,
  ].filter(Boolean) : []

  return (
    <div className="export-overlay" onClick={() => !adding && onClose()}>
      <div className="export-card wide phone-add" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Add from phone">
        <h2>Add from phone</h2>
        <div className="field-row">
          <span className="rl">Phone folder</span>
          <div className="rc">
            <span className={`mono phone-path${found?.phone_folder ? '' : ' muted'}`} title={found?.phone_folder || ''}>
              {found?.phone_folder ? shortPath(found.phone_folder) : 'Not chosen yet'}
            </span>
            <button className="secondary icon-btn" type="button" disabled={adding || looking} title="Choose the phone folder" aria-label="Choose the phone folder" onClick={() => choose('phone_folder', 'Choose the folder you import the phone into')}>
              <IconFolder />
            </button>
          </div>
        </div>
        <div className="field-row">
          <span className="rl">Voice goes to</span>
          <div className="rc">
            <span className="mono phone-path" title={found?.voice_folder || ''}>{shortPath(found?.voice_folder)}</span>
            <button className="secondary icon-btn" type="button" disabled={adding || looking} title="Choose the voice folder" aria-label="Choose the voice folder" onClick={() => choose('voice_folder', 'Choose where voice recordings go')}>
              <IconFolder />
            </button>
          </div>
        </div>
        <p className="muted">
          Plug the phone in and import with {IMPORTER} into the phone folder. Each day becomes a set; the phone folder is only read.
        </p>

        <ul className="queue phone-found" aria-label="New from the phone" aria-busy={looking}>
          {found?.days.map((d) => (
            <li key={d.day}>
              <label title={d.live ? `${plural(d.live, 'Live Photo movie')} left out` : undefined}>
                <input type="checkbox" checked={picks.days.includes(d.day)} disabled={adding} onChange={() => toggle('days', d.day)} />
                {' '}{dayLabel(d.day)} <span className="muted">{partsOf(d).join(' · ')}</span>
              </label>
              <span className="unit mono">{sizeText(d.bytes)}</span>
            </li>
          ))}
          {found?.zips.map((z) => (
            <li key={z.path}>
              <label title={z.path}>
                <input type="checkbox" checked={picks.zips.includes(z.path)} disabled={adding} onChange={() => toggle('zips', z.path)} />
                {' '}{z.name} <span className="muted">set from the phone app · {plural(z.media, 'file')} · {dayLabel(z.day)}</span>
              </label>
              <span className="unit mono">{sizeText(z.bytes)}</span>
            </li>
          ))}
          {!found && <li className="queue-empty">{error ? 'Could not look' : 'Looking…'}</li>}
          {nothing && (
            <li className="queue-empty">
              {found.phone_folder
                ? 'Nothing new in the phone folder or in Downloads.'
                : 'Choose the phone folder to see what is new in it. Sets from the phone app show here too when they are in Downloads.'}
            </li>
          )}
        </ul>
        <div className="phone-under">
          <label className="muted" title="Also list what you added before, to add it again">
            <input type="checkbox" checked={everything} disabled={adding} onChange={(e) => { touched.current = true; setEverything(e.target.checked) }} />
            {' '}Show added before{found?.already ? ` (${found.already})` : ''}
          </label>
          <span className="grow" />
          <button className="secondary icon-btn" type="button" disabled={adding || looking} title="Look again" aria-label="Look again" onClick={look}>
            <IconRefresh />
          </button>
        </div>
        {notes.map((n) => <p key={n} className="muted phone-note">{n}</p>)}

        <div className="phone-status" aria-live="polite">
          <span className={error ? 'error' : 'muted'}>
            {error || (adding ? (progress.label ? `Adding ${progress.label}` : 'Starting…') : '')}
          </span>
          <div className="progress" style={{ visibility: adding ? 'visible' : 'hidden' }}>
            <div style={{ width: `${progress?.total ? (100 * progress.done) / progress.total : 0}%` }} />
          </div>
        </div>
        <div className="btnrow">
          <button className="secondary" type="button" disabled={adding} onClick={onPickZip} title="Choose a set sent from the phone app, anywhere on this computer. In parts: choose the first, .zip.001">
            <IconFile /> Choose a .zip…
          </button>
          <span className="grow" />
          <button className="secondary" type="button" onClick={() => (adding ? api.phoneCancel().catch(() => {}) : onClose())}>
            {adding ? 'Stop' : 'Cancel'}
          </button>
          <button type="button" disabled={adding || looking || !count} onClick={add}>
            <IconPhoneImport /> {adding ? 'Adding…' : `Add${count ? ` ${count}` : ''}`}
          </button>
        </div>
      </div>
    </div>
  )
}
