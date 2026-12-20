// Weave (phone, landscape): picks from several clips and photos in one order, like comping
// takes. Library (clips · singles) → one clip as a zoomable filmstrip with a playhead → paint
// a selection (or leave the playhead on a frame) and Take → Result row (press and hold, then
// drag to move; drag the amber edge to paint more frames or hold longer). After a Take the
// playhead sits just past it, so the next selection starts there. Done turns the picks into
// the weave set's items.
import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import * as db from '../engine/db.js'
import { isVideo, itemAt, rangeOf } from '../engine/clip.js'
import { drawFramed } from '../engine/render.js'
import { HOLD_FPS, PACE_EVENT, holdLabel, normalizeHold, readPace } from '../hold.js'
import {
  SPLIT_EVERY_MAX, TICK_PX, insertIndex, isClipPick, pickItem, pickKind, pickTicks, picksFromItems, pxPerFrame,
  runSeconds, splitRun, stepHold, tileWidth, weaveSummary,
} from '../engine/weave.js'
import { playClip } from './clipHooks.js'
import Player from './Player.jsx'
import { holdBitmap, makeWeave, useThumbUrl } from './store.js'
import { Btn, Progress, Segmented } from './ui.jsx'
import { Icon } from '../icons.jsx'
import { READ_SIDE, drawCover, useLatestFrame, useTile } from './weaveTiles.js'

const LANE_COLORS = ['#4da3ff', '#6fcf6f', '#b39ddb', '#4dd0e1', '#f48fb1', '#ffb74d', '#e57373', '#aed581']
const ZOOMS = [1, 2, 4, 8, 16, 32, 64, 128]
const STRIP_TILE = 32
const HOLD_MS = 350
const HEAD_GRAB = 16
const SLIP_GRAB = 14
const paceFramesOf = (pace) => Math.max(1, Math.round((pace.ms * HOLD_FPS) / 1000))

function tc(seconds) {
  const s = Math.max(0, seconds)
  return `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, '0')}`
}
const timeOf = (clip, f) => clip?.frame_times?.[f] ?? f / (clip?.fps || 30)

/** Landscape? (the Weave screen asks for it; the full-screen preview works either way) */
function useLandscape() {
  const q = '(orientation: landscape)'
  const [on, setOn] = useState(() => window.matchMedia(q).matches)
  useEffect(() => {
    const m = window.matchMedia(q)
    const fn = () => setOn(m.matches)
    m.addEventListener('change', fn)
    return () => m.removeEventListener('change', fn)
  }, [])
  return on
}

/** Size of an element (ResizeObserver). */
function useSize(ref) {
  const [size, setSize] = useState({ w: 0, h: 0 })
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return undefined
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }))
    ro.observe(el)
    setSize({ w: el.clientWidth, h: el.clientHeight })
    return () => ro.disconnect()
  }, [ref])
  return size
}

/** The set a weave picks from: its clips and photos (or, when it was deleted, the weave's own copies). */
function useSource(sourceId, items) {
  const [src, setSrc] = useState(null)
  useEffect(() => {
    let alive = true
    Promise.all([db.getSet(sourceId), db.listItems(sourceId)]).then(([set, list]) => {
      if (!alive) return
      const map = new Map(list.filter((it) => !it.weave_master).map((it) => [it.id, it]))
      const ids = (set?.order || []).filter((id) => map.has(id))
      for (const id of map.keys()) if (!ids.includes(id)) ids.push(id)
      setSrc({ set, map, ids })
    }).catch(() => alive && setSrc({ set: null, map: new Map(), ids: [] }))
    return () => { alive = false }
  }, [sourceId])
  // The weave's own copies stand in for a source that is gone: masters for clips, singles for photos.
  const fallback = useMemo(() => {
    const m = new Map()
    for (const it of items.values()) {
      const s = it.weave?.src
      if (!s) continue
      if (it.weave_master || (!m.has(s) && it.weave.kind === 'single')) m.set(s, it)
    }
    return m
  }, [items])
  const sources = useCallback((id) => (id && (src?.map.get(id) || fallback.get(id))) || null, [src, fallback])
  const library = useMemo(() => {
    if (!src) return { clips: [], photos: [] }
    const entries = src.ids.map((id) => ({ id, item: src.map.get(id) }))
    for (const [id, item] of fallback) if (!src.map.has(id)) entries.push({ id, item })
    return { clips: entries.filter((e) => isVideo(e.item)), photos: entries.filter((e) => !isVideo(e.item)) }
  }, [src, fallback])
  return { loaded: !!src, source: src?.set || null, sources, library }
}

export default function WeaveScreen({ set, items, updateSet, applyWeave, onClose, showToast }) {
  const landscape = useLandscape()
  const { loaded, source, sources, library } = useSource(set.weave.source, items)
  const [picks, setPicks] = useState(() => set.weave.picks || picksFromItems(set.arrangements.original || [], items))
  const [sel, setSel] = useState(() => (picks.length ? picks.length - 1 : -1))
  const [opts, setOpts] = useState(() => ({
    place: set.weave.place || 'after', sizes: set.weave.sizes || 'even', every: set.weave.every || 6, timing: set.weave.timing || 'pace',
  }))
  const [lib, setLib] = useState('clips')
  const [active, setActive] = useState(null)
  const [heads, setHeads] = useState({})
  const [view, setView] = useState(null) // a pick id shown in the preview instead of the open clip
  const [mode, setMode] = useState('scrub')
  const [zoom, setZoom] = useState(0)
  const [play, setPlay] = useState(null) // {kind: 'clip' | 'loop', frame, bmp, item}
  const [paint, setPaint] = useState(null) // {from, to} while painting a run on the strip
  const [range, setRange] = useState(null) // {src, a, b}: the painted selection, waiting for Take
  const [reveal, setReveal] = useState(null) // {id}: scroll Result so this pick sits under Take
  const [slipId, setSlipId] = useState(null) // a pick tapped in Result: its box on the lane slips and trims
  const takeRef = useRef(null)
  const [full, setFull] = useState(false)
  const [busy, setBusy] = useState(null)
  const [pace, setPace] = useState(readPace)
  const stopPlay = useRef(null)
  const paceFrames = paceFramesOf(pace)

  useEffect(() => {
    const fn = () => setPace(readPace())
    window.addEventListener(PACE_EVENT, fn)
    return () => window.removeEventListener(PACE_EVENT, fn)
  }, [])

  // Picks and options are kept in the set as they change, so a weave left half-made comes back.
  const first = useRef(true)
  useEffect(() => {
    if (first.current) { first.current = false; return }
    updateSet((st) => ({ ...st, weave: { ...st.weave, picks, ...opts } }))
  }, [picks, opts, updateSet])

  // The first clip opens by itself.
  const clipEntries = library.clips
  useEffect(() => {
    if (!active && clipEntries.length) setActive(clipEntries[0].id)
  }, [active, clipEntries])

  const colorOf = useCallback((srcId) => {
    const i = clipEntries.findIndex((e) => e.id === srcId)
    return i < 0 ? 'var(--dim)' : LANE_COLORS[i % LANE_COLORS.length]
  }, [clipEntries])

  const vitems = useMemo(() => picks.map((p) => pickItem(p, sources(p.src), items.get(p.id), db.fileKey)), [picks, sources, items])
  const clip = active ? sources(active) : null
  const n = clip ? Math.max(1, clip.frame_count || 1) : 1
  const ph = clip ? Math.max(0, Math.min(n - 1, heads[active] ?? rangeOf(clip).work)) : 0
  const setHead = useCallback((id, f) => setHeads((h) => ({ ...h, [id]: f })), [])
  const shownRange = range && range.src === active ? range : null
  const openItem = useMemo(() => (clip ? { ...clip, in_frame: 0, out_frame: n - 1, work_frame: 0 } : null), [clip, n])

  const halt = useCallback(async () => {
    const s = stopPlay.current
    stopPlay.current = null
    if (!s) return null
    const last = await s()
    setPlay((p) => { p?.bmp?.close?.(); return null })
    return last
  }, [])
  useEffect(() => () => { stopPlay.current?.() }, [])

  // ------------------------------------------------------------------ editing picks
  const addPick = (p) => {
    const at = insertIndex(picks.length, sel, opts.place)
    setPicks((ps) => [...ps.slice(0, at), p, ...ps.slice(at)])
    setSel(at)
    setReveal({ id: p.id })
    setSlipId(null)
  }
  // Take: the painted selection as a run, else the frame under the playhead. Then the playhead
  // sits on the frame after it, wherever it was, so the next selection carries on from there.
  const take = () => {
    if (!clip) return
    halt()
    const a = shownRange ? shownRange.a : ph
    const b = shownRange ? shownRange.b : ph
    addPick({ id: db.newId(), kind: b > a ? 'run' : 'still', src: active, a, b, hold: null })
    setRange(null)
    setView(null)
    setHead(active, Math.min(n - 1, b + 1))
  }
  // Painting chooses frames; Take adds them. A tap clears the choice and moves the playhead.
  const painted = (a, b) => {
    const lo = Math.min(a, b)
    const hi = Math.max(a, b)
    setRange(hi > lo ? { src: active, a: lo, b: hi } : null)
    setView(null)
  }
  const addSingle = (entry) => {
    halt()
    const p = { id: db.newId(), kind: 'single', src: entry.id, a: 0, b: 0, hold: null }
    addPick(p)
    setView(p.id)
  }
  const select = (i) => {
    halt()
    setSel(i)
    const p = picks[i]
    if (!p) return
    setSlipId(isClipPick(p) ? p.id : null)
    if (isClipPick(p)) {
      setActive(p.src)
      setHead(p.src, p.a)
      setView(null)
      setLib('clips')
    } else {
      setView(p.id)
    }
  }
  const patchPick = (i, patch) => setPicks((ps) => ps.map((p, j) => (j === i ? { ...p, ...patch } : p)))
  const movePick = (from, to) => {
    if (from === to) return
    setPicks((ps) => {
      const next = [...ps]
      const [it] = next.splice(from, 1)
      next.splice(to, 0, it)
      return next
    })
    setSel(to)
  }
  const sp = picks[sel] || null
  const spItem = vitems[sel] || null
  const spSrc = sp ? sources(sp.src) : null
  const spKind = sp ? pickKind(sp) : null
  const isRun = spKind === 'run'
  const clipPick = sp && isClipPick(sp)

  const remove = () => {
    if (!sp) return
    halt()
    const before = picks
    const beforeSel = sel
    setPicks((ps) => ps.filter((_, j) => j !== sel))
    setSel((s) => Math.min(s, picks.length - 2))
    setView(null)
    showToast('Pick deleted', { action: { label: 'Undo', run: () => { setPicks(before); setSel(beforeSel) } } })
  }
  const stepLength = (d) => {
    if (!sp) return
    if (clipPick && spSrc) {
      const last = Math.max(0, (spSrc.frame_count || 1) - 1)
      const b = Math.max(sp.a, Math.min(last, sp.b + d))
      patchPick(sel, { kind: b > sp.a ? 'run' : 'still', b })
      setHead(sp.src, b)
    } else {
      patchPick(sel, { hold: stepHold(sp.hold, d, paceFrames) })
    }
  }
  const resetHold = () => sp && !clipPick && patchPick(sel, { hold: null })
  const splitCount = isRun ? Math.floor((sp.b - sp.a) / opts.every) + 1 : 0
  const split = () => {
    if (!isRun) return
    halt()
    const parts = splitRun(sp, spSrc, opts.every, opts.timing === 'clip', db.newId)
    setPicks((ps) => [...ps.slice(0, sel), ...parts, ...ps.slice(sel + 1)])
    showToast(`Split into ${parts.length} stills${opts.timing === 'clip' ? ' keeping the clip’s timing' : ' at the player’s pace'}`, {
      action: { label: 'Undo', run: () => setPicks(picks) },
    })
  }
  const find = () => {
    if (!sp) return
    if (clipPick) { setLib('clips'); setActive(sp.src); setHead(sp.src, sp.a); setView(null) } else { setLib('singles'); setView(sp.id) }
  }

  // ------------------------------------------------------------------ playing
  const playOn = (item, from, kind) => {
    stopPlay.current = playClip(item, from, (frame, bmp) => {
      setPlay((old) => {
        if (old?.bmp && old.bmp !== bmp) old.bmp.close?.()
        return { kind, frame, bmp, item }
      })
      if (kind === 'clip') setHead(item.weave_src || active, frame)
    }, READ_SIDE)
    setPlay({ kind, frame: from, bmp: null, item })
  }
  const toggleClip = async () => {
    if (play?.kind === 'clip') {
      const last = await halt()
      if (last != null && clip) setHead(active, last)
      return
    }
    await halt()
    if (!openItem) return
    setView(null)
    playOn({ ...openItem, weave_src: active }, ph, 'clip')
  }
  const loopRun = async () => {
    if (!sp) return
    if (play?.kind === 'loop') { await halt(); return }
    await halt()
    if (isRun && spItem) { setActive(sp.src); setView(null); playOn(spItem, sp.a, 'loop') } else setFull(true)
  }

  // ------------------------------------------------------------------ done
  const done = async () => {
    await halt()
    const cancel = { on: false }
    setBusy({ label: 'Making the weave', done: 0, total: 0, onCancel: () => { cancel.on = true } })
    try {
      const out = await makeWeave(set, picks, items, sources, (d, t) => setBusy((b) => (b ? { ...b, done: d, total: t } : b)), cancel)
      applyWeave(out)
      setBusy(null)
      onClose(true)
    } catch (e) {
      setBusy(null)
      showToast(e.message === 'Cancelled' ? 'Stopped; the weave is as it was' : `The weave was not made: ${e.message}`)
    }
  }

  // ------------------------------------------------------------------ preview
  const shownPick = view ? picks.findIndex((p) => p.id === view) : -1
  const previewItem = play ? play.item : (shownPick >= 0 ? vitems[shownPick] : openItem)
  const previewFrame = play ? play.frame : (shownPick >= 0 ? rangeOf(vitems[shownPick]).work : ph)
  const previewTitle = play
    ? `${play.item.name} · frame ${play.frame}`
    : shownPick >= 0 ? (vitems[shownPick]?.name || '') : clip ? `${clip.name} · frame ${ph}` : 'Pick a clip'
  const previewTag = paint ? `${Math.abs(paint.to - paint.from) + 1} frames`
    : shownRange && shownPick < 0 && !play ? `${shownRange.b - shownRange.a + 1} frames chosen`
      : clip && shownPick < 0 ? tc(timeOf(clip, ph)) : ''
  const takeLabel = shownRange ? `Take frames ${shownRange.a}–${shownRange.b} as a run` : 'Take the frame under the playhead'

  const fullSet = useMemo(() => ({ ...set, order: vitems.filter(Boolean).map((v) => v.id) }), [set, vitems])
  const fullItems = useMemo(() => new Map(vitems.filter(Boolean).map((v) => [v.id, v])), [vitems])

  if (full) {
    return (
      <Player set={fullSet} items={fullItems} start={Math.max(0, sel)} title="Play the weave"
        onClose={(pos) => { setFull(false); setPace(readPace()); if (pos != null && picks[pos]) select(pos) }} />
    )
  }

  const summary = loaded ? weaveSummary(picks, sources, paceFrames) : '…'
  const leaveLabel = 'Leave the weave: your picks are kept, and Weave brings you back'
  const leave = async () => { await halt(); onClose(false) }
  const header = (
    <header className="wv-head">
      <Btn icon="left" label={leaveLabel} onClick={leave} />
      <h1 className="wv-title">
        <span className="wv-name">Weave of {source?.name || set.weave.source_name || 'a deleted set'}</span>
        <span className="wv-sub">{summary}</span>
      </h1>
      <Btn icon="fullScreen" label="Play the weave full screen (turn the phone to match the picture)" disabled={!picks.length}
        onClick={async () => { await halt(); setFull(true) }} />
      <button type="button" className="primary wv-done" title="Make the weave's pictures and clips, then go back to the set"
        aria-label="Done: make the weave's pictures and clips, then go back to the set" onClick={done}>
        <Icon name="done" size={20} /> Done
      </button>
    </header>
  )

  if (!landscape) {
    return (
      <div className="weave portrait">
        {header}
        <div className="wv-rotate">
          <Icon name="rotate" size={48} />
          <p>Turn the phone sideways to weave.</p>
          <p className="hint">Full screen plays the weave upright too, so a portrait picture fills the screen.</p>
          <button type="button" className="secondary" title={leaveLabel} aria-label={leaveLabel} onClick={leave}>
            <Icon name="left" size={20} /> Leave the weave
          </button>
        </div>
        {busy && <Progress {...busy} />}
      </div>
    )
  }

  return (
    <div className="weave">
      {header}
      <div className="wv-body">
        <Library lib={lib} setLib={setLib} library={library} active={view ? null : active} colorOf={colorOf} picks={picks} loaded={loaded}
          source={source} place={opts.place}
          onOpen={(id) => { halt(); setActive(id); setView(null); setZoom(0); setSlipId(null) }} onSingle={addSingle} />
        <div className="wv-mid">
          <Preview item={previewItem} frame={previewFrame} set={set} play={play} title={previewTitle} tag={previewTag} />
        </div>
        <PickPanel sp={sp} sel={sel} kind={spKind} src={spSrc} color={sp && isClipPick(sp) ? colorOf(sp.src) : 'var(--dim)'}
          paceFrames={paceFrames} opts={opts} setOpts={setOpts} splitCount={splitCount} looping={play?.kind === 'loop'}
          onLoop={loopRun} onFind={find} onRemove={remove} onStep={stepLength} onResetHold={resetHold} onSplit={split} />
      </div>
      <Lane clip={clip} clipId={active} color={colorOf(active)} n={n} ph={ph} setPh={(f) => { if (play?.kind === 'clip') halt(); setView(null); setHead(active, f) }}
        mode={mode} zoom={zoom} setZoom={setZoom} picks={picks} sel={sel} paint={paint} setPaint={setPaint} onPainted={painted}
        range={shownRange} slipPick={sp && sp.id === slipId && sp.src === active && isClipPick(sp) ? sp : null}
        onSlip={(patch, show) => { patchPick(sel, patch); setHead(active, show); setView(null) }}
        tools={(
          <>
            <Segmented label="Dragging on the clip" value={mode} onChange={setMode} options={[
              { value: 'scrub', icon: 'scrub', title: 'Drag on the clip moves the playhead' },
              { value: 'paint', icon: 'paint', title: 'Drag on the clip chooses frames for a run; Take adds them' }]} />
            <Btn icon={play?.kind === 'clip' ? 'pause' : 'play'} label={play?.kind === 'clip' ? 'Pause the clip' : 'Play the clip from the playhead'}
              pressed={play?.kind === 'clip'} disabled={!clip} onClick={toggleClip} />
          </>
        )}
        take={(
          <button ref={takeRef} type="button" className="primary wv-take" disabled={!clip} title={takeLabel} aria-label={takeLabel} onClick={take}>
            <Icon name="take" size={20} /><span className="wv-mono">{shownRange ? `${shownRange.b - shownRange.a + 1}f` : 'Take'}</span>
          </button>
        )} />
      <ResultRow picks={picks} vitems={vitems} sources={sources} sel={sel} sizes={opts.sizes} paceFrames={paceFrames} colorOf={colorOf}
        set={set} place={opts.place} setOpts={setOpts} onSelect={select} onMove={movePick} reveal={reveal} anchor={takeRef}
        onStretch={(i, patch) => {
          patchPick(i, patch)
          const p = picks[i]
          if (p && isClipPick(p) && patch.b != null) { setActive(p.src); setHead(p.src, patch.b); setView(null) } else if (p) setView(p.id)
        }} />
      {busy && <Progress {...busy} />}
    </div>
  )
}

// ------------------------------------------------------------------ library

function Library({ lib, setLib, library, active, colorOf, picks, loaded, source, place, onOpen, onSingle }) {
  const used = (id) => picks.filter((p) => p.src === id).length
  return (
    <div className="wv-lib">
      <div className="segmented wv-libtabs" role="tablist" aria-label="Library">
        {[['clips', `Clips ${library.clips.length}`], ['singles', `Photos ${library.photos.length}`]].map(([id, label]) => (
          <button key={id} type="button" role="tab" aria-selected={lib === id} className={lib === id ? 'on' : ''}
            title={id === 'clips' ? 'The clips you can pick frames from' : 'Photos to put in between'} onClick={() => setLib(id)}>
            <span>{label}</span>
          </button>
        ))}
      </div>
      <div className="wv-libscroll">
        {!loaded && <p className="hint">Loading…</p>}
        {loaded && !source && <p className="hint">The set this weave came from was deleted; its clips stay here.</p>}
        {lib === 'clips' ? (
          library.clips.length ? library.clips.map((e) => (
            <ClipRow key={e.id} entry={e} on={e.id === active} color={colorOf(e.id)} used={used(e.id)} onOpen={() => onOpen(e.id)} />
          )) : loaded && <p className="hint">No clips in this set.</p>
        ) : (
          <div className="wv-singles">
            {library.photos.length ? library.photos.map((e) => (
              <SingleCell key={e.id} entry={e} place={place} onAdd={() => onSingle(e)} />
            )) : loaded && <p className="hint">No photos in this set.</p>}
          </div>
        )}
      </div>
    </div>
  )
}

const ClipRow = memo(function ClipRow({ entry, on, color, used, onOpen }) {
  const url = useThumbUrl(entry.item.weave_master ? entry.item.id : entry.id)
  const c = entry.item
  const secs = c.duration_ms ? c.duration_ms / 1000 : (c.frame_count || 0) / (c.fps || 30)
  const label = `Open ${c.name} (${tc(secs)}, ${used} pick${used === 1 ? '' : 's'})`
  return (
    <button type="button" className={`wv-cliprow${on ? ' on' : ''}`} title={label} aria-label={label} onClick={onOpen}>
      <span className="wv-clipthumb" style={{ borderLeftColor: color }}>{url && <img src={url} alt="" />}</span>
      <span className="wv-cliptext">
        <span className="wv-clipname">{c.name}</span>
        <span className="wv-mono">{tc(secs)} · {used}</span>
      </span>
    </button>
  )
})

const SingleCell = memo(function SingleCell({ entry, place, onAdd }) {
  const url = useThumbUrl(entry.item.weave ? entry.item.id : entry.id)
  const label = `Put ${entry.item.name} ${place} the selected pick`
  return (
    <button type="button" className="wv-single" title={label} aria-label={label} onClick={onAdd}>
      {url && <img src={url} alt="" />}
    </button>
  )
})

// ------------------------------------------------------------------ preview

function Preview({ item, frame, set, play, title, tag }) {
  const box = useRef(null)
  const canvas = useRef(null)
  const { w: bw, h: bh } = useSize(box)
  const loaded = useLatestFrame(play ? null : item, frame)
  const aspect = set.target_width / set.target_height
  const w = Math.max(1, Math.floor(Math.min(bw, bh * aspect)))
  const h = Math.max(1, Math.floor(w / aspect))
  const src = play?.bmp ? { bmp: play.bmp, item: play.item, frame: play.frame } : loaded
  useEffect(() => {
    const c = canvas.current
    if (!c || !src?.bmp?.width) return undefined
    const release = holdBitmap(src.bmp)
    const dpr = Math.min(3, window.devicePixelRatio || 1)
    c.width = Math.round(w * dpr)
    c.height = Math.round(h * dpr)
    // The current item's look (its focal may have changed) when the frame is the same file.
    const look = item && db.fileKey(item) === db.fileKey(src.item) ? item : src.item
    drawFramed(c.getContext('2d'), src.bmp, isVideo(look) ? itemAt(look, src.frame) : look, set, set.target_width, set.target_height, c.width, c.height)
    release()
    return undefined
  }, [src, w, h, item, set])
  return (
    <div className="wv-preview" ref={box} role="img" aria-label={`Preview: ${title}`}>
      <canvas ref={canvas} className="checker" style={{ width: w, height: h }} />
      {tag && <span className="wv-tag">{tag}</span>}
      <span className="wv-caption">{title}</span>
    </div>
  )
}

// ------------------------------------------------------------------ selected pick

function PickPanel({ sp, sel, kind, src, color, paceFrames, opts, setOpts, splitCount, looping, onLoop, onFind, onRemove, onStep, onResetHold, onSplit }) {
  if (!sp) {
    return (
      <div className="wv-panel empty">
        <p className="hint">Paint frames on the clip (or leave the playhead on one), then Take. Tap a photo to add it. Tap a pick in the row below to change it.</p>
      </div>
    )
  }
  const clipPick = kind === 'still' || kind === 'run'
  const isRun = kind === 'run'
  const hold = normalizeHold(sp.hold)
  const name = src?.name || 'missing'
  const detail = isRun
    ? `frames ${sp.a}–${sp.b} · ${runSeconds(src, sp.a, sp.b).toFixed(2)} s at the clip's speed`
    : clipPick ? `frame ${sp.a} · ${tc(timeOf(src, sp.a))} · ${hold ? `holds ${holdLabel(hold)}` : 'holds the pace'}`
      : hold ? `holds ${holdLabel(hold)}` : `holds the pace (${paceFrames}f)`
  const lenText = clipPick ? `${sp.b - sp.a + 1} frame${sp.b > sp.a ? 's' : ''}` : hold ? `${hold}f` : 'pace'
  const loopLabel = isRun ? (looping ? 'Stop the loop' : 'Loop this run in the preview') : 'Play the weave full screen from here'
  const findLabel = clipPick ? 'Show this pick in its clip' : 'Show this photo'
  const splitLabel = `Split this run into ${splitCount} stills, one every ${opts.every} frames`
  const every = (d) => setOpts((o) => ({ ...o, every: Math.max(1, Math.min(SPLIT_EVERY_MAX, o.every + d)) }))
  return (
    <div className="wv-panel">
      <div className="wv-pickhead">
        <div className="wv-pickname">
          <div className="wv-picktitle"><span className="wv-swatch" style={{ background: color }} aria-hidden="true" />{sel + 1} · {name}</div>
          <div className="wv-mono wv-pickdetail">{detail}</div>
        </div>
        <Btn icon={isRun ? (looping ? 'pause' : 'play') : 'fullScreen'} label={loopLabel} pressed={isRun && looping} onClick={onLoop} />
        <Btn icon="find" label={findLabel} onClick={onFind} />
        <Btn icon="trash" label="Delete this pick" className="danger-quiet" onClick={onRemove} />
      </div>
      <div className="wv-row">
        <span className="wv-label">{clipPick ? 'Length' : 'Hold'}</span>
        <div className="wv-stepper" role="group" aria-label={clipPick ? 'Length in frames' : 'How long it holds'}>
          <button type="button" title={clipPick ? 'One frame shorter' : 'Hold shorter'} aria-label={clipPick ? 'One frame shorter' : 'Hold shorter'} onClick={() => onStep(-1)}>−</button>
          {clipPick ? <span className="wv-mono">{lenText}</span> : (
            <button type="button" className="wv-mono wv-value" title="Back to the player's pace" aria-label={`Hold ${lenText}. Tap for the player's pace`} onClick={onResetHold}>{lenText}</button>
          )}
          <button type="button" title={clipPick ? 'One frame longer' : 'Hold longer'} aria-label={clipPick ? 'One frame longer' : 'Hold longer'} onClick={() => onStep(1)}>+</button>
        </div>
      </div>
      {isRun ? (
        <>
        <div className="wv-row">
          <span className="wv-label">Stills apart</span>
          <div className="wv-stepper small" role="group" aria-label="Frames between the stills">
            <button type="button" title="Fewer frames between the stills" aria-label="Fewer frames between the stills" onClick={() => every(-1)}>−</button>
            <span className="wv-mono">{opts.every}f</span>
            <button type="button" title="More frames between the stills" aria-label="More frames between the stills" onClick={() => every(1)}>+</button>
          </div>
          <Segmented label="How long the stills hold" value={opts.timing} onChange={(v) => setOpts((o) => ({ ...o, timing: v }))} options={[
            { value: 'pace', icon: 'hold', title: 'The stills hold for the player’s pace' },
            { value: 'clip', icon: 'clipTiming', title: 'The stills keep the clip’s timing: each lasts until the next' }]} />
        </div>
        <button type="button" className="secondary wv-split" title={splitLabel} aria-label={splitLabel} onClick={onSplit}>
          <Icon name="split" size={18} />Split into {splitCount} stills
        </button>
        </>
      ) : (
        <p className="hint wv-pickhint">{clipPick ? 'Drag the amber edge in the row below to paint more frames in at the clip’s speed.' : 'Drag the amber edge in the row below to hold it longer.'}</p>
      )}
    </div>
  )
}

// ------------------------------------------------------------------ the open clip

function Lane({ clip, clipId, color, n, ph, setPh, mode, zoom, setZoom, picks, sel, paint, setPaint, onPainted, range, slipPick, onSlip, tools, take }) {
  const box = useRef(null)
  const { w: W } = useSize(box)
  const z = ZOOMS[zoom]
  const ppf = W > 0 ? (W / n) * z : 1
  const maxZoom = Math.max(0, ZOOMS.findIndex((v) => (W / n) * v >= 48))
  const zoomTop = maxZoom > 0 ? maxZoom : ZOOMS.length - 1
  const [off, setOff] = useState(0)
  const drag = useRef(null)
  const edge = useRef(null)
  const offNow = z === 1 ? 0 : off

  // Keep the playhead on screen when it moves by itself (play, Take, picking in Result).
  useEffect(() => {
    if (z === 1 || drag.current || !W) return
    const x = ph * ppf - off
    if (x < 16 || x > W - 16) setOff(ph * ppf - W / 2)
  }, [ph, ppf, W, z, off])
  // A new clip or zoom: the playhead in the middle.
  useEffect(() => { if (W) setOff(z === 1 ? 0 : ph * ppf - W / 2) }, [clipId, zoom, W]) // eslint-disable-line react-hooks/exhaustive-deps

  const slipZone = (x) => {
    const x1 = slipPick.a * ppf - offNow
    const x2 = (slipPick.b + 1) * ppf - offNow
    if (x < x1 - SLIP_GRAB || x > x2 + SLIP_GRAB) return null
    if (slipPick.b === slipPick.a) return 'slip'
    const inner = Math.min(10, (x2 - x1) / 4)
    if (x <= x1 + inner) return 'trimA'
    if (x >= x2 - inner) return 'trimB'
    return 'slip'
  }
  const frameAtX = (x, o = offNow) => Math.max(0, Math.min(n - 1, Math.round((x + o) / ppf)))
  const localX = (e) => e.clientX - box.current.getBoundingClientRect().left

  const stopEdge = () => { if (edge.current) { cancelAnimationFrame(edge.current); edge.current = null } }
  const runEdge = () => {
    stopEdge()
    const step = () => {
      const d = drag.current
      if (!d || d.mode !== 'paint') return
      const speed = d.x < 32 ? -(32 - d.x) / 2 : d.x > W - 32 ? (d.x - (W - 32)) / 2 : 0
      if (!speed || z === 1) { edge.current = null; return }
      d.off = Math.max(-W / 2, Math.min(n * ppf - W / 2, d.off + speed))
      setOff(d.off)
      const f = frameAtX(d.x, d.off)
      setPaint({ from: d.from, to: f })
      setPh(f)
      edge.current = requestAnimationFrame(step)
    }
    edge.current = requestAnimationFrame(step)
  }

  const down = (e) => {
    if (!clip) return
    try { e.currentTarget.setPointerCapture(e.pointerId) } catch { /* gone */ }
    const x = localX(e)
    // The selected pick's box: drag it to slip (same length, other frames), its ends to trim.
    const slip = slipPick && slipZone(x)
    // On the playhead (a finger's width either side): drag the playhead itself, in either mode.
    const onHead = !slip && Math.abs(x - (ph * ppf - offNow)) <= HEAD_GRAB
    const d = { mode: slip || (onHead ? 'head' : mode), x, x0: x, t0: e.timeStamp, ph0: ph, off: offNow, phx: ph * ppf - offNow, moved: false,
      a0: slipPick?.a, b0: slipPick?.b }
    drag.current = d
    if (slip) {
      // waits for the finger to move
    } else if (d.mode === 'head') {
      // stays where it is until the finger moves
    } else if (mode === 'paint') {
      const f = frameAtX(x)
      d.from = f
      setPaint({ from: f, to: f })
      setPh(f)
    } else if (z === 1) {
      setPh(frameAtX(x))
    }
  }
  const move = (e) => {
    const d = drag.current
    if (!d) return
    d.x = localX(e)
    const dx = d.x - d.x0
    if (Math.abs(dx) > 4) d.moved = true
    if (d.mode === 'slip' || d.mode === 'trimA' || d.mode === 'trimB') {
      const df = Math.round(dx / ppf)
      const { a0, b0 } = d
      let a = a0
      let b = b0
      if (d.mode === 'slip') { a = Math.max(0, Math.min(n - 1 - (b0 - a0), a0 + df)); b = a + (b0 - a0) }
      else if (d.mode === 'trimA') a = Math.max(0, Math.min(b0, a0 + df))
      else b = Math.max(a0, Math.min(n - 1, b0 + df))
      if (a !== d.a || b !== d.b) {
        d.a = a
        d.b = b
        onSlip({ a, b, kind: b > a ? 'run' : 'still' }, d.mode === 'trimB' ? b : a)
      }
    } else if (d.mode === 'head') {
      setPh(frameAtX(d.x, d.off))
    } else if (d.mode === 'paint') {
      const f = frameAtX(d.x, d.off)
      setPaint({ from: d.from, to: f })
      setPh(f)
      if (!edge.current && (d.x < 32 || d.x > W - 32)) runEdge()
    } else if (z === 1) {
      setPh(frameAtX(d.x))
    } else {
      // Zoomed in: the film moves under the playhead.
      const f = Math.max(0, Math.min(n - 1, Math.round(d.ph0 - dx / ppf)))
      d.off = f * ppf - d.phx
      setOff(d.off)
      setPh(f)
    }
  }
  const up = (e) => {
    const d = drag.current
    drag.current = null
    stopEdge()
    if (!d) return
    if (d.mode === 'paint') {
      const f = e.type === 'pointercancel' ? null : frameAtX(d.x, d.off)
      setPaint(null)
      if (f != null) onPainted(d.from, f)
      return
    }
    if (d.mode === 'head' || d.mode === 'slip' || d.mode === 'trimA' || d.mode === 'trimB') return
    if (z > 1 && !d.moved && e.timeStamp - d.t0 < 300) setPh(frameAtX(d.x))
  }

  // Tiles on screen only.
  const tiles = []
  if (clip && W) {
    const firstTile = Math.max(0, Math.floor(offNow / STRIP_TILE))
    const lastTile = Math.min(Math.ceil((n * ppf) / STRIP_TILE), Math.ceil((offNow + W) / STRIP_TILE))
    for (let t = firstTile; t < lastTile; t += 1) {
      const x = t * STRIP_TILE
      tiles.push({ x: x - offNow, f: Math.max(0, Math.min(n - 1, Math.round((x + STRIP_TILE / 2) / ppf))) })
    }
  }
  const marks = picks.map((p, i) => ({ p, i })).filter(({ p }) => p.src === clipId && isClipPick(p))
  const info = clip ? `${n} frames · ${tc(timeOf(clip, n - 1))} · ×${z}` : ''
  return (
    <div className="wv-lane">
      <div className="wv-laneinfo">
        <span className="wv-swatch" style={{ background: color }} aria-hidden="true" />
        <span className="wv-lanename">{clip?.name || 'No clip open'}</span>
        <span className="wv-mono">{info}</span>
        <span className="wv-flex" />
        <span className="wv-mono wv-dim">{slipPick ? 'drag the white box to slip it, its ends to trim'
          : mode === 'paint' ? (range ? 'Take adds the frames' : 'paint frames, then Take') : z > 1 ? 'drag moves the film' : 'drag to look'}</span>
      </div>
      <div className="wv-lanerow">
        {tools}
        <div ref={box} className="wv-strip" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}
          aria-label={clip ? `${clip.name}: drag to ${mode === 'paint' ? 'paint a run of frames' : 'move the playhead'}` : 'No clip open'}>
          {clip && tiles.map((t) => <StripTile key={`${t.x + offNow}`} item={clip} frame={t.f} x={t.x} />)}
          {marks.map(({ p, i }) => {
            const run = p.b > p.a
            return (
              <div key={p.id} className={`wv-mark${run ? ' run' : ''}${i === sel ? ' sel' : ''}${slipPick?.id === p.id ? ' slip' : ''}`}
                style={{ left: p.a * ppf - offNow, width: Math.max(run ? 4 : 2, (p.b - p.a + 1) * ppf) }}>
                <span className="wv-markn">{i + 1}</span>
              </div>
            )
          })}
          {(paint || range) && (() => {
            const a = paint ? Math.min(paint.from, paint.to) : range.a
            const b = paint ? Math.max(paint.from, paint.to) : range.b
            return <div className="wv-paint" style={{ left: a * ppf - offNow, width: Math.max(2, (b - a + 1) * ppf) }} />
          })()}
          {clip && <div className="wv-playhead" style={{ left: ph * ppf - offNow }} />}
        </div>
        <Btn icon="zoomOut" label="Zoom out: more of the clip" disabled={zoom <= 0} onClick={() => setZoom(Math.max(0, zoom - 1))} />
        <Btn icon="zoomIn" label="Zoom in: closer to single frames" disabled={zoom >= zoomTop} onClick={() => setZoom(Math.min(zoomTop, zoom + 1))} />
        {take}
      </div>
    </div>
  )
}

const StripTile = memo(function StripTile({ item, frame, x }) {
  const ref = useRef(null)
  const bmp = useTile(item, frame)
  useEffect(() => { if (ref.current) drawCover(ref.current, bmp, STRIP_TILE, 42) }, [bmp])
  return <canvas ref={ref} className="wv-tile" style={{ transform: `translateX(${x}px)` }} />
})

// ------------------------------------------------------------------ result

function ResultRow({ picks, vitems, sources, sel, sizes, paceFrames, colorOf, set, place, setOpts, onSelect, onMove, onStretch, reveal, anchor }) {
  const scroller = useRef(null)
  const press = useRef(null)
  const [move, setMove] = useState(null) // {i, dx, target, xs, ws}
  const [stretch, setStretch] = useState(null) // {i, w}
  const widths = picks.map((p, i) => (stretch?.i === i ? stretch.w : tileWidth(p, sources(p.src), sizes, paceFrames)))

  // While a tile is lifted or stretched the row must not scroll (iOS decides at touchstart).
  useEffect(() => {
    const el = scroller.current
    if (!el) return undefined
    const stop = (e) => { if (press.current?.lifted || press.current?.stretch) e.preventDefault() }
    el.addEventListener('touchmove', stop, { passive: false })
    return () => el.removeEventListener('touchmove', stop)
  }, [])

  // The row has a screen's width of room before the first pick, so any pick can slide under
  // Take; it opens scrolled to the end.
  useLayoutEffect(() => { const el = scroller.current; if (el) el.scrollLeft = el.scrollWidth }, [])
  // A new pick: scroll so its amber edge sits under the Take button, for Take → drag the edge.
  useLayoutEffect(() => {
    const el = scroller.current
    const tile = reveal && el?.querySelector(`[data-id="${reveal.id}"]`)
    const take = anchor?.current
    if (!tile || !take) return
    const tr = take.getBoundingClientRect()
    const delta = tile.getBoundingClientRect().right - (tr.left + tr.width / 2)
    el.scrollTo({ left: el.scrollLeft + delta, behavior: 'smooth' })
  }, [reveal]) // eslint-disable-line react-hooks/exhaustive-deps

  const measure = () => {
    const kids = [...scroller.current.querySelectorAll('[data-i]')]
    return { xs: kids.map((k) => k.offsetLeft), ws: kids.map((k) => k.offsetWidth) }
  }
  const targetOf = (m, dx) => {
    const center = m.xs[m.i] + m.ws[m.i] / 2 + dx
    let t = 0
    m.xs.forEach((x, j) => { if (j !== m.i && x + m.ws[j] / 2 < center) t += 1 })
    return t
  }

  const down = (e, i) => {
    if (press.current?.stretch) return
    const p = { i, x0: e.clientX, s0: scroller.current.scrollLeft, lifted: false, pointerId: e.pointerId }
    p.timer = setTimeout(() => {
      p.lifted = true
      try { scroller.current.setPointerCapture(p.pointerId) } catch { /* gone */ }
      const m = { i, ...measure(), dx: 0 }
      p.m = m
      setMove({ ...m, target: i })
      navigator.vibrate?.(10)
    }, HOLD_MS)
    press.current = p
  }
  const edgeScroll = (x) => {
    const el = scroller.current
    const r = el.getBoundingClientRect()
    if (x < r.left + 32) el.scrollLeft -= 8
    else if (x > r.right - 32) el.scrollLeft += 8
  }
  const pmove = (e) => {
    const p = press.current
    if (!p) return
    if (p.stretch) { stretchMove(e); return }
    if (!p.lifted) {
      if (Math.abs(e.clientX - p.x0) > 10) { clearTimeout(p.timer); press.current = null } // a swipe scrolls the row
      return
    }
    edgeScroll(e.clientX)
    const dx = e.clientX - p.x0 + (scroller.current.scrollLeft - p.s0)
    setMove({ ...p.m, dx, target: targetOf(p.m, dx) })
  }
  const pup = (e, i) => {
    const p = press.current
    press.current = null
    if (!p) return
    clearTimeout(p.timer)
    if (p.stretch) { setStretch(null); return }
    if (p.lifted) {
      const dx = e.clientX - p.x0 + (scroller.current.scrollLeft - p.s0)
      const t = targetOf(p.m, dx)
      setMove(null)
      if (e.type !== 'pointercancel') onMove(p.i, t)
      return
    }
    if (e.type === 'pointerup' && i != null) onSelect(i)
  }

  // The amber edge: paint a run out (clip picks) or hold longer (photos).
  const gripDown = (e, i) => {
    e.stopPropagation()
    const pk = picks[i]
    const src = sources(pk.src)
    if (isVideo(vitems[i]) && !isClipPick(pk)) return
    try { scroller.current.setPointerCapture(e.pointerId) } catch { /* gone */ }
    press.current = { stretch: true, i, x0: e.clientX, w0: widths[i], pick0: pk, src }
    setStretch({ i, w: widths[i] })
  }
  const stretchMove = (e) => {
    const s = press.current
    const dx = e.clientX - s.x0
    const w = Math.max(14, s.w0 + dx)
    setStretch({ i: s.i, w })
    const p0 = s.pick0
    if (isClipPick(p0)) {
      const last = Math.max(0, (s.src?.frame_count || 1) - 1)
      const nf = (p0.b - p0.a + 1) + Math.round(dx / pxPerFrame(s.src))
      const b = Math.max(p0.a, Math.min(last, p0.a + Math.max(1, nf) - 1))
      onStretch(s.i, { kind: b > p0.a ? 'run' : 'still', b })
    } else {
      const ticks0 = pickTicks(p0, s.src, paceFrames)
      const hold = Math.max(1, Math.min(600, Math.round(ticks0 + dx / TICK_PX)))
      onStretch(s.i, { hold })
    }
  }

  const shift = (j) => {
    if (!move || move.target == null) return 0
    if (j === move.i) return move.dx
    const D = move.ws[move.i] + 6
    if (move.i < move.target && j > move.i && j <= move.target) return -D
    if (move.target < move.i && j >= move.target && j < move.i) return D
    return 0
  }

  return (
    <div className="wv-result">
      <Btn className="wv-switch" icon={place === 'before' ? 'insertBefore' : 'insertAfter'}
        label={place === 'before' ? 'New picks go before the selected one (tap: after)' : 'New picks go after the selected one (tap: before)'}
        onClick={() => setOpts((o) => ({ ...o, place: o.place === 'before' ? 'after' : 'before' }))} />
      <Btn className="wv-switch" icon={sizes === 'timed' ? 'sizesTimed' : 'sizesEven'}
        label={sizes === 'timed' ? 'Tiles sized by how long each plays (tap: even sizes)' : 'Tiles all the same size (tap: sized by how long each plays)'}
        onClick={() => setOpts((o) => ({ ...o, sizes: o.sizes === 'timed' ? 'even' : 'timed' }))} />
      <div ref={scroller} className="wv-rscroll" onPointerMove={pmove} onPointerUp={(e) => pup(e, null)} onPointerCancel={(e) => pup(e, null)}>
        <div className="wv-rrow">
          {!picks.length && <span className="hint">Picks appear here in the order they play.</span>}
          {picks.map((p, i) => (
            <ResultTile key={p.id} i={i} pick={p} item={vitems[i]} w={widths[i]} color={isClipPick(p) ? colorOf(p.src) : 'var(--faint)'}
              selected={i === sel} lifted={move?.i === i} shift={shift(i)} moving={!!move} set={set}
              grip={i === sel && !move && !(isVideo(vitems[i]) && !isClipPick(p))}
              onDown={(e) => down(e, i)} onUp={(e) => { e.stopPropagation(); pup(e, i) }} onGrip={(e) => gripDown(e, i)} />
          ))}
        </div>
      </div>
    </div>
  )
}

const ResultTile = memo(function ResultTile({ i, pick, item, w, color, selected, lifted, shift, moving, set, grip, onDown, onUp, onGrip }) {
  const ref = useRef(null)
  const kind = pickKind(pick)
  const frame = item && isVideo(item) ? pick.a : 0
  const bmp = useTile(item, frame)
  useEffect(() => {
    const c = ref.current
    if (!c || !bmp || !item) return
    // The aligned picture at the target's shape, drawn to cover the tile.
    const aspect = set.target_width / set.target_height
    const h = 44
    const tw = Math.max(1, Math.round(h * aspect))
    const off = document.createElement('canvas')
    off.width = tw * 2
    off.height = h * 2
    drawFramed(off.getContext('2d'), bmp, isVideo(item) ? itemAt(item, frame) : item, set, set.target_width, set.target_height, off.width, off.height)
    drawCover(c, off, w, h)
  }, [bmp, item, frame, set, w])
  const label = kind === 'run' ? `${pick.b - pick.a + 1}f` : kind === 'still' ? `f${pick.a}` : (item?.name || '?')
  const what = kind === 'run' ? `frames ${pick.a}–${pick.b}` : kind === 'still' ? `frame ${pick.a}` : 'photo'
  const aria = `${i + 1}: ${item?.name || 'missing'} · ${what}. Press and hold, then drag to move.`
  return (
    <div data-i={i} data-id={pick.id} role="button" tabIndex={0} aria-label={aria} title={aria}
      className={`wv-rtile${selected ? ' sel' : ''}${lifted ? ' lifted' : ''}${kind === 'run' ? ' run' : ''}${moving && !lifted ? ' shifting' : ''}`}
      style={{ width: w, transform: `translateX(${shift}px)${lifted ? ' translateY(-4px)' : ''}` }}
      onPointerDown={onDown} onPointerUp={onUp} onContextMenu={(e) => e.preventDefault()}>
      <canvas ref={ref} style={{ width: w, height: 44 }} />
      <span className="wv-rcolor" style={{ background: color }} />
      <span className="wv-rlabel">{label}</span>
      {grip && (
        <span className="wv-grip" role="slider" aria-label={isClipPick(pick) ? 'Drag to paint more frames in' : 'Drag to hold longer'}
          title={isClipPick(pick) ? 'Drag to paint more frames in' : 'Drag to hold longer'} aria-valuenow={pick.b - pick.a + 1}
          onPointerDown={onGrip}><span /></span>
      )}
    </div>
  )
})
