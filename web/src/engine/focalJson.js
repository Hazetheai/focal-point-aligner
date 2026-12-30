// focal_points.json / montage.json as the desktop core writes them (aligner_core._entry_for,
// save_focal_points; tags.py sidecar), built from the phone's set + items.
// Phone items use the desktop field names: focal_x, focal_y, width, height, crop_scale,
// flip_h, flip_v, framing, place_x, place_y, trim, tags.

import { clampPlaceScale, normalizeFraming, normalizeKeyframes } from '../crop.js'
import { normalizeHold } from '../hold.js'

export const JSON_VERSION = '2.0'
export const SIDECAR_META = { format: 'montage.sidecar', version: 0 }
export const ARRANGE_METHODS = ['color', 'depth', 'lead', 'faces', 'manual']

/** The saved entry of one item, or null (a picture with no focal and no framing). */
export function entryFor(item, timestamp = new Date().toISOString()) {
  const hasFocal = item.focal_x != null && item.focal_y != null
  const video = item.media_kind === 'video'
  const hold = video ? null : normalizeHold(item.hold_frames) // a clip's trim is its length
  const origin = !video && item.from_clip && Number.isInteger(item.from_frame) && item.from_frame >= 0
  if (!hasFocal && !item.framing && !hold && !video && !origin) return null
  const entry = { timestamp }
  if (hasFocal) {
    Object.assign(entry, {
      focal_x: item.focal_x,
      focal_y: item.focal_y,
      original_width: item.width,
      original_height: item.height,
      auto_center: false,
      crop_scale: clampPlaceScale(item.crop_scale ?? 1),
      flip_h: !!item.flip_h,
      flip_v: !!item.flip_v,
    })
  } else if (item.width && item.height) {
    entry.original_width = item.width
    entry.original_height = item.height
  }
  if (item.framing) {
    const framing = normalizeFraming(item.framing)
    entry.framing = framing
    if (framing === 'place') {
      entry.place_x = Math.round((item.place_x ?? 0.5) * 1e5) / 1e5
      entry.place_y = Math.round((item.place_y ?? 0.5) * 1e5) / 1e5
    }
    if (item.trim) entry.trim = item.trim
  }
  if (hold) entry.hold_frames = hold
  if (origin) Object.assign(entry, { from_clip: item.from_clip, from_frame: item.from_frame }) // a still from a clip
  if (video && item.from_clip) entry.from_clip = item.from_clip // a run of a weave: frames of that master clip
  if (video) {
    // Like the desktop's video entry (Montage reads these too).
    const n = Math.max(1, item.frame_count || 1)
    const inF = Math.max(0, Math.min(n - 1, item.in_frame ?? 0))
    const outF = Math.max(inF, Math.min(n - 1, item.out_frame ?? n - 1))
    Object.assign(entry, {
      media_kind: 'video',
      in_frame: inF,
      out_frame: outF,
      work_frame: Math.max(inF, Math.min(outF, item.work_frame ?? Math.floor(n / 2))),
      fps: Number(item.fps) || 30,
      frame_count: n,
    })
    const kfs = normalizeKeyframes(item.keyframes).filter((k) => k.frame >= inF && k.frame <= outF)
    if (kfs.length) entry.keyframes = kfs
  }
  return entry
}

/**
 * focal_points.json for a set. `items` in any order; names come from item.name, order and
 * arrangements from the set (item ids).
 */
export function buildFocalPoints(set, items) {
  const byId = new Map(items.map((it) => [it.id, it]))
  const names = (ids) => (ids || []).map((id) => byId.get(id)?.name).filter(Boolean)
  const order = names(set.order)
  const data = {
    _meta: {
      version: JSON_VERSION,
      target_width: set.target_width,
      target_height: set.target_height,
      made_on: 'phone',
    },
    current_idx: Math.max(0, Math.min(order.length - 1, order.indexOf(byId.get(set.current_id)?.name))),
  }
  if (set.default_framing && set.default_framing !== 'fill') data._meta.default_framing = set.default_framing
  data.order = order
  const stamp = new Date().toISOString()
  for (const id of set.order || []) {
    const item = byId.get(id)
    const entry = item && entryFor(item, stamp)
    if (entry) data[item.name] = entry
  }
  // A weave's master clips: in the set, out of the order (there for Montage to let them run on).
  const masters = items.filter((it) => it.weave_master)
  if (masters.length) {
    data.discarded = masters.map((it) => it.name)
    for (const it of masters) {
      const entry = entryFor(it, stamp)
      if (entry) data[it.name] = entry
    }
  }
  const arrangements = {}
  for (const [slot, ids] of Object.entries(set.arrangements || {})) {
    const list = names(ids)
    if (list.length === order.length) arrangements[slot] = list
  }
  if (Object.keys(arrangements).length) data.arrangements = arrangements
  if (set.arrangement_active && arrangements[set.arrangement_active]) data.arrangement_active = set.arrangement_active
  const methods = Object.fromEntries(Object.entries(set.arrangement_methods || {})
    .filter(([slot, m]) => arrangements[slot] && ARRANGE_METHODS.includes(m)))
  if (Object.keys(methods).length) data.arrangement_methods = methods
  const reversed = Object.fromEntries(Object.entries(set.arrangement_reversed || {})
    .filter(([slot, v]) => v && arrangements[slot]).map(([slot]) => [slot, true]))
  if (Object.keys(reversed).length) data.arrangement_reversed = reversed
  return data
}

/** montage.json (Montage sidecar) with each item's tags and thread, or null when there are none. */
export function buildMontageSidecar(items) {
  const assets = {}
  for (const item of items) {
    const tags = [...new Set(item.tags || [])].sort()
    const entry = {}
    if (tags.length) entry.tags = tags
    if (item.thread) entry.thread = String(item.thread) // stills from one clip: one Montage image thread
    if (Object.keys(entry).length) assets[item.name] = entry
  }
  if (!Object.keys(assets).length) return null
  return { _meta: { ...SIDECAR_META }, tags: [], assets }
}

/** JSON text like the desktop writes it (indent 1, sorted keys for montage.json). */
export function jsonText(data, sortKeys = false) {
  const sort = (v) => {
    if (Array.isArray(v)) return v.map(sort)
    if (v && typeof v === 'object') {
      return Object.fromEntries(Object.keys(v).sort().map((k) => [k, sort(v[k])]))
    }
    return v
  }
  return `${JSON.stringify(sortKeys ? sort(data) : data, null, 1)}\n`
}

/** A file name unique among `taken` (Set of names): IMG_1.jpeg → IMG_1_2.jpeg. */
export function uniqueName(name, taken) {
  const clean = [...String(name || 'photo')].map((ch) => (ch < ' ' || '/\\:'.includes(ch) ? '_' : ch)).join('').trim() || 'photo'
  // "é" as one character or as e + accent: one name on a Mac's disk
  const same = new Set([...taken].map((n) => n.normalize()))
  const isTaken = (n) => same.has(n.normalize())
  if (!isTaken(clean)) return clean
  const dot = clean.lastIndexOf('.')
  const stem = dot > 0 ? clean.slice(0, dot) : clean
  const ext = dot > 0 ? clean.slice(dot) : ''
  let n = 2
  while (isTaken(`${stem}_${n}${ext}`)) n += 1
  return `${stem}_${n}${ext}`
}

/** `<stem>__dup.jpg`, then `__dup2`…: a duplicate's name, as the desktop gives it. */
export function duplicateName(name, taken) {
  const same = new Set([...taken].map((n) => n.normalize()))
  const dot = name.lastIndexOf('.')
  const stem = dot > 0 ? name.slice(0, dot) : name
  const ext = dot > 0 ? name.slice(dot) : ''
  let out = `${stem}__dup${ext}`
  for (let n = 2; same.has(out.normalize()); n += 1) out = `${stem}__dup${n}${ext}`
  return out
}

/**
 * What a set is sent as: `{files, items}`. Clips that share one file (a weave's runs, duplicates) send it
 * once, under the name of the whole clip; the others are entries whose `from_clip` names it, and the
 * desktop makes them links. Photos are small: each is sent.
 */
export function packPlan(items) {
  const clips = new Map()
  for (const it of items) {
    if (it.media_kind !== 'video') continue
    const key = it.file_id || it.id
    clips.set(key, [...(clips.get(key) || []), it])
  }
  const sent = new Map()
  for (const [key, list] of clips) {
    sent.set(key, list.find((it) => it.weave_master) || list.find((it) => it.id === key) || list.find((it) => !it.from_clip) || list[0])
  }
  const files = []
  const out = items.map((it) => {
    const whole = it.media_kind === 'video' ? sent.get(it.file_id || it.id) : it
    if (whole === it) files.push(it)
    if (it.media_kind !== 'video') return it
    const { from_clip: _, ...rest } = it
    return whole === it ? rest : { ...rest, from_clip: whole.name }
  })
  return { files, items: out }
}

/** A set name safe as a folder on the Mac (letters, digits, space, _ . -). */
export function folderName(name) {
  const clean = String(name || '').replace(/[^\p{L}\p{N} _.-]+/gu, '-').replace(/^[ .-]+|[ .]+$/g, '').slice(0, 80)
  return clean || 'Phone set'
}
