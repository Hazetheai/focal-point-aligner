// One set: header (back · name · size · export), Focal / Preview / Arrange, tab bar.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Icon } from '../icons.jsx'
import ArrangeTab from './ArrangeTab.jsx'
import ExportSheet from './ExportSheet.jsx'
import FocalTab from './FocalTab.jsx'
import Player from './Player.jsx'
import PreviewTab from './PreviewTab.jsx'
import SizeSheet from './SizeSheet.jsx'
import StillsSheet from './StillsSheet.jsx'
import WeaveScreen from './WeaveScreen.jsx'
import * as db from '../engine/db.js'
import { failedNote } from '../engine/importNote.js'
import PhotoInput from './PhotoInput.jsx'
import { isVideo } from '../engine/clip.js'
import { duplicateItem, emptyWeave, hasFocal, importFiles, makeStills, mediaBitmap, newWeaveSet, stillsStorageProblem, useSet, weavesOf } from './store.js'
import { STILLS_MAX, stillPlan, wholeTrim } from '../engine/stills.js'
import { Btn, Progress, Sheet, Toasts } from './ui.jsx'
import { useToast } from './useToast.js'
import { HelpButton } from './helpMode.jsx'

const TABS = [
  { id: 'focal', label: 'Focal', icon: 'viewOriginal', title: 'Focal: tap the subject of each photo' },
  { id: 'preview', label: 'Preview', icon: 'viewAligned', title: 'Preview: the aligned picture; drag and pinch to fine-tune' },
  { id: 'arrange', label: 'Arrange', icon: 'slot', title: 'Arrange: order, sort by colour, play' },
]

const WEAVE_KEY = 'fpa-phone-weave' // the weave set whose Weave screen is open

export default function SetScreen({ setId, onClose, onOpenSet, note }) {
  const [toasts, showToast] = useToast()
  const s = useSet(setId, useCallback((e) => showToast(`Not saved: ${db.whyNotSaved(e)}`), [showToast]))
  const { set, items, updateSet, updateItem, addItems, removeItems, insertStills, applyWeave, isGone, flush } = s
  const [weaving, setWeaving] = useState(() => sessionStorage.getItem(WEAVE_KEY) === setId)
  const [tab, setTab] = useState(() => sessionStorage.getItem('fpa-phone-tab') || 'focal')
  const [sheet, setSheet] = useState(null) // 'size' | 'export'
  const [stillsFor, setStillsFor] = useState(null) // {clip, head}: the Stills sheet
  const [playing, setPlaying] = useState(false)
  const [busy, setBusy] = useState(null)
  const [renaming, setRenaming] = useState(false)
  const pick = useRef(null)

  useEffect(() => { sessionStorage.setItem('fpa-phone-tab', tab) }, [tab])
  useEffect(() => { if (note) showToast(note, { ms: 12000 }) }, [note, showToast])
  useEffect(() => {
    if (weaving) sessionStorage.setItem(WEAVE_KEY, setId)
    else if (sessionStorage.getItem(WEAVE_KEY) === setId) sessionStorage.removeItem(WEAVE_KEY)
  }, [weaving, setId])
  // This set's weaves: Weave opens one of them (a choice when there are several) instead of
  // making another each time.
  const [weaves, setWeaves] = useState([])
  const [weavePick, setWeavePick] = useState(false)
  useEffect(() => {
    let alive = true
    db.listSets().then((all) => { if (alive) setWeaves(weavesOf(all, setId)) }).catch(() => {})
    return () => { alive = false }
  }, [setId])
  const openWeave = (id) => {
    sessionStorage.setItem(WEAVE_KEY, id)
    onOpenSet(id)
  }
  const newWeave = async () => {
    await flush()
    const ws = newWeaveSet(set)
    try {
      await db.putSet(ws)
    } catch (e) {
      showToast(`The weave was not made: ${db.whyNotSaved(e)}`)
      return
    }
    openWeave(ws.id)
  }
  /** Weave: in a weave set, its screen; elsewhere this set's weave, a choice, or a new one. */
  const startWeave = async () => {
    if (set.weave) { setWeaving(true); return }
    await flush()
    if (!weaves.length) { newWeave(); return }
    setWeavePick(true)
  }
  /**
   * Back to all sets; a weave left with nothing in it is not kept. When the last changes cannot
   * be saved the set stays open with a message; asked again, it closes without them.
   */
  const unsaved = useRef(false)
  const leave = async () => {
    if (!await flush() && !unsaved.current) {
      unsaved.current = true
      showToast('The last changes are not saved: there may be no space left. Tap All sets again to leave without them', { ms: 8000 })
      return
    }
    if (emptyWeave(set, order.length)) await db.deleteSet(setId).catch(() => {})
    onClose()
  }

  const order = useMemo(() => set?.order || [], [set?.order])
  const index = Math.max(0, order.indexOf(set?.current_id))
  const current = items?.get(order[index]) || null

  // Decode neighbours ahead so going next / previous is instant.
  useEffect(() => {
    for (const d of [1, -1]) {
      const it = items?.get(order[index + d])
      if (it) mediaBitmap(it).catch(() => {})
    }
  }, [order, index, items])

  const go = useCallback((to) => {
    if (!order.length) return
    const i = Math.max(0, Math.min(order.length - 1, to))
    updateSet((st) => ({ ...st, current_id: st.order[i] }))
  }, [order.length, updateSet])

  const addPhotos = async (files) => {
    setBusy({ label: 'Adding photos and clips', done: 0, total: files.length })
    const taken = [...items.values()].map((it) => it.name)
    const { added, failed } = await importFiles(setId, files, taken, (done, total) => setBusy({ label: 'Adding photos and clips', done, total }))
    addItems(added)
    setBusy(null)
    const note = failedNote(failed)
    if (note) showToast(note, { ms: 12000 })
    else showToast(`Added ${added.length} item${added.length === 1 ? '' : 's'}`)
  }

  const remove = (id) => {
    const it = items.get(id)
    const r = removeItems([id])
    if (!r) return
    showToast(`Removed ${it?.name || 'the photo'}`, { action: { label: 'Undo', run: r.undo }, onGone: r.commit })
  }

  /** The copy goes right behind the picture in every arrangement, and is the one shown. */
  const duplicating = useRef(false)
  const duplicate = async (id) => {
    if (duplicating.current) return
    duplicating.current = true
    try {
      const copy = await duplicateItem(items.get(id), [...items.values()].map((it) => it.name))
      const r = insertStills(id, [copy], [{ names: [copy.id], place: 'after' }], true)
      if (r) showToast('Duplicated: this is the copy', { action: { label: 'Undo', run: r.undo }, onGone: r.commit })
    } catch (e) {
      showToast(`Not duplicated: ${db.whyNotSaved(e)}`)
    } finally {
      duplicating.current = false
    }
  }

  /** Stills from a clip: stored first (progress, Cancel), then put in the set; the toast offers Undo. */
  const runStills = async (clip, sections, keep, clipTiming = false) => {
    setStillsFor(null)
    let plan
    try {
      plan = stillPlan(clip, sections, { clipTiming })
    } catch (e) {
      showToast(e.message)
      return
    }
    if (!plan.total) { showToast('No stills in these sections'); return }
    if (plan.total > STILLS_MAX) { showToast(`At most ${STILLS_MAX} stills at a time; this would make ${plan.total}`); return }
    const space = await stillsStorageProblem(clip, plan.total)
    if (space) { showToast(space); return }
    const cancel = { on: false }
    setBusy({ label: 'Making stills', done: 0, total: plan.total, onCancel: () => { cancel.on = true } })
    let made
    try {
      made = await makeStills(clip, set, plan, [...items.values()].map((it) => it.name),
        (done, total) => setBusy((b) => (b ? { ...b, done, total } : b)), cancel)
    } catch (e) {
      setBusy(null)
      showToast(e.message === 'Cancelled' ? 'Stopped; no stills were added' : `Stills were not made: ${e.message}`)
      return
    }
    setBusy(null)
    const groups = plan.sections.map((sec, i) => ({
      names: made.filter((_, k) => plan.plan[k].section === i).map((it) => it.id), place: sec.place, position: sec.position,
    }))
    const r = insertStills(clip.id, made, groups, keep)
    if (!r) return
    showToast(`${made.length} still${made.length === 1 ? '' : 's'} made${keep ? '' : '; the clip left the set'}`,
      { action: { label: 'Undo', run: r.undo }, onGone: r.commit, ms: 8000 })
  }

  if (!set || !items) return <div className="app"><div className="loading">Opening…</div></div>

  if (weaving && set.weave) {
    return (
      <>
        <WeaveScreen set={set} items={items} updateSet={updateSet} applyWeave={applyWeave} isGone={isGone} showToast={showToast}
          onClose={(made) => { setWeaving(false); if (made) setTab('arrange') }} />
        <Toasts toasts={toasts} />
      </>
    )
  }

  const focalCount = order.filter((id) => hasFocal(items.get(id))).length
  const stills = { // for the bar under a clip, in Focal and in Preview
    onStills: (clip, head) => setStillsFor({ clip, head }),
    onReplaceStills: (clip) => runStills(clip, [wholeTrim(clip, 'in_place')], false),
  }
  const props = { set, items, order, index, current, go, updateSet, updateItem, showToast }
  const helpNow = setNow({ set, order, current, index, focalCount, tab, weaves })

  return (
    <div className="app" data-help-now={helpNow}>
      <header className="topbar">
        <div className="topbar-side">
          <Btn icon="left" label="All sets" onClick={leave} />
          <HelpButton />
        </div>
        {renaming ? (
          <input className="topbar-name" autoFocus defaultValue={set.name} aria-label="Set name"
            onBlur={(e) => { const v = e.target.value.trim(); if (v) updateSet((st) => ({ ...st, name: v })); setRenaming(false) }}
            onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }} />
        ) : (
          <button type="button" className="topbar-title as-button" title="Rename the set" aria-label={`Set name: ${set.name}. Tap to rename`}
            onClick={() => setRenaming(true)}>
            <span className="topbar-main">{set.name}</span>
            <span className="topbar-sub">
              {set.weave ? `Weave of ${set.weave.source_name || 'another set'} · ` : ''}
              {set.weave?.picks && order.length ? 'changes not made yet' : `${focalCount}/${order.length} focal`}
            </span>
          </button>
        )}
        <div className="topbar-side end">
          <button type="button" className="chip" title="Picture size" aria-label={`Picture size ${set.target_width} by ${set.target_height}`}
            onClick={() => setSheet('size')}>
            {set.target_width}×{set.target_height}
          </button>
          <Btn icon="export" label="Save, collage or send to Mac" className="accent" disabled={!order.length}
            onClick={() => setSheet('export')} />
        </div>
      </header>

      <main className="content">
        {!order.length ? (
          <div className="empty">
            <p>{!set.weave ? 'This set has no photos.' : set.weave.picks?.length
              ? `A weave of ${set.weave.source_name || 'another set'} with ${set.weave.picks.length} pick${set.weave.picks.length === 1 ? '' : 's'}, not made yet. Done in the weave makes its pictures and clips here.`
              : `A weave of ${set.weave.source_name || 'another set'}, with no picks yet.`}</p>
            {set.weave ? (
              <button type="button" className="primary" onClick={startWeave}><Icon name="weave" /> Open the weave</button>
            ) : (
              <button type="button" className="primary" onClick={() => pick.current.click()}><Icon name="add" /> Add photos or clips</button>
            )}
          </div>
        ) : tab === 'focal' ? (
          <FocalTab {...props} {...stills} onRemove={remove} onDuplicate={duplicate} />
        ) : tab === 'preview' ? (
          <PreviewTab {...props} {...stills} />
        ) : (
          <ArrangeTab {...props} onAdd={() => pick.current.click()} onPlay={() => setPlaying(true)}
            onWeave={set.weave || order.some((id) => isVideo(items.get(id))) ? startWeave : null} weaveCount={weaves.length}
            onOpen={(id) => { updateSet((st) => ({ ...st, current_id: id })); setTab('focal') }} />
        )}
      </main>

      <nav className="tabbar" aria-label="Views">
        {TABS.map((t) => (
          <button key={t.id} type="button" className={tab === t.id ? 'on' : ''} aria-current={tab === t.id ? 'page' : undefined}
            title={t.title} aria-label={t.title} onClick={() => setTab(t.id)}>
            <Icon name={t.icon} size={22} />
            <span>{t.label}</span>
          </button>
        ))}
      </nav>

      <PhotoInput inputRef={pick} onFiles={addPhotos} showToast={showToast} />
      {stillsFor && (
        <StillsSheet clip={stillsFor.clip} order={order} head={stillsFor.head} onClose={() => setStillsFor(null)}
          onMake={(sections, keep, clipTiming) => runStills(stillsFor.clip, sections, keep, clipTiming)} />
      )}
      {weavePick && (
        <Sheet title={`Weaves of ${set.name}`} onClose={() => setWeavePick(false)}>
          <div className="menu-rel">
            {weaves.map((w) => (
              <button key={w.id} type="button" className="secondary menu-weave" title={`Open the weave ${w.name}`} aria-label={`Open the weave ${w.name}`}
                onClick={() => openWeave(w.id)}><Icon name="weave" /> {w.name}</button>
            ))}
          </div>
          <button type="button" className="primary" title="Start a new weave of this set" aria-label="Start a new weave of this set"
            onClick={newWeave}><Icon name="add" /> New weave</button>
        </Sheet>
      )}
      {sheet === 'size' && <SizeSheet set={set} updateSet={updateSet} onClose={() => setSheet(null)} />}
      {sheet === 'export' && <ExportSheet set={set} items={items} onClose={() => setSheet(null)} showToast={showToast} />}
      {playing && (
        <Player set={set} items={items} start={index}
          onClose={(pos) => { setPlaying(false); if (pos != null) go(pos) }} />
      )}
      {busy && <Progress {...busy} />}
      <Toasts toasts={toasts} />
    </div>
  )
}

/** Previous · position · next, shared by Focal and Preview. */
export function NavRow({ order, index, go, children }) {
  return (
    <div className="navrow">
      <Btn icon="left" label="Previous photo" disabled={index <= 0} onClick={() => go(index - 1)} />
      <div className="navrow-mid">{children}</div>
      <span className="navrow-pos" aria-label={`Photo ${index + 1} of ${order.length}`}>{index + 1}/{order.length}</span>
      <Btn icon="right" label="Next photo" disabled={index >= order.length - 1} onClick={() => go(index + 1)} />
    </div>
  )
}

/** "Right now" for help mode: the set, where you are in it and the picture selected. */
function setNow({ set, order, current, index, focalCount, tab, weaves }) {
  const parts = []
  parts.push(`${set.weave ? `A weave of ${set.weave.source_name || 'another set'}` : `The set "${set.name}"`}: ${order.length} picture${order.length === 1 ? '' : 's'}, ${focalCount} with a focal point, made at ${set.target_width}×${set.target_height}.`)
  if (!set.weave && weaves.length) parts.push(`It has ${weaves.length} weave${weaves.length === 1 ? '' : 's'}: ${weaves.map((w) => w.name).join(', ')}.`)
  const slot = set.arrangement_active
  const method = set.arrangement_methods?.[slot]
  parts.push(`Order: ${slot === 'original' ? 'Original' : `arrangement ${slot}`}${method && method !== 'manual' ? ` (sorted by ${method}${set.arrangement_modified?.[slot] ? ', then changed by hand' : ''})` : ''}${set.arrangement_reversed?.[slot] ? ', reversed' : ''}.`)
  if (current) {
    const clip = isVideo(current)
    const look = current.focal_x == null ? 'no focal point yet' : `focal point at ${Math.round((100 * current.focal_x) / (current.width || 1))}% across, ${Math.round((100 * current.focal_y) / (current.height || 1))}% down`
    const framing = (current.framing || set.default_framing) === 'place' ? 'Place' : 'Fill'
    parts.push(`Selected: ${tab === 'arrange' ? 'picture' : 'photo'} ${index + 1}, ${current.name}${clip ? ` (a clip, frames ${current.in_frame}–${current.out_frame} used)` : ''}; ${look}; ${framing}${current.flip_h || current.flip_v ? ', flipped' : ''}.`)
  }
  return parts.join(' ')
}
