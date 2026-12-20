// Phone app: the list of sets (home) and one open set.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Icon } from '../icons.jsx'
import { resolveTheme, toggleTheme } from '../theme.js'
import * as db from '../engine/db.js'
import SetScreen from './SetScreen.jsx'
import { defaultSetName, hasFocal, importFiles, newSet, thumbUrl } from './store.js'
import { Btn, Progress, Toast } from './ui.jsx'
import { useToast } from './useToast.js'

const standalone = () => window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true

export default function PhoneApp() {
  const [openId, setOpenId] = useState(() => sessionStorage.getItem('fpa-phone-open') || null)
  const open = useCallback((id) => {
    setOpenId(id)
    if (id) sessionStorage.setItem('fpa-phone-open', id)
    else sessionStorage.removeItem('fpa-phone-open')
  }, [])
  if (openId) return <SetScreen key={openId} setId={openId} onClose={() => open(null)} onOpenSet={open} />
  return <Home onOpen={open} />
}

function Home({ onOpen }) {
  const [sets, setSets] = useState(null)
  const [stats, setStats] = useState({})
  const [busy, setBusy] = useState(null)
  const [theme, setTheme] = useState(resolveTheme())
  const [toast, showToast] = useToast()
  const pick = useRef(null)

  const load = useCallback(async () => {
    const list = (await db.listSets()).sort((a, b) => (b.updated || 0) - (a.updated || 0))
    setSets(list)
    const out = {}
    for (const s of list) {
      const items = (await db.listItems(s.id)).filter((it) => !it.weave_master)
      const first = s.arrangements?.[s.arrangement_active]?.[0] || items[0]?.id
      out[s.id] = { count: items.length, focal: items.filter(hasFocal).length, cover: first ? await thumbUrl(first) : null }
    }
    setStats(out)
  }, [])
  useEffect(() => {
    let alive = true
    Promise.resolve().then(() => alive && load())
    return () => { alive = false }
  }, [load])

  const create = async (files) => {
    if (!files.length) return
    const set = newSet(defaultSetName())
    await db.putSet(set)
    if (standalone()) db.persistStorage()
    setBusy({ label: 'Adding photos and clips', done: 0, total: files.length })
    const { added, failed } = await importFiles(set.id, files, [], (done, total) => setBusy({ label: 'Adding photos and clips', done, total }))
    const ids = added.map((it) => it.id)
    await db.putSet({ ...set, order: ids, arrangements: { original: ids }, current_id: ids[0] ?? null, updated: Date.now() })
    setBusy(null)
    if (failed.length) showToast(`${failed.length} could not be added: ${failed[0]}`)
    onOpen(set.id)
  }

  const remove = async (set) => {
    // eslint-disable-next-line no-alert
    if (!window.confirm(`Delete "${set.name}" and its ${stats[set.id]?.count ?? ''} photos from this app? Your Photos library is not touched.`)) return
    await db.deleteSet(set.id)
    load()
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-side" />
        <h1 className="topbar-title">Aligner</h1>
        <div className="topbar-side end">
          <Btn icon={theme === 'dark' ? 'sun' : 'moon'} label={theme === 'dark' ? 'Light theme' : 'Dark theme'}
            onClick={() => setTheme(toggleTheme())} />
        </div>
      </header>
      <main className="home">
        {!standalone() && (
          <p className="note">
            <strong>Add this app to your Home Screen</strong> so your photos and focal points are kept:
            tap <em>Share</em>, then <em>Add to Home Screen</em>. Safari alone may clear them.
          </p>
        )}
        {sets && !sets.length && (
          <div className="empty">
            <p>Pick photos (or clips) to start a set. Tap each subject, then save the pictures aligned, play them, or send the set to your Mac.</p>
          </div>
        )}
        <ul className="set-list">
          {(sets || []).map((s) => {
            const st = stats[s.id]
            return (
              <li key={s.id} className="set-card">
                <button type="button" className="set-open" onClick={() => onOpen(s.id)} aria-label={`Open ${s.name}`}>
                  <span className="set-cover">
                    {st?.cover && <img src={st.cover} alt="" />}
                    {s.weave && <span className="set-badge" title="A weave" aria-hidden="true"><Icon name="weave" size={16} /></span>}
                  </span>
                  <span className="set-text">
                    <span className="set-name">{s.name}</span>
                    <span className="set-meta">
                      {s.weave && (
                        <span className="set-weave">
                          Weave of {s.weave.source_name || sets.find((o) => o.id === s.weave.source)?.name || 'a deleted set'}
                          {st && !st.count && s.weave.picks?.length ? ` · draft, ${s.weave.picks.length} pick${s.weave.picks.length === 1 ? '' : 's'}` : ''}
                        </span>
                      )}
                      {st ? `${st.count} picture${st.count === 1 ? '' : 's'} · ${st.focal}/${st.count} focal` : '…'}
                      {' · '}{s.target_width}×{s.target_height}
                    </span>
                  </span>
                </button>
                <Btn icon="trash" label={`Delete ${s.name}`} className="danger-quiet" onClick={() => remove(s)} />
              </li>
            )
          })}
        </ul>
      </main>
      <footer className="bottombar">
        <input ref={pick} type="file" accept="image/*,video/*" multiple hidden
          onChange={(e) => { const f = [...e.target.files]; e.target.value = ''; create(f) }} />
        <button type="button" className="primary wide" onClick={() => pick.current.click()} disabled={!!busy}>
          <Icon name="add" /> New set from Photos
        </button>
      </footer>
      {busy && <Progress {...busy} />}
      <Toast toast={toast} />
    </div>
  )
}
