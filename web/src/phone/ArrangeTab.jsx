// Arrange: aligned thumbnails in order. Tap = current photo, double-tap = open it in Focal,
// press and hold then drag = move it. Slots like the desktop (Original never changes).
import { memo, useEffect, useRef, useState } from 'react'
import { Icon } from '../icons.jsx'
import { holdLabel, normalizeHold } from '../hold.js'
import { sortByColor } from '../engine/color.js'
import { isVideo } from '../engine/clip.js'
import { SLOTS, SLOT_LABEL, colorOf, hasFocal, useAlignedThumb, withOrder, withRecalled, withReversed } from './store.js'
import { Btn, Progress } from './ui.jsx'

const HOLD_MS = 350

export default function ArrangeTab({ set, items, order, index, updateSet, updateItem, onAdd, onPlay, onWeave, weaveCount = 0, onOpen, showToast }) {
  const [busy, setBusy] = useState(null)
  const [drag, setDrag] = useState(null) // { id, order }
  const grid = useRef(null)
  const press = useRef(null)
  const lastTap = useRef(null)
  const dragOrder = useRef(null)
  const shown = drag?.order || order
  const active = set.arrangement_active

  // While dragging, the page must not scroll (touch-action cannot change mid-gesture on iOS).
  useEffect(() => {
    const el = grid.current
    if (!el) return undefined
    const stop = (e) => { if (press.current?.dragging) e.preventDefault() }
    el.addEventListener('touchmove', stop, { passive: false })
    return () => el.removeEventListener('touchmove', stop)
  }, [])

  const down = (e, id) => {
    const p = { id, x: e.clientX, y: e.clientY, pointerId: e.pointerId, dragging: false }
    p.timer = setTimeout(() => {
      p.dragging = true
      try { grid.current.setPointerCapture(p.pointerId) } catch { /* gone */ }
      dragOrder.current = [...order]
      setDrag({ id, order: dragOrder.current })
    }, HOLD_MS)
    press.current = p
  }
  const move = (e) => {
    const p = press.current
    if (!p) return
    if (!p.dragging) {
      if (Math.hypot(e.clientX - p.x, e.clientY - p.y) > 10) { clearTimeout(p.timer); press.current = null }
      return
    }
    const cell = document.elementFromPoint(e.clientX, e.clientY)?.closest('[data-id]')
    const over = cell?.dataset.id
    if (!over || over === p.id) return
    const cur = dragOrder.current
    if (!cur) return
    const next = cur.filter((x) => x !== p.id)
    next.splice(cur.indexOf(over), 0, p.id)
    dragOrder.current = next
    setDrag({ id: p.id, order: next })
  }
  const up = (e, id) => {
    const p = press.current
    press.current = null
    if (!p) return
    clearTimeout(p.timer)
    if (p.dragging) {
      const next = dragOrder.current
      dragOrder.current = null
      setDrag(null)
      if (next && next.join() !== order.join()) updateSet((st) => withOrder(st, next))
      return
    }
    if (e.type !== 'pointerup' || !id) return
    const t = e.timeStamp
    if (lastTap.current?.id === id && t - lastTap.current.t < 320) {
      lastTap.current = null
      onOpen(id)
    } else {
      lastTap.current = { id, t }
      updateSet((st) => ({ ...st, current_id: id }))
    }
  }

  const colorSort = async () => {
    setBusy({ label: 'Sorting by colour', done: 0, total: order.length })
    const keys = []
    try {
      for (let i = 0; i < order.length; i += 1) {
        const it = items.get(order[i])
        let c = it.color
        if (!c) {
          c = await colorOf(it)
          updateItem(it.id, { color: c })
        }
        keys.push(c.key)
        setBusy({ label: 'Sorting by colour', done: i + 1, total: order.length })
      }
    } catch (e) {
      setBusy(null)
      showToast(`Not sorted: ${e?.message || e}`)
      return
    }
    const sorted = sortByColor(keys).map((i) => order[i])
    updateSet((st) => withOrder(st, sorted, 'color'))
    setBusy(null)
    showToast('Sorted by colour: white, grey, black, then the rainbow')
  }

  return (
    <div className="tab arrange-tab">
      <div className="toolrow slots" role="tablist" aria-label="Arrangements">
        {SLOTS.map((slot) => {
          const has = !!set.arrangements[slot]
          const method = set.arrangement_methods?.[slot]
          const mod = set.arrangement_modified?.[slot] ? '*' : ''
          return (
            <button key={slot} type="button" role="tab" aria-selected={active === slot} disabled={!has}
              className={`chip slot${active === slot ? ' on' : ''}`}
              title={has ? `${slot === 'original' ? 'Original order' : `Arrangement ${slot}`}${method ? ` (${method}${mod ? ', modified' : ''})` : ''}` : `Arrangement ${slot} is empty`}
              aria-label={has ? `Arrangement ${SLOT_LABEL(slot)}` : `Arrangement ${slot}, empty`}
              onClick={() => updateSet((st) => withRecalled(st, slot))}>
              {method === 'color' && <Icon name="arrangeColor" size={14} />}
              {SLOT_LABEL(slot)}{mod}
            </button>
          )
        })}
      </div>
      <div className="toolrow">
        <Btn icon="arrangeColor" label="Sort by colour (into a new arrangement)" onClick={colorSort} />
        <Btn icon="reverse" label="Reverse the order" pressed={!!set.arrangement_reversed?.[active]}
          onClick={() => updateSet(withReversed)} />
        <span className="toolrow-gap" />
        {onWeave && (() => {
          const label = set.weave ? 'Weave: change the picks'
            : weaveCount ? `Weave: open one of this set's ${weaveCount} weave${weaveCount === 1 ? '' : 's'}, or start a new one`
              : 'Weave: pick frames and runs from the clips into a new set'
          return (
            <button type="button" className="secondary weave-btn" title={label} aria-label={label} onClick={onWeave}>
              <Icon name="weave" size={18} /> Weave{weaveCount ? ` · ${weaveCount}` : ''}
            </button>
          )
        })()}
        <Btn icon="add" label="Add photos" onClick={onAdd} />
        <Btn icon="playSequence" label="Play the sequence" className="accent" onClick={onPlay} />
      </div>
      <div ref={grid} className={`grid${drag ? ' dragging' : ''}`} onPointerMove={move}
        onPointerUp={(e) => up(e, null)} onPointerCancel={(e) => up(e, null)}>
        {shown.map((id, i) => (
          <Cell key={id} item={items.get(id)} set={set} n={i + 1} current={i === index && !drag} lifted={drag?.id === id}
            onPointerDown={(e) => down(e, id)} onPointerUp={(e) => { e.stopPropagation(); up(e, id) }} />
        ))}
      </div>
      <p className="hint">Tap to choose · double-tap to open · press and hold, then drag to move</p>
      {busy && <Progress {...busy} />}
    </div>
  )
}

const Cell = memo(function Cell({ item, set, n, current, lifted, onPointerDown, onPointerUp }) {
  const url = useAlignedThumb(item, set, 240)
  return (
    <div data-id={item.id} role="button" tabIndex={0}
      className={`cell${current ? ' current' : ''}${lifted ? ' lifted' : ''}`}
      style={{ aspectRatio: `${set.target_width} / ${set.target_height}` }}
      aria-label={`Photo ${n}${hasFocal(item) ? '' : ', no focal point yet'}`}
      onPointerDown={onPointerDown} onPointerUp={onPointerUp} onContextMenu={(e) => e.preventDefault()}>
      {url && <img src={url} alt="" draggable={false} />}
      <span className="cell-n">{n}</span>
      {isVideo(item) && <span className="cell-video" aria-hidden="true">▶</span>}
      {normalizeHold(item.hold_frames) && <span className="cell-hold" title={`Own length ${holdLabel(item.hold_frames)}`}>{item.hold_frames}f</span>}
      {!hasFocal(item) && <span className="dot unset" />}
    </div>
  )
})
