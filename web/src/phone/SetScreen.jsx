// One set: header (back · name · size · export), Focal / Preview / Arrange, tab bar.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Icon } from '../icons.jsx'
import ArrangeTab from './ArrangeTab.jsx'
import ExportSheet from './ExportSheet.jsx'
import FocalTab from './FocalTab.jsx'
import Player from './Player.jsx'
import PreviewTab from './PreviewTab.jsx'
import SizeSheet from './SizeSheet.jsx'
import { hasFocal, importFiles, mediaBitmap, useSet } from './store.js'
import { Btn, Progress, Toast } from './ui.jsx'
import { useToast } from './useToast.js'

const TABS = [
  { id: 'focal', label: 'Focal', icon: 'viewOriginal', title: 'Focal: tap the subject of each photo' },
  { id: 'preview', label: 'Preview', icon: 'viewAligned', title: 'Preview: the aligned picture; drag and pinch to fine-tune' },
  { id: 'arrange', label: 'Arrange', icon: 'slot', title: 'Arrange: order, sort by colour, play' },
]

export default function SetScreen({ setId, onClose }) {
  const s = useSet(setId)
  const { set, items, updateSet, updateItem, addItems, removeItems, flush } = s
  const [tab, setTab] = useState(() => sessionStorage.getItem('fpa-phone-tab') || 'focal')
  const [sheet, setSheet] = useState(null) // 'size' | 'export'
  const [playing, setPlaying] = useState(false)
  const [busy, setBusy] = useState(null)
  const [renaming, setRenaming] = useState(false)
  const [toast, showToast] = useToast()
  const pick = useRef(null)

  useEffect(() => { sessionStorage.setItem('fpa-phone-tab', tab) }, [tab])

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
    if (!files.length) return
    setBusy({ label: 'Adding photos and clips', done: 0, total: files.length })
    const taken = [...items.values()].map((it) => it.name)
    const { added, failed } = await importFiles(setId, files, taken, (done, total) => setBusy({ label: 'Adding photos and clips', done, total }))
    addItems(added)
    setBusy(null)
    showToast(failed.length ? `${failed.length} could not be added: ${failed[0]}` : `Added ${added.length} item${added.length === 1 ? '' : 's'}`)
  }

  const remove = (id) => {
    const it = items.get(id)
    const r = removeItems([id])
    if (!r) return
    showToast(`Removed ${it?.name || 'the photo'}`, { action: { label: 'Undo', run: r.undo }, onGone: r.commit })
  }

  if (!set || !items) return <div className="app"><div className="loading">Opening…</div></div>

  const focalCount = order.filter((id) => hasFocal(items.get(id))).length
  const props = { set, items, order, index, current, go, updateSet, updateItem, showToast }

  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-side">
          <Btn icon="left" label="All sets" onClick={async () => { await flush(); onClose() }} />
        </div>
        {renaming ? (
          <input className="topbar-name" autoFocus defaultValue={set.name} aria-label="Set name"
            onBlur={(e) => { const v = e.target.value.trim(); if (v) updateSet((st) => ({ ...st, name: v })); setRenaming(false) }}
            onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }} />
        ) : (
          <button type="button" className="topbar-title as-button" title="Rename the set" aria-label={`Set name: ${set.name}. Tap to rename`}
            onClick={() => setRenaming(true)}>
            {set.name}
            <span className="topbar-sub">{focalCount}/{order.length} focal</span>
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
            <p>This set has no photos.</p>
            <button type="button" className="primary" onClick={() => pick.current.click()}><Icon name="add" /> Add photos or clips</button>
          </div>
        ) : tab === 'focal' ? (
          <FocalTab {...props} onRemove={remove} />
        ) : tab === 'preview' ? (
          <PreviewTab {...props} />
        ) : (
          <ArrangeTab {...props} onAdd={() => pick.current.click()} onPlay={() => setPlaying(true)}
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

      <input ref={pick} type="file" accept="image/*,video/*" multiple hidden
        onChange={(e) => { const f = [...e.target.files]; e.target.value = ''; addPhotos(f) }} />
      {sheet === 'size' && <SizeSheet set={set} updateSet={updateSet} onClose={() => setSheet(null)} />}
      {sheet === 'export' && <ExportSheet set={set} items={items} onClose={() => setSheet(null)} showToast={showToast} />}
      {playing && (
        <Player set={set} items={items} start={index}
          onClose={(pos) => { setPlaying(false); if (pos != null) go(pos) }} />
      )}
      {busy && <Progress {...busy} />}
      <Toast toast={toast} />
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
