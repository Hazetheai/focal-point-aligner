// Phone app: the list of sets (home) and one open set.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Icon } from '../icons.jsx'
import { resolveTheme, toggleTheme } from '../theme.js'
import * as db from '../engine/db.js'
import SetScreen from './SetScreen.jsx'
import { copyName, copySet, defaultSetName, emptyWeave, hasFocal, importFiles, newSet, thumbUrl, weaveSourceName, weavesOf } from './store.js'
import { Btn, Progress, Sheet, Toast } from './ui.jsx'
import { useToast } from './useToast.js'
import { HelpButton, HelpLayer } from './helpMode.jsx'

const standalone = () => window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true

export default function PhoneApp() {
  const [openId, setOpenId] = useState(() => sessionStorage.getItem('fpa-phone-open') || null)
  const [note, setNote] = useState(null) // said once the set is open (pictures that could not be added)
  const open = useCallback((id, text = null) => {
    setOpenId(id)
    setNote(text)
    if (id) sessionStorage.setItem('fpa-phone-open', id)
    else sessionStorage.removeItem('fpa-phone-open')
  }, [])
  return (
    <>
      {openId ? <SetScreen key={openId} setId={openId} onClose={() => open(null)} onOpenSet={open} note={note} /> : <Home onOpen={open} />}
      <HelpLayer />
    </>
  )
}

function Home({ onOpen }) {
  const [sets, setSets] = useState(null)
  const [stats, setStats] = useState({})
  const [busy, setBusy] = useState(null)
  const [theme, setTheme] = useState(resolveTheme())
  const [toast, showToast] = useToast()
  const pick = useRef(null)

  const [menu, setMenu] = useState(null) // the set whose actions sheet is open
  const [showArchived, setShowArchived] = useState(false)

  const load = useCallback(async () => {
    let list = (await db.listSets()).sort((a, b) => (b.updated || 0) - (a.updated || 0))
    const out = {}
    const gone = []
    for (const s of list) {
      const items = (await db.listItems(s.id)).filter((it) => !it.weave_master && !s.removed?.includes(it.id))
      // Opening Weave and leaving before any pick leaves an empty weave behind: clear it away.
      if (emptyWeave(s, items.length)) { gone.push(s.id); continue }
      const first = s.arrangements?.[s.arrangement_active]?.[0] || items[0]?.id
      out[s.id] = { count: items.length, focal: items.filter(hasFocal).length, cover: first ? await thumbUrl(first).catch(() => null) : null }
    }
    for (const id of gone) await db.deleteSet(id)
    list = list.filter((s) => !gone.includes(s.id))
    // A weave remembers its set's name, so it still says where it came from if that set goes.
    for (const s of list) {
      const src = s.weave && list.find((o) => o.id === s.weave.source)
      if (src && s.weave.source_name !== src.name) {
        s.weave = { ...s.weave, source_name: src.name }
        await db.putSet(s)
      }
    }
    setSets(list)
    setStats(out)
  }, [])
  /** Run a change to the sets; one that fails says why and never leaves the progress box up. */
  const attempt = useCallback(async (what, fn) => {
    try {
      await fn()
    } catch (e) {
      setBusy(null)
      showToast(`${what}: ${db.whyNotSaved(e)}`)
    }
  }, [showToast])
  useEffect(() => {
    let alive = true
    Promise.resolve().then(() => alive && attempt('Your sets could not be read', load))
    return () => { alive = false }
  }, [load, attempt])

  const create = (files) => attempt('The set was not made', async () => {
    if (!files.length) return
    const set = newSet(defaultSetName())
    await db.putSet(set)
    if (standalone()) db.persistStorage()
    setBusy({ label: 'Adding photos and clips', done: 0, total: files.length })
    const { added, failed } = await importFiles(set.id, files, [], (done, total) => setBusy({ label: 'Adding photos and clips', done, total }))
    const note = failed.length ? `${failed.length} could not be added: ${failed[0]}` : null
    if (!added.length) {
      await db.deleteSet(set.id)
      setBusy(null)
      showToast(note)
      return
    }
    const ids = added.map((it) => it.id)
    await db.putSet({ ...set, order: ids, arrangements: { original: ids }, current_id: ids[0] ?? null, updated: Date.now() })
    setBusy(null)
    onOpen(set.id, note)
  })

  const remove = async (set) => {
    const weaves = weavesOf(sets, set.id).length
    const keep = weaves ? ` Its ${weaves === 1 ? 'weave stays' : `${weaves} weaves stay`}, with the clips they use.` : ''
    // eslint-disable-next-line no-alert
    if (!window.confirm(`Delete "${set.name}" and its ${stats[set.id]?.count ?? ''} pictures from this app?${keep} Your Photos library is not touched.`)) return
    setMenu(null)
    await attempt('The set was not deleted', async () => { await db.deleteSet(set.id); await load() })
  }
  const rename = (set, name) => attempt('The name was not saved', async () => {
    const v = name.trim()
    if (!v || v === set.name) return
    await db.putSet({ ...((await db.getSet(set.id)) || set), name: v })
    await load()
  })
  const copy = (set) => attempt('The set was not copied', async () => {
    setMenu(null)
    setBusy({ label: 'Copying the set' })
    const made = await copySet(set.id, copyName(set.name, sets))
    setBusy(null)
    showToast(`Copied as "${made.name}": its pictures share the same files, so the copy takes almost no space`)
    await load()
  })
  const archive = (set, on) => attempt('That was not saved', async () => {
    setMenu(null)
    const cur = (await db.getSet(set.id)) || set // read again: a rename just before must not be undone
    await db.putSet({ ...cur, archived: on })
    showToast(on ? `"${set.name}" is in the archive, at the bottom of the list` : `"${set.name}" is back in the list`)
    await load()
  })

  // Sets in the list, each followed by its weaves (indented); a weave whose set is gone, or
  // in the other list, stands on its own and says where it came from.
  const listed = (archived) => {
    const here = (sets || []).filter((s) => !!s.archived === archived)
    const ids = new Set(here.map((s) => s.id))
    const out = []
    for (const s of here) {
      if (s.weave && ids.has(s.weave.source)) continue
      out.push({ s, child: false })
      for (const w of weavesOf(here, s.id)) out.push({ s: w, child: true })
    }
    return out
  }
  const active = listed(false)
  const archivedList = listed(true)
  const card = ({ s, child }) => {
    const st = stats[s.id]
    return (
      <li key={s.id} className={`set-card${child ? ' child' : ''}`}>
        <button type="button" className="set-open" onClick={() => onOpen(s.id)}
          aria-label={`Open ${s.name}${s.weave ? `, a weave of ${weaveSourceName(s, sets)}` : ''}`}>
          <span className="set-cover">
            {st?.cover && <img src={st.cover} alt="" />}
            {s.weave && <span className="set-badge" title="A weave" aria-hidden="true"><Icon name="weave" size={16} /></span>}
          </span>
          <span className="set-text">
            <span className="set-name">{s.name}</span>
            <span className="set-meta">
              {s.weave && (
                <span className="set-weave">
                  Weave of {weaveSourceName(s, sets)}
                  {st && !st.count && s.weave.picks?.length ? ` · draft, ${s.weave.picks.length} pick${s.weave.picks.length === 1 ? '' : 's'}` : ''}
                </span>
              )}
              {st ? `${st.count} picture${st.count === 1 ? '' : 's'} · ${st.focal}/${st.count} focal` : '…'}
              {' · '}{s.target_width}×{s.target_height}
            </span>
          </span>
        </button>
        <Btn icon="more" label={`${s.name}: rename, copy, archive or delete`} onClick={() => setMenu(s)} />
      </li>
    )
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-side"><HelpButton /></div>
        <h1 className="topbar-title">Aligner</h1>
        <div className="topbar-side end">
          <Btn icon={theme === 'dark' ? 'sun' : 'moon'} label={theme === 'dark' ? 'Light theme' : 'Dark theme'}
            onClick={() => setTheme(toggleTheme())} />
        </div>
      </header>
      <main className="home" data-help-now={sets ? homeNow(active, archivedList) : ''}>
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
        <ul className="set-list">{active.map(card)}</ul>
        {!!archivedList.length && (
          <>
            <button type="button" className="secondary archive-toggle" aria-expanded={showArchived}
              title={showArchived ? 'Hide the archived sets' : 'Show the archived sets'} aria-label={showArchived ? 'Hide the archived sets' : 'Show the archived sets'}
              onClick={() => setShowArchived((v) => !v)}>
              <Icon name="archive" /> Archive · {archivedList.length}
              <Icon name="chevron" className={showArchived ? 'open' : ''} />
            </button>
            {showArchived && <ul className="set-list archived">{archivedList.map(card)}</ul>}
          </>
        )}
      </main>
      {menu && (
        <SetMenu set={menu} sets={sets} onClose={() => setMenu(null)} onOpen={(id) => { setMenu(null); onOpen(id) }}
          onRename={(name) => rename(menu, name)} onCopy={() => copy(menu)} onArchive={(on) => archive(menu, on)} onDelete={() => remove(menu)} />
      )}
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

/** One set's actions: rename, its weaves (or the set it weaves), copy, archive, delete. */
function SetMenu({ set, sets, onClose, onOpen, onRename, onCopy, onArchive, onDelete }) {
  const weaves = weavesOf(sets, set.id)
  const source = set.weave && sets.find((o) => o.id === set.weave.source)
  const typed = useRef(set.name)
  // Closing the sheet keeps a name typed but not confirmed yet.
  const close = () => { onRename(typed.current); onClose() }
  return (
    <Sheet title={set.weave ? 'Weave' : 'Set'} onClose={close}>
      <label className="field">
        <span>Name</span>
        <input className="name-input" defaultValue={set.name} aria-label="Set name" enterKeyHint="done"
          onChange={(e) => { typed.current = e.target.value }}
          onBlur={(e) => onRename(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }} />
      </label>
      {set.weave && (
        <div className="menu-rel">
          <span className="set-weave">Weave of {weaveSourceName(set, sets)}</span>
          {source && (
            <button type="button" className="secondary" title={`Open ${source.name}, the set this weave picks from`} aria-label={`Open ${source.name}, the set this weave picks from`}
              onClick={() => onOpen(source.id)}>Open {source.name}</button>
          )}
        </div>
      )}
      {!!weaves.length && (
        <div className="menu-rel">
          <span className="set-weave">Weaves of this set</span>
          {weaves.map((w) => (
            <button key={w.id} type="button" className="secondary menu-weave" title={`Open the weave ${w.name}`} aria-label={`Open the weave ${w.name}`}
              onClick={() => onOpen(w.id)}><Icon name="weave" /> {w.name}</button>
          ))}
        </div>
      )}
      <div className="menu-actions">
        <button type="button" className="secondary" title="Copy the set: the copy shares its files, so it takes almost no space" aria-label="Copy the set: the copy shares its files, so it takes almost no space"
          onClick={onCopy}><Icon name="duplicate" /> Copy</button>
        <button type="button" className="secondary" title={set.archived ? 'Take it out of the archive' : 'Archive: move it to the Archive at the bottom of the list'}
          aria-label={set.archived ? 'Take it out of the archive' : 'Archive: move it to the Archive at the bottom of the list'}
          onClick={() => onArchive(!set.archived)}><Icon name={set.archived ? 'restore' : 'archive'} /> {set.archived ? 'Unarchive' : 'Archive'}</button>
        <button type="button" className="secondary danger" title="Delete the set from this app" aria-label="Delete the set from this app"
          onClick={onDelete}><Icon name="trash" /> Delete</button>
      </div>
    </Sheet>
  )
}

/** "Right now" for help mode on the list of sets. */
function homeNow(active, archived) {
  const count = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`
  const weaves = active.filter((x) => x.s.weave).length
  const out = [`In the list: ${count(active.length - weaves, 'set')} and ${count(weaves, 'weave')} (each weave sits under the set it picks from).`]
  if (archived.length) out.push(`In the archive: ${archived.length}.`)
  return out.join(' ')
}
