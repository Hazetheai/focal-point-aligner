// Phone app data: sets and items in IndexedDB, edited in memory and saved shortly after.
// A set keeps arrangements like the desktop (`original`, `1`…`6`); `order` is the active one.

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import * as db from '../engine/db.js'
import { canvasBlob, decode, drawFramed } from '../engine/render.js'
import { duplicateName, uniqueName } from '../engine/focalJson.js'
import { classifyColor } from '../engine/color.js'
import { arrived } from '../engine/importNote.js'
import { isVideo, itemAt, rangeOf, withRange } from '../engine/clip.js'
import { clipReader, defaultRange, isVideoFile, probeClip } from '../engine/videoMedia.js'
import { placeStills, stemOf as stillStem, stillFields, stillName } from '../engine/stills.js'
import { copyFields, runFields, runName, weavePlan, withoutPicked, withPicked } from '../engine/weave.js'
import { normalizeHold } from '../hold.js'

export const SLOTS = ['original', '1', '2', '3', '4', '5', '6']
export const SLOT_LABEL = (slot) => (slot === 'original' ? 'Original' : slot)
const THUMB_SIDE = 512
const WORK_SIDE = 2048
// Types the desktop core reads; anything else (HEIC, GIF…) is stored as JPEG.
const KEEP_TYPES = { 'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp' }

export function newSet(name) {
  return {
    id: db.newId(),
    name,
    created: Date.now(),
    updated: Date.now(),
    target_width: 1920,
    target_height: 1080,
    default_framing: 'fill',
    order: [],
    arrangements: { original: [] },
    arrangement_active: 'original',
    arrangement_methods: {},
    arrangement_reversed: {},
    arrangement_modified: {},
    current_id: null,
  }
}

/** "9 Dec 14.05": no characters a Mac folder name would have to change. */
export function defaultSetName(date = new Date()) {
  const day = date.toLocaleDateString(undefined, { day: 'numeric', month: 'short' }).replace(/[^\p{L}\p{N} ]+/gu, '')
  const pad = (n) => String(n).padStart(2, '0')
  return `${day} ${pad(date.getHours())}.${pad(date.getMinutes())}`
}

export const hasFocal = (item) => item?.focal_x != null && item?.focal_y != null

/** A new weave of `source`: a set of its own, made from picks of the source's clips and photos. */
export function newWeaveSet(source) {
  return {
    ...newSet(`Weave · ${source.name}`),
    target_width: source.target_width,
    target_height: source.target_height,
    default_framing: source.default_framing || 'fill',
    weave: { source: source.id, source_name: source.name, picks: [], place: 'after', sizes: 'even', every: 6, timing: 'pace' },
  }
}

/** The weaves made from `sourceId`, newest first. */
export const weavesOf = (sets, sourceId) => sets.filter((o) => o.weave?.source === sourceId).sort((a, b) => (b.updated || 0) - (a.updated || 0))

/** "Weave of Canal walk": the source's name now, or the name it had when it was deleted. */
export function weaveSourceName(set, sets) {
  const src = sets?.find((o) => o.id === set.weave?.source)
  return src ? src.name : `${set.weave?.source_name || 'a set'} (deleted)`
}

/** "Canal walk copy", "Canal walk copy 2": a name no other set has. */
export function copyName(name, sets) {
  const taken = new Set(sets.map((o) => o.name))
  let out = `${name} copy`
  for (let n = 2; taken.has(out); n += 1) out = `${name} copy ${n}`
  return out
}

/**
 * A copy of a set with items of its own that share the same files (nothing is copied twice)
 * and the same thumbnails. A weave's copy is a weave of the same set, with new ids for its
 * picks and patterns (pattern pieces keep their `<pattern>~<n>~<clip>` form).
 */
export async function copySet(id, name) {
  const set = await db.getSet(id)
  const items = await db.listItems(id)
  const ids = new Map()
  const pats = new Map()
  const patId = (old) => { if (!pats.has(old)) pats.set(old, db.newId()); return pats.get(old) }
  const newId = (old) => {
    if (old == null) return old
    if (old.includes('~')) { const [head, ...rest] = old.split('~'); return [patId(head), ...rest].join('~') }
    if (!ids.has(old)) ids.set(old, db.newId())
    return ids.get(old)
  }
  const copy = { ...set, id: db.newId(), name, created: Date.now(), updated: Date.now(), archived: false }
  for (const it of items) {
    const next = { ...it, id: newId(it.id), set_id: copy.id, file_id: db.fileKey(it) }
    if (it.weave?.pattern) next.weave = { ...it.weave, pattern: patId(it.weave.pattern) }
    await db.addItemRef(next, await db.getThumb(it.id))
  }
  const mapList = (list) => (list || []).map(newId)
  copy.arrangements = Object.fromEntries(Object.entries(set.arrangements || {}).map(([k, v]) => [k, mapList(v)]))
  copy.order = mapList(set.order)
  copy.current_id = newId(set.current_id)
  if (set.weave) {
    const pick = (p) => (p.kind === 'pattern' ? { ...p, id: patId(p.id) } : { ...p, id: newId(p.id) })
    copy.weave = {
      ...set.weave,
      picks: set.weave.picks ? set.weave.picks.map(pick) : set.weave.picks,
      patterns: Object.fromEntries(Object.entries(set.weave.patterns || {}).map(([k, p]) => [patId(k), { ...p, id: patId(k) }])),
    }
  }
  await db.putSet(copy)
  return copy
}

/**
 * A copy of one item with settings of its own that shares the original's file: stored, not yet in
 * the set. In a weave it is a picture beside the picks, not a pick.
 */
export async function duplicateItem(item, taken) {
  const { weave: _, weave_master: __, ...fields } = structuredClone(item)
  const copy = { ...fields, id: db.newId(), name: duplicateName(item.name, taken), file_id: db.fileKey(item), added: Date.now() }
  await db.addItemRef(copy, await db.getThumb(item.id))
  return copy
}

/** A weave with nothing in it (no pictures, no picks): left over from opening Weave and leaving. */
export const emptyWeave = (set, count) => !!set.weave && !count && !set.weave.picks?.length && !Object.keys(set.weave.patterns || {}).length

// ------------------------------------------------------------------ arrangements

/** Every arrangement gets new ids at the end; order follows the active one. */
export function withAdded(set, ids) {
  const arrangements = Object.fromEntries(Object.entries(set.arrangements).map(([k, v]) => [k, [...v, ...ids]]))
  return { ...set, arrangements, order: arrangements[set.arrangement_active], current_id: set.current_id ?? ids[0] ?? null }
}

export function withRemoved(set, ids) {
  const gone = new Set(ids)
  const arrangements = Object.fromEntries(Object.entries(set.arrangements).map(([k, v]) => [k, v.filter((id) => !gone.has(id))]))
  const order = arrangements[set.arrangement_active]
  let current = set.current_id
  if (gone.has(current)) {
    const i = set.order.indexOf(current)
    current = order[Math.min(i, order.length - 1)] ?? null
  }
  return { ...set, arrangements, order, current_id: current }
}

function freeSlot(set) {
  const free = SLOTS.slice(1).find((s) => !set.arrangements[s])
  if (free) return free
  return set.arrangement_active !== 'original' ? set.arrangement_active : '1'
}

/** Save a new order. Original is never overwritten: changing it fills the first free slot. */
export function withOrder(set, order, method = null) {
  const auto = !!method && method !== 'manual'
  const slot = auto || set.arrangement_active === 'original' ? freeSlot(set) : set.arrangement_active
  const methods = { ...set.arrangement_methods }
  const modified = { ...set.arrangement_modified }
  const reversed = { ...set.arrangement_reversed }
  if (auto || set.arrangement_active === 'original') {
    methods[slot] = method || 'manual'
    modified[slot] = false
    reversed[slot] = false
  } else if (methods[slot] && methods[slot] !== 'manual') {
    modified[slot] = true
  }
  return {
    ...set,
    arrangements: { ...set.arrangements, [slot]: order },
    arrangement_active: slot,
    arrangement_methods: methods,
    arrangement_modified: modified,
    arrangement_reversed: reversed,
    order,
  }
}

export function withReversed(set) {
  const order = [...set.order].reverse()
  if (set.arrangement_active === 'original') {
    const next = withOrder(set, order)
    return { ...next, arrangement_reversed: { ...next.arrangement_reversed, [next.arrangement_active]: true } }
  }
  const slot = set.arrangement_active
  return {
    ...set,
    order,
    arrangements: { ...set.arrangements, [slot]: order },
    arrangement_reversed: { ...set.arrangement_reversed, [slot]: !set.arrangement_reversed?.[slot] },
  }
}

/**
 * Stills from a clip go into every arrangement right after the clip (the clip leaves unless
 * kept); the order shown gets each section's placement. When that differs from the active
 * arrangement it is saved like any new order (Original is never overwritten).
 */
export function withStills(set, clipId, stillIds, groups, keepClip) {
  const arrangements = Object.fromEntries(Object.entries(set.arrangements).map(([k, v]) => {
    const i = v.indexOf(clipId)
    if (i < 0) return [k, v]
    const list = [...v.slice(0, i + 1), ...stillIds, ...v.slice(i + 1)]
    return [k, keepClip ? list : list.filter((x) => x !== clipId)]
  }))
  let next = { ...set, arrangements, order: arrangements[set.arrangement_active] }
  const placed = placeStills(set.order, clipId, groups, keepClip)
  if (placed.join('|') !== next.order.join('|')) next = withOrder(next, placed)
  return { ...next, current_id: stillIds[0] ?? next.current_id }
}

/**
 * Undo what turned `before` into `after`: `back` returns and `out` leaves. Changes made since
 * stay; when the order changed too, what returns goes behind the picture it used to follow.
 */
export function undone(cur, before, after, back, out = []) {
  const shape = (s) => JSON.stringify([s.arrangement_active, s.arrangements])
  if (shape(cur) === shape(after)) {
    const { arrangements, arrangement_active, arrangement_methods, arrangement_modified, arrangement_reversed, order, current_id } = before
    return { ...cur, arrangements, arrangement_active, arrangement_methods, arrangement_modified, arrangement_reversed, order, current_id }
  }
  const arrangements = Object.fromEntries(Object.entries(cur.arrangements).map(([k, v]) => {
    const list = v.filter((id) => !out.includes(id))
    const was = before.arrangements[k] || before.order
    for (const id of back) {
      const prev = was.slice(0, Math.max(0, was.indexOf(id))).reverse().find((x) => list.includes(x))
      list.splice(prev ? list.indexOf(prev) + 1 : 0, 0, id)
    }
    return [k, list]
  }))
  const order = arrangements[cur.arrangement_active]
  return { ...cur, arrangements, order, current_id: back[0] ?? (order.includes(cur.current_id) ? cur.current_id : order[0] ?? null) }
}

export function withRecalled(set, slot) {
  if (!set.arrangements[slot]) return set
  return { ...set, arrangement_active: slot, order: set.arrangements[slot] }
}

// ------------------------------------------------------------------ live set state

const UNDO_MS = 60000 // longer than Undo is ever offered

/**
 * Load one set with its items; edits apply at once and are written to storage 400 ms
 * later (and when the app goes to the background). A change that could not be written stays
 * in memory, `onSaveError(error)` tells, and the next change or flush tries again.
 * An item taken out is written with the time it went (`gone`) until its file is deleted, after
 * the Undo time; when the app is closed before that, at a later start. The mark is on the item,
 * not on the set: Undo in one tab holds, whatever another tab writes for the set.
 */
export function useSet(id, onSaveError) {
  const [state, setState] = useState(null)
  const dirty = useRef({ set: false, items: new Set() })
  const gone = useRef(new Map()) // id -> the item taken out, with its mark
  const latest = useRef(null)
  useLayoutEffect(() => { latest.current = state })

  useEffect(() => {
    let alive = true
    Promise.all([db.getSet(id), db.listAllItems(id)]).then(([set, all]) => {
      if (!alive || !set) return
      const left = all.filter((it) => it.gone && Date.now() - it.gone > UNDO_MS).map((it) => it.id)
      if (left.length) db.deleteItems(left).catch(() => {})
      const items = all.filter((it) => !it.gone).sort((a, b) => (a.added || 0) - (b.added || 0))
      const map = new Map(items.map((it) => [it.id, it]))
      // Repair: every arrangement lists exactly the set's items (a weave's master clips stay out).
      const known = new Set(items.filter((it) => !it.weave_master).map((it) => it.id))
      const fix = (ids) => {
        const seen = new Set()
        const out = (ids || []).filter((x) => known.has(x) && !seen.has(x) && seen.add(x))
        for (const x of known) if (!seen.has(x)) out.push(x)
        return out
      }
      const arrangements = Object.fromEntries(Object.entries(set.arrangements || { original: [] }).map(([k, v]) => [k, fix(v)]))
      if (!arrangements.original) arrangements.original = fix([])
      const active = arrangements[set.arrangement_active] ? set.arrangement_active : 'original'
      setState({ set: { ...set, arrangements, arrangement_active: active, order: arrangements[active] }, items: map })
    })
    return () => { alive = false }
  }, [id])

  /** Write what changed; false when it could not be written. */
  const flush = useCallback(async () => {
    const s = latest.current
    const d = dirty.current
    if (!s || (!d.set && !d.items.size)) return true
    dirty.current = { set: false, items: new Set() }
    try {
      await db.putChanges(d.set ? { ...s.set, updated: Date.now() } : null, [...d.items].map((i) => s.items.get(i) || gone.current.get(i)).filter(Boolean))
      return true
    } catch (e) {
      dirty.current = { set: d.set || dirty.current.set, items: new Set([...d.items, ...dirty.current.items]) }
      onSaveError?.(e)
      return false
    }
  }, [onSaveError])

  useEffect(() => {
    if (!state) return undefined
    const d = dirty.current
    if (!d.set && !d.items.size) return undefined
    const t = setTimeout(flush, 400)
    return () => clearTimeout(t)
  }, [state, flush])

  useEffect(() => {
    const away = () => { if (document.visibilityState === 'hidden') flush() }
    document.addEventListener('visibilitychange', away)
    window.addEventListener('pagehide', flush)
    return () => {
      document.removeEventListener('visibilitychange', away)
      window.removeEventListener('pagehide', flush)
      flush()
    }
  }, [flush])

  const updateSet = useCallback((fn) => {
    dirty.current.set = true
    setState((s) => (s ? { ...s, set: fn(s.set) } : s))
  }, [])

  const updateItem = useCallback((itemId, patch) => {
    dirty.current.items.add(itemId)
    setState((s) => {
      if (!s?.items.has(itemId)) return s
      const items = new Map(s.items)
      const prev = items.get(itemId)
      items.set(itemId, { ...prev, ...(typeof patch === 'function' ? patch(prev) : patch) })
      return { ...s, items }
    })
  }, [])

  const addItems = useCallback((items) => {
    dirty.current.set = true
    setState((s) => {
      if (!s) return s
      const map = new Map(s.items)
      for (const it of items) map.set(it.id, it)
      return { set: withPicked(withAdded(s.set, items.map((it) => it.id)), items), items: map }
    })
  }, [])

  const takeOut = (list) => {
    for (const it of list) { gone.current.set(it.id, { ...it, gone: Date.now() }); dirty.current.items.add(it.id) }
  }
  const putBack = (list) => {
    for (const it of list) { gone.current.delete(it.id); dirty.current.items.add(it.id) }
  }
  /** Removed, and not deleted yet: Undo can bring it back. */
  const isGone = useCallback((id) => gone.current.has(id), [])
  const deleteFiles = (ids) => {
    for (const id of ids) gone.current.delete(id)
    return db.deleteItems(ids)
  }

  /** Remove from the set now; the files are deleted when `commit` runs (after Undo time). */
  const removeItems = useCallback((ids) => {
    const s = latest.current
    if (!s) return null
    const removed = ids.map((i) => s.items.get(i)).filter(Boolean)
    const before = s.set
    const after = withRemoved(before, ids)
    dirty.current.set = true
    takeOut(removed)
    setState((cur) => {
      const items = new Map(cur.items)
      for (const i of ids) items.delete(i)
      return { set: withRemoved(cur.set, ids), items }
    })
    return {
      undo: () => {
        dirty.current.set = true
        putBack(removed)
        setState((cur) => {
          const items = new Map(cur.items)
          for (const it of removed) items.set(it.id, it)
          return { set: undone(cur.set, before, after, removed.map((it) => it.id)), items }
        })
      },
      commit: () => deleteFiles(ids),
    }
  }, [])

  /** Stills (already stored) join the set; Undo takes them out again and brings the clip back. */
  const insertStills = useCallback((clipId, stills, groups, keepClip) => {
    const s = latest.current
    if (!s) return null
    const before = s.set
    const clip = s.items.get(clipId)
    const ids = stills.map((it) => it.id)
    const out = clip && !keepClip ? [clip] : []
    const stilled = (st) => withStills(st, clipId, ids, groups, keepClip)
    const after = stilled(before)
    dirty.current.set = true
    takeOut(out)
    setState((cur) => {
      const items = new Map(cur.items)
      for (const it of stills) items.set(it.id, it)
      if (!keepClip) items.delete(clipId)
      return { set: withPicked(stilled(cur.set), stills, clipId), items }
    })
    return {
      undo: () => {
        dirty.current.set = true
        putBack(out)
        setState((cur) => {
          const items = new Map(cur.items)
          for (const id of ids) items.delete(id)
          for (const it of out) items.set(it.id, it)
          return { set: withoutPicked(undone(cur.set, before, after, out.map((it) => it.id), ids), ids), items }
        })
        db.deleteItems(ids)
      },
      commit: () => (keepClip ? null : deleteFiles([clipId])),
    }
  }, [])

  /** A weave made (makeWeave): new items in, changed ones patched, dropped ones out; Original = the weave. */
  const applyWeave = useCallback(({ added, patch, drop, order, patterns = {} }) => {
    const gone = new Set(drop)
    const fresh = added.filter((it) => !it.weave_master).map((it) => it.id)
    dirty.current.set = true
    for (const p of patch) dirty.current.items.add(p.id)
    setState((cur) => {
      const items = new Map(cur.items)
      for (const id of drop) items.delete(id)
      for (const it of added) items.set(it.id, it)
      for (const p of patch) {
        const it = items.get(p.id)
        if (!it) continue
        const next = p.run ? { ...it, ...withRange(it, { in_frame: p.run[0], out_frame: p.run[1], work_frame: p.run[0] }) } : { ...it, ...p.patch }
        if (p.patch && p.patch.hold_frames === undefined) delete next.hold_frames
        items.set(p.id, next)
      }
      const arrangements = Object.fromEntries(Object.entries(cur.set.arrangements).map(([k, v]) => {
        if (k === 'original') return [k, order]
        const kept = v.filter((id) => !gone.has(id) && items.has(id))
        return [k, [...kept, ...fresh.filter((id) => !kept.includes(id))]]
      }))
      const active = arrangements[cur.set.arrangement_active] ? cur.set.arrangement_active : 'original'
      const list = arrangements[active]
      const current = list.includes(cur.set.current_id) ? cur.set.current_id : list[0] ?? null
      return {
        set: { ...cur.set, arrangements, arrangement_active: active, order: list, current_id: current, weave: { ...cur.set.weave, picks: null, patterns } },
        items,
      }
    })
    if (drop.length) db.deleteItems(drop)
  }, [])

  return { set: state?.set, items: state?.items, updateSet, updateItem, addItems, removeItems, insertStills, applyWeave, isGone, flush }
}

// ------------------------------------------------------------------ import

function stemOf(name) {
  const dot = name.lastIndexOf('.')
  return dot > 0 ? name.slice(0, dot) : name
}

async function thumbFrom(bitmap) {
  const k = Math.min(1, THUMB_SIDE / Math.max(bitmap.width, bitmap.height))
  const c = document.createElement('canvas')
  c.width = Math.max(1, Math.round(bitmap.width * k))
  c.height = Math.max(1, Math.round(bitmap.height * k))
  const ctx = c.getContext('2d')
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(bitmap, 0, 0, c.width, c.height)
  try {
    return await canvasBlob(c, 'image/jpeg', 0.85)
  } finally {
    c.width = 0
    c.height = 0
  }
}

const VIDEO_TYPE = { '.mov': 'video/quicktime', '.mp4': 'video/mp4', '.m4v': 'video/x-m4v', '.webm': 'video/webm' }

/** Add a picked file to storage; a failure carries its reason, apart from files that cannot be read. */
const store = (item, blob, thumb) => db.addItem(item, blob, thumb).catch((e) => {
  throw Object.assign(new Error('not stored'), { notStored: e ? db.whyNotSaved(e) : 'the phone could not store it' })
})

/** A clip: kept as it is (the desktop reads the same file), with its frame table. */
async function importClip(setId, file, taken) {
  let name = file.name || 'clip.mov'
  if (!/\.(mov|mp4|m4v|webm)$/i.test(name)) name = `${stemOf(name)}.mov`
  const ext = name.slice(name.lastIndexOf('.')).toLowerCase()
  const blob = new Blob([file], { type: file.type || VIDEO_TYPE[ext] || 'video/quicktime' })
  const info = await probeClip(blob)
  const range = defaultRange(info.frame_count)
  const reader = await clipReader(blob, info.times, { maxSide: THUMB_SIDE })
  let frame
  try {
    frame = await reader.frameAt(range.work_frame)
    if (!frame) throw new Error('This clip cannot be decoded here')
    frame = await createImageBitmap(frame)
  } finally {
    reader.close()
  }
  const thumb = await thumbFrom(frame)
  frame.close()
  const item = {
    id: db.newId(),
    set_id: setId,
    name: uniqueName(name, taken),
    type: blob.type,
    media_kind: 'video',
    width: info.width,
    height: info.height,
    fps: info.fps,
    frame_count: info.frame_count,
    duration_ms: info.duration_ms,
    frame_times: info.times,
    ...range,
    keyframes: [],
    crop_scale: 1,
    flip_h: false,
    flip_v: false,
    tags: [],
    added: Date.now(),
  }
  taken.add(item.name)
  await store(item, blob, thumb)
  return item
}

/** Store picked files in a set: original bytes, size (rotation applied), thumbnail. `failed`: see failedNote. */
export async function importFiles(setId, files, takenNames, onProgress) {
  const taken = new Set(takenNames)
  const added = []
  const failed = []
  for (let i = 0; i < files.length; i += 1) {
    const file = files[i]
    try {
      if (isVideoFile(file)) {
        added.push(await importClip(setId, file, taken))
        if (onProgress) onProgress(i + 1, files.length)
        continue
      }
      const bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' })
      let blob
      let name = file.name || `photo-${i + 1}.jpg`
      const ext = KEEP_TYPES[file.type]
      if (ext) {
        // Copy the bytes: a picked file can point at a temporary file that goes away.
        blob = new Blob([await file.arrayBuffer()], { type: file.type })
        if (!/\.(jpe?g|png|webp)$/i.test(name)) name = `${stemOf(name)}${ext}`
      } else {
        const c = document.createElement('canvas')
        c.width = bitmap.width
        c.height = bitmap.height
        c.getContext('2d').drawImage(bitmap, 0, 0)
        blob = await canvasBlob(c, 'image/jpeg', 0.95)
        name = `${stemOf(name)}.jpg`
      }
      const thumb = await thumbFrom(bitmap)
      const item = {
        id: db.newId(),
        set_id: setId,
        name: uniqueName(name, taken),
        type: blob.type,
        width: bitmap.width,
        height: bitmap.height,
        crop_scale: 1,
        flip_h: false,
        flip_v: false,
        tags: [],
        added: Date.now(),
      }
      bitmap.close()
      taken.add(item.name)
      await store(item, blob, thumb)
      added.push(item)
    } catch (e) {
      const why = e?.notStored || (await arrived(file) ? 'format' : 'missing')
      failed.push({ name: file.name || `picture ${i + 1}`, why })
    }
    if (onProgress) onProgress(i + 1, files.length)
  }
  return { added, failed }
}

// ------------------------------------------------------------------ media caches

/** Cache a promise; one that fails or gives nothing is forgotten, so the next ask tries again. */
function remember(map, key, make) {
  if (map.has(key)) return map.get(key)
  const p = make()
  map.set(key, p)
  p.then((v) => { if (!v && map.get(key) === p) map.delete(key) }, () => { if (map.get(key) === p) map.delete(key) })
  return p
}

const thumbUrls = new Map()
export function thumbUrl(id) {
  return remember(thumbUrls, id, () => db.getThumb(id).then((b) => (b ? URL.createObjectURL(b) : null)))
}

const thumbBitmaps = new Map()
export function thumbBitmap(id) {
  const p = remember(thumbBitmaps, id, () => db.getThumb(id).then((b) => (b ? createImageBitmap(b) : null)))
  if (thumbBitmaps.size > 400) thumbBitmaps.delete(thumbBitmaps.keys().next().value)
  return p
}

// A cache drops its oldest bitmaps, but one still on screen must not be closed: drawing a
// closed bitmap throws, and that blanked the app while scrubbing a clip. useFrame holds the
// bitmap it shows; a dropped bitmap is closed now, or when its last holder lets go.
const holds = new Map() // ImageBitmap -> hold count
const dropped = new Set() // held bitmaps a cache has let go of

/** Keep `bmp` open until the returned release() is called. */
export function holdBitmap(bmp) {
  if (!bmp) return () => {}
  holds.set(bmp, (holds.get(bmp) || 0) + 1)
  let done = false
  return () => {
    if (done) return
    done = true
    const n = (holds.get(bmp) || 1) - 1
    if (n > 0) { holds.set(bmp, n); return }
    holds.delete(bmp)
    if (dropped.delete(bmp)) bmp.close?.()
  }
}

/** A cache let go of this bitmap: close it unless something still shows it. */
function retire(p) {
  p.then((b) => {
    if (!b) return
    if (holds.has(b)) dropped.add(b)
    else b.close?.()
  }).catch(() => {})
}

const work = new Map() // file key -> Promise<ImageBitmap>, most recent last
/** A photo's 2048 px working copy (`item` or its id). Items that share a file share it. */
export function workBitmap(item) {
  const id = db.fileKey(item)
  if (work.has(id)) {
    const p = work.get(id)
    work.delete(id)
    work.set(id, p)
    return p
  }
  const p = remember(work, id, () => db.getFile(id).then((blob) => (blob ? decode(blob, WORK_SIDE) : null)))
  while (work.size > 5) {
    const [oldest, old] = work.entries().next().value
    work.delete(oldest)
    retire(old)
  }
  return p
}

export async function fullBitmap(item) {
  const blob = await db.getFile(item)
  if (!blob) throw new Error('The original file is missing')
  return decode(blob)
}

// ------------------------------------------------------------------ clips

const readers = new Map() // `${file key}|${side}` -> Promise<reader>, most recent last
const READERS_MAX = 6
const queues = new Map() // reader key -> tail promise (one decode at a time per reader)

/** A clip reader at most `side` px (cached: opening a clip parses its whole index). */
export function readerFor(item, side = WORK_SIDE) {
  const key = `${db.fileKey(item)}|${side}`
  if (readers.has(key)) {
    const p = readers.get(key)
    readers.delete(key)
    readers.set(key, p)
    return p
  }
  const p = remember(readers, key, () => db.getFile(item).then((blob) => {
    if (!blob) throw new Error('The clip file is missing')
    return clipReader(blob, item.frame_times, { maxSide: side })
  }))
  while (readers.size > READERS_MAX) {
    const [k, old] = readers.entries().next().value
    readers.delete(k)
    // Close it after the decodes already queued on it (closing at once failed them: blank tiles).
    const tail = queues.get(k) || Promise.resolve()
    old.then((r) => tail.then(() => r.close())).catch(() => {})
  }
  return p
}

/** Run decodes on one reader one after another. */
function onReader(key, job) {
  const run = (queues.get(key) || Promise.resolve()).then(job, job)
  queues.set(key, run.catch(() => {}))
  return run
}

const frames = new Map() // `${file key}@${frame}|${side}` -> Promise<ImageBitmap>
/** Frame n of a clip as an ImageBitmap (an own copy: the reader reuses its canvases). */
export function frameBitmap(item, frame, side = WORK_SIDE) {
  const file = db.fileKey(item)
  const key = `${file}@${frame}|${side}`
  if (frames.has(key)) return frames.get(key)
  const p = readerFor(item, side).then((r) => onReader(`${file}|${side}`, async () => {
    const c = await r.frameAt(frame)
    return c ? createImageBitmap(c) : null
  }))
  frames.set(key, p)
  p.catch(() => frames.delete(key))
  while (frames.size > 12) {
    const [k, old] = frames.entries().next().value
    frames.delete(k)
    retire(old)
  }
  return p
}

/** The picture an item shows: a photo's working copy, or a clip's playhead frame. */
export function mediaBitmap(item, side = WORK_SIDE) {
  return isVideo(item) ? frameBitmap(item, rangeOf(item).work, side) : workBitmap(item)
}

/** Full-resolution picture for exports (a clip: its playhead frame at full size). */
export function fullMedia(item) {
  return isVideo(item) ? frameBitmap(item, rangeOf(item).work, 1 << 14) : fullBitmap(item)
}

/** The item as shown (a clip: focal / scale / place at its playhead). */
export const shownItem = (item) => (isVideo(item) ? itemAt(item, rangeOf(item).work) : item)

/** New thumbnail after the playhead moved (thumbs show the playhead frame, like the desktop). */
export async function refreshClipThumb(item) {
  const bmp = await frameBitmap(item, rangeOf(item).work, THUMB_SIDE)
  if (!bmp) return
  await newThumb(item.id, await thumbFrom(bmp))
}

/** Store a new thumbnail for `id` and let every cached picture of it go. */
async function newThumb(id, blob) {
  await db.putThumb(id, blob)
  for (const m of [thumbUrls, thumbBitmaps]) {
    const old = m.get(id)
    m.delete(id)
    if (m === thumbUrls) old?.then((u) => u && URL.revokeObjectURL(u)).catch(() => {})
  }
  bumpThumb(id)
}

export function useMediaBitmap(item) {
  const [bmp, setBmp] = useState(null)
  const key = item ? (isVideo(item) ? `${item.id}@${rangeOf(item).work}` : item.id) : ''
  useEffect(() => {
    let alive = true
    if (!key) return undefined
    mediaBitmap(item).then((b) => { if (alive) setBmp({ key, b }) }).catch(() => {})
    return () => { alive = false }
    // key covers what the picture depends on
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  // Keep showing the last frame while the next one decodes (scrubbing stays smooth).
  return bmp?.b || null
}

/** Has this item's thumb / aligned look been re-made since the playhead moved? A counter. */
const thumbGen = new Map()
export const thumbVersion = (id) => thumbGen.get(id) || 0
export function bumpThumb(id) { thumbGen.set(id, thumbVersion(id) + 1) }

export function useBitmap(id, kind = 'work') {
  const [bmp, setBmp] = useState(null)
  useEffect(() => {
    let alive = true
    if (!id) return undefined
    const p = kind === 'thumb' ? thumbBitmap(id) : workBitmap(id)
    p.then((b) => { if (alive) setBmp(b) }).catch(() => {})
    return () => { alive = false }
  }, [id, kind])
  return bmp && id ? bmp : null
}

export function useThumbUrl(id, version = 0) {
  const [url, setUrl] = useState(null)
  useEffect(() => {
    let alive = true
    thumbUrl(id).then((u) => { if (alive) setUrl(u) }).catch(() => {})
    return () => { alive = false }
  }, [id, version])
  return url
}

/** A key that changes whenever the aligned look of an item changes. */
export function lookKey(item, set) {
  return [item.id, thumbVersion(item.id), isVideo(item) ? `${item.work_frame}:${JSON.stringify(item.keyframes)}` : '', item.focal_x, item.focal_y, item.crop_scale, item.flip_h, item.flip_v,
    item.framing || set.default_framing, item.place_x, item.place_y, item.trim?.join(','),
    set.target_width, set.target_height].join('|')
}

/** At most `n` jobs at once (iOS limits canvas memory: many at once left pictures blank). */
function limiter(n) {
  let running = 0
  const waiting = []
  const next = () => {
    if (running >= n || !waiting.length) return
    running += 1
    const { job, resolve, reject } = waiting.shift()
    job().then(resolve, reject).finally(() => { running -= 1; next() })
  }
  return (job) => new Promise((resolve, reject) => { waiting.push({ job, resolve, reject }); next() })
}
const drawing = limiter(2)

const aligned = new Map() // key -> Promise<url>
export function alignedThumbUrl(item, set, width) {
  const key = `${lookKey(item, set)}|${width}`
  if (!aligned.has(key)) {
    remember(aligned, key, () => drawing(async () => {
      const bmp = await thumbBitmap(item.id)
      if (!bmp) return null
      const h = Math.round(width * set.target_height / set.target_width)
      const c = document.createElement('canvas')
      c.width = width
      c.height = h
      try {
        drawFramed(c.getContext('2d'), bmp, shownItem(item), set, set.target_width, set.target_height, width, h)
        // Fill has no see-through parts: JPEG is quicker to make than PNG.
        const place = (item.framing || set.default_framing) === 'place'
        return URL.createObjectURL(await canvasBlob(c, place ? 'image/png' : 'image/jpeg', 0.9))
      } finally {
        c.width = 0 // give the canvas memory back now, not at the next garbage collection
        c.height = 0
      }
    }))
    if (aligned.size > 600) {
      const [k, p] = aligned.entries().next().value
      aligned.delete(k)
      p.then((u) => u && URL.revokeObjectURL(u)).catch(() => {})
    }
  }
  return aligned.get(key)
}

export function useAlignedThumb(item, set, width) {
  const [url, setUrl] = useState(null)
  const key = item && set ? `${lookKey(item, set)}|${width}` : ''
  useEffect(() => {
    let alive = true
    if (!key) return undefined
    let tries = 0
    const get = () => alignedThumbUrl(item, set, width).then((u) => {
      if (!alive) return
      if (u) { setUrl(u); return }
      // Not there yet (a thumb still being written) or failed: try again a little later.
      tries += 1
      if (tries < 4) setTimeout(get, 600 * tries)
    }, () => { tries += 1; if (alive && tries < 4) setTimeout(get, 600 * tries) })
    get()
    return () => { alive = false }
    // key covers every field the picture depends on
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return url
}

/** Colour key for Color sort, from the thumbnail (192 px long side, like the desktop). */
export async function colorOf(item) {
  // A clip is sorted by its first frame (In), like the desktop's AutoArrange.
  const bmp = isVideo(item) ? await frameBitmap(item, rangeOf(item).inF, THUMB_SIDE) : await thumbBitmap(item.id)
  if (!bmp) return { label: 'unknown', key: 999 }
  const k = Math.min(1, 192 / Math.max(bmp.width, bmp.height))
  const c = document.createElement('canvas')
  c.width = Math.max(1, Math.round(bmp.width * k))
  c.height = Math.max(1, Math.round(bmp.height * k))
  const ctx = c.getContext('2d', { willReadFrequently: true })
  ctx.drawImage(bmp, 0, 0, c.width, c.height)
  return classifyColor(ctx.getImageData(0, 0, c.width, c.height).data)
}

// ------------------------------------------------------------------ stills from a clip

const STILL_BYTES_PER_PX = 0.6 // JPEG at quality 0.95, a little more than phone frames need

/** A sentence when the phone has too little free storage for `total` stills, else null. */
export async function stillsStorageProblem(clip, total) {
  try {
    const est = await navigator.storage?.estimate?.()
    if (!est?.quota) return null
    const need = total * (clip.width || 1920) * (clip.height || 1080) * STILL_BYTES_PER_PX + 20e6
    const free = est.quota - (est.usage || 0)
    if (free >= need) return null
    return `Not enough free space for ${total} stills: about ${Math.ceil(need / 1e6)} MB needed, ${Math.max(0, Math.floor(free / 1e6))} MB free`
  } catch {
    return null
  }
}

/**
 * Read the clip once (full size) and store the frames `plan` asks for as JPEG stills, new
 * items with the clip's fields at that frame. They are not in the set yet; on a failure or
 * Cancel (`cancel.on`) the ones made are deleted again.
 */
export async function makeStills(clip, set, plan, takenNames, onProgress, cancel = { on: false }, { ids, extra } = {}) {
  const side = 1 << 14
  const taken = new Set(takenNames)
  const stem = stillStem(clip.name)
  const names = plan.plan.map((p) => stillName(stem, p.frame, taken))
  const wanted = new Map()
  plan.plan.forEach((p, k) => wanted.set(p.frame, [...(wanted.get(p.frame) || []), k]))
  const frames = [...wanted.keys()]
  const lo = Math.min(...frames)
  const hi = Math.max(...frames)
  const out = new Array(plan.total)
  const made = []
  let done = 0
  try {
    const reader = await readerFor(clip, side)
    await onReader(`${db.fileKey(clip)}|${side}`, async () => {
      for await (const [n, canvas] of reader.frames(lo, hi)) {
        if (cancel.on) throw new Error('Cancelled')
        const ks = wanted.get(n)
        if (!ks) continue
        const blob = await canvasBlob(canvas, 'image/jpeg', 0.95)
        const bmp = await createImageBitmap(canvas)
        const thumb = await thumbFrom(bmp)
        bmp.close()
        for (const k of ks) {
          const p = plan.plan[k]
          const item = {
            id: ids?.[k] || db.newId(),
            set_id: clip.set_id,
            name: names[k],
            type: 'image/jpeg',
            ...stillFields(clip, set, p.frame, p.hold, canvas.width, canvas.height),
            ...(extra ? extra(k) : {}),
            added: Date.now(),
          }
          await db.addItem(item, blob, thumb)
          made.push(item.id)
          out[k] = item
          done += 1
          onProgress?.(done, plan.total)
        }
        if (n >= hi) break
      }
    })
    if (done < plan.total) throw new Error('The clip ended before the last frame asked for')
  } catch (e) {
    if (made.length) await db.deleteItems(made)
    throw e
  }
  return out
}

// ------------------------------------------------------------------ weave

/**
 * Make what a weave's picks need (see engine/weave.js weavePlan): masters, stills (JPEG, read
 * once per clip), runs and singles (sharing their source's file). Nothing joins the set here;
 * on a failure or Cancel what was made is deleted again. Returns what useSet.applyWeave takes.
 */
export async function makeWeave(set, picks, items, sources, onProgress, cancel = { on: false }, isGone) {
  const plan = weavePlan(picks, items, sources, db.newId, isGone)
  const dropped = new Set(plan.drop)
  const taken = new Set([...items.values()].filter((it) => !dropped.has(it.id)).map((it) => it.name))
  const { stills, runs, singles, masters } = plan.make
  const total = stills.length + runs.length + singles.length + masters.length
  const added = []
  let done = 0
  const step = (n = 1) => { done += n; onProgress?.(done, total) }
  const check = () => { if (cancel.on) throw new Error('Cancelled') }
  const masterName = new Map()
  for (const it of items.values()) if (it.weave_master && !dropped.has(it.id)) masterName.set(it.weave.src, it.name)
  try {
    for (const srcId of masters) {
      check()
      const clip = sources(srcId)
      const item = {
        ...copyFields(clip), id: db.newId(), set_id: set.id, name: uniqueName(clip.name, taken), file_id: db.fileKey(clip),
        weave_master: true, weave: { kind: 'master', src: srcId }, added: Date.now(),
      }
      taken.add(item.name)
      await db.addItemRef(item, await db.getThumb(clip.id))
      added.push(item)
      masterName.set(srcId, item.name)
      step()
    }
    const bySrc = new Map()
    for (const p of stills) bySrc.set(p.src, [...(bySrc.get(p.src) || []), p])
    for (const [srcId, ps] of bySrc) {
      check()
      const clip = { ...sources(srcId), set_id: set.id, name: masterName.get(srcId) }
      const before = done
      const out = await makeStills(clip, set, { plan: ps.map((p) => ({ frame: p.a, hold: normalizeHold(p.hold) })), total: ps.length },
        [...taken], (d) => onProgress?.(before + d, total), cancel,
        { ids: ps.map((p) => p.id), extra: (k) => ({ weave: { kind: 'still', src: srcId, a: ps[k].a } }) })
      for (const it of out) { taken.add(it.name); added.push(it) }
      done = before + ps.length
    }
    for (const p of runs) {
      check()
      const clip = sources(p.src)
      const master = masterName.get(p.src)
      const item = {
        ...runFields(clip, p.a, p.b), id: p.id, set_id: set.id, name: runName(master, p.a, taken), file_id: db.fileKey(clip),
        from_clip: master, weave: { kind: 'run', src: p.src, ...(p.pattern ? { pattern: p.pattern } : p.piece ? { piece: true } : {}) }, added: Date.now(),
      }
      const bmp = await frameBitmap(item, p.a, THUMB_SIDE).catch(() => null)
      await db.addItemRef(item, bmp ? await thumbFrom(bmp) : await db.getThumb(clip.id))
      added.push(item)
      step()
    }
    // A run slipped or trimmed: its thumbnail shows its new first frame (like a new run).
    for (const p of plan.patch) {
      if (!p.run || !items.get(p.id)) continue
      const bmp = await frameBitmap(items.get(p.id), p.run[0], THUMB_SIDE).catch(() => null)
      if (bmp) await newThumb(p.id, await thumbFrom(bmp))
    }
    for (const p of singles) {
      check()
      const photo = sources(p.src)
      const item = {
        ...copyFields(photo), id: p.id, set_id: set.id, name: uniqueName(photo.name, taken), file_id: db.fileKey(photo),
        weave: { kind: 'single', src: p.src }, added: Date.now(),
      }
      const hold = normalizeHold(p.hold)
      if (hold) item.hold_frames = hold
      taken.add(item.name)
      await db.addItemRef(item, await db.getThumb(photo.id))
      added.push(item)
      step()
    }
  } catch (e) {
    if (added.length) await db.deleteItems(added.map((it) => it.id))
    throw e
  }
  return { added, patch: plan.patch, drop: plan.drop, order: plan.order, patterns: plan.patterns }
}
