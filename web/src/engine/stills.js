// Stills from a clip: which frames, how long each holds, and where they go in the set.
// Port of aligner_core (normalize_section, section_frames, still_holds, place_stills) and
// tags.thread_name; tests/test_phone_engine.py checks both give the same answers.
// UI-free: the desktop panel uses it for its preview line, the phone for everything.

import { HOLD_FPS, HOLD_MAX, HOLD_MIN } from '../hold.js'
import { isVideo, itemAt, rangeOf } from './clip.js'
import { framingOf } from './render.js'

export const STILLS_MAX = 300
export const STILLS_EVERY_DEFAULT = 12
export const EVERY_CHIPS = [6, 12, 24, 30]
export const STILL_PLACES = ['in_place', 'after', 'start', 'middle', 'end', 'position', 'spread']
export const PLACE_LABEL = {
  in_place: 'In place',
  after: 'After the clip',
  start: 'Start',
  middle: 'Middle',
  end: 'End',
  position: 'Position',
  spread: 'Spread across the set',
}

// JavaScript's Math.round; Python uses floor(x + 0.5) for the same answer.
const roundHalfUp = (x) => Math.floor(x + 0.5)

function toInt(v, fallback) {
  if (v == null || v === '') return fallback
  const n = Number(v)
  if (!Number.isFinite(n)) throw new Error('Frames and counts are whole numbers')
  return Math.trunc(n)
}

/** One section clamped to the clip: {from, to, every | count, place, position?}. */
export function normalizeSection(section, frameCount, defaultFrom = 0, defaultTo = null) {
  const last = Math.max(0, Math.trunc(frameCount) - 1)
  const dTo = defaultTo == null ? last : defaultTo
  let a = Math.max(0, Math.min(last, toInt(section.from, defaultFrom)))
  let b = Math.max(0, Math.min(last, toInt(section.to, dTo)))
  if (a > b) [a, b] = [b, a]
  const out = { from: a, to: b }
  if (section.count != null && section.count !== '') out.count = Math.max(1, toInt(section.count, 1))
  else out.every = Math.max(1, toInt(section.every, STILLS_EVERY_DEFAULT))
  const place = String(section.place || 'after')
  if (!STILL_PLACES.includes(place)) throw new Error(`Unknown place ${place}`)
  out.place = place
  if (place === 'position') out.position = Math.max(1, toInt(section.position, 1))
  return out
}

/** Frames of one section: every N frames from `from` to `to`, or N spread evenly. */
export function sectionFrames(section) {
  let a = Math.trunc(section.from)
  let b = Math.trunc(section.to)
  if (a > b) [a, b] = [b, a]
  if (section.count != null) {
    const n = Math.max(1, Math.trunc(section.count))
    if (n === 1 || a === b) return [a]
    const set = new Set()
    for (let i = 0; i < n; i += 1) set.add(a + roundHalfUp((i * (b - a)) / (n - 1)))
    return [...set].sort((x, y) => x - y)
  }
  const step = Math.max(1, Math.trunc(section.every || STILLS_EVERY_DEFAULT))
  const out = []
  for (let f = a; f <= b; f += step) out.push(f)
  return out
}

/** Hold of each still (60 fps frames): the gap to the next still, round(gap / fps · 60), 1–600. */
export function stillHolds(section, frames, fps) {
  const rate = Number(fps) > 0 ? Number(fps) : 30
  const gaps = frames.slice(0, -1).map((f, i) => frames[i + 1] - f)
  let last
  if (section.count == null) last = Math.max(1, Math.trunc(section.every || STILLS_EVERY_DEFAULT))
  else if (gaps.length) last = gaps[gaps.length - 1]
  else last = Math.trunc(section.to) - Math.trunc(section.from) + 1
  gaps.push(last)
  return gaps.map((g) => Math.max(HOLD_MIN, Math.min(HOLD_MAX, roundHalfUp((g / rate) * HOLD_FPS))))
}

/**
 * The new order with each group of stills placed (aligner_core.place_stills). `order` holds
 * ids (or names), `groups` = [{names, place, position?}] in section order.
 */
export function placeStills(order, clip, groups, keepClip = true) {
  const n = order.length
  const ci = order.includes(clip) ? order.indexOf(clip) : n
  const dropped = !keepClip && order.includes(clip)
  const base = dropped ? order.filter((x) => x !== clip) : [...order]
  const toBase = (g0) => {
    const g = Math.max(0, Math.min(n, Math.trunc(g0)))
    return dropped && g > ci ? g - 1 : g
  }
  const buckets = new Map()
  const put = (g, names) => { buckets.set(g, [...(buckets.get(g) || []), ...names]) }
  for (const grp of groups) {
    const names = [...(grp.names || [])]
    const place = grp.place || 'after'
    if (place === 'spread') {
      const m = names.length
      const nb = base.length
      names.forEach((name, j) => put(m === 1 ? Math.floor(nb / 2) : roundHalfUp((j * nb) / (m - 1)), [name]))
      continue
    }
    let g
    if (place === 'in_place') g = toBase(ci)
    else if (place === 'start') g = 0
    else if (place === 'middle') g = toBase(Math.floor(n / 2))
    else if (place === 'end') g = base.length
    else if (place === 'position') g = toBase(Math.trunc(grp.position || 1) - 1)
    else g = toBase(ci + 1)
    put(g, names)
  }
  const out = []
  for (let g = 0; g <= base.length; g += 1) {
    out.push(...(buckets.get(g) || []))
    if (g < base.length) out.push(base[g])
  }
  return out
}

/** A thread named after a clip (tags.thread_name): lower case, spaces as '_', no ( ) & | !. */
export function threadName(stem) {
  const t = String(stem).trim().toLowerCase().replace(/\s+/g, '_').replace(/[()&|!]/g, '').replace(/^_+|_+$/g, '')
  return t || 'clip'
}

export function stemOf(name) {
  const dot = String(name).lastIndexOf('.')
  return dot > 0 ? name.slice(0, dot) : String(name)
}

/** `<stem>__f00123.jpg`, unique among `taken` (a Set, updated): a second one gets `_2`. */
export function stillName(stem, frame, taken) {
  const base = `${stem}__f${String(Math.trunc(frame)).padStart(5, '0')}`
  let name = `${base}.jpg`
  for (let n = 2; taken.has(name); n += 1) name = `${base}_${n}.jpg`
  taken.add(name)
  return name
}

/**
 * Sections of a clip item → {sections, plan: [{section, frame, hold}], total}. `hold` is null
 * (the player's pace decides) unless `clipTiming`: then the clip's own timing (stillHolds).
 */
export function stillPlan(item, sections, { clipTiming = false } = {}) {
  const { n, inF, outF } = rangeOf(item)
  const secs = sections.map((s) => normalizeSection(s, n, inF, outF))
  const plan = []
  secs.forEach((sec, i) => {
    const frames = sectionFrames(sec)
    const holds = clipTiming ? stillHolds(sec, frames, item.fps) : frames.map(() => null)
    frames.forEach((frame, k) => plan.push({ section: i, frame, hold: holds[k] }))
  })
  return { sections: secs, plan, total: plan.length }
}

/** Fields a still starts with: the clip at that frame (focal, zoom, Place position), its flips, framing, trim, tags, thread. */
export function stillFields(clip, set, frame, hold, width = clip.width, height = clip.height) {
  const at = isVideo(clip) ? itemAt(clip, frame) : clip
  const hasFocal = (clip.focal_x != null && clip.focal_y != null) || (clip.keyframes?.length > 0)
  const out = {
    width,
    height,
    crop_scale: hasFocal ? at.crop_scale ?? 1 : clip.crop_scale ?? 1,
    flip_h: !!clip.flip_h,
    flip_v: !!clip.flip_v,
    tags: [...(clip.tags || [])],
    thread: clip.thread || threadName(stemOf(clip.name)),
    from_clip: clip.name,
    from_frame: Math.trunc(frame),
  }
  if (hold) out.hold_frames = hold
  if (hasFocal) Object.assign(out, { focal_x: at.focal_x, focal_y: at.focal_y })
  if (clip.framing) out.framing = clip.framing
  if (clip.trim) out.trim = [...clip.trim]
  if (framingOf(clip, set) === 'place') Object.assign(out, { place_x: at.place_x ?? 0.5, place_y: at.place_y ?? 0.5 })
  else if (clip.place_x != null) Object.assign(out, { place_x: clip.place_x, place_y: clip.place_y })
  return out
}

/** "1–21 and 30–49" from 1-based positions. */
export function positionsText(positions) {
  const sorted = [...positions].sort((a, b) => a - b)
  const runs = []
  for (const p of sorted) {
    const r = runs[runs.length - 1]
    if (r && p === r[1] + 1) r[1] = p
    else runs.push([p, p])
  }
  const parts = runs.map(([a, b]) => (a === b ? `${a}` : `${a}–${b}`))
  return parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0] || ''
}

/**
 * What a run would do, before it starts: {total, positions, text, error}. `order` = ids or
 * names of the set now, `clip` = the clip's id / name in it.
 */
export function stillsPreview(item, order, clip, sections, keepClip) {
  let plan
  try {
    plan = stillPlan(item, sections)
  } catch (e) {
    return { total: 0, positions: [], text: e.message, error: e.message }
  }
  const ids = plan.plan.map((_, k) => `\u0000still${k}`)
  const groups = plan.sections.map((sec, i) => ({
    names: ids.filter((_, k) => plan.plan[k].section === i), place: sec.place, position: sec.position,
  }))
  const placed = placeStills(order, clip, groups, keepClip)
  const positions = placed.map((x, i) => (ids.includes(x) ? i + 1 : 0)).filter(Boolean)
  const nSec = plan.sections.length
  const error = plan.total > STILLS_MAX ? `At most ${STILLS_MAX} stills at a time` : (!plan.total ? 'No stills' : null)
  const text = `${nSec} section${nSec === 1 ? '' : 's'} · ${plan.total} still${plan.total === 1 ? '' : 's'}`
    + (plan.total ? ` · position${positions.length === 1 ? '' : 's'} ${positionsText(positions)}` : '')
    + (error && plan.total ? ` · ${error}` : '')
  return { total: plan.total, positions, text, error }
}

// The last step / count used, shared by the desktop and the phone (Replace with stills uses it).
export const STILLS_LAST_KEY = 'fpa-stills-last'

export function readLastChoice() {
  try {
    const v = JSON.parse(localStorage.getItem(STILLS_LAST_KEY) || 'null')
    if (v?.count > 0) return { count: Math.trunc(v.count) }
    if (v?.every > 0) return { every: Math.trunc(v.every) }
  } catch { /* no storage: the default */ }
  return { every: STILLS_EVERY_DEFAULT }
}

export function saveLastChoice(section) {
  try {
    localStorage.setItem(STILLS_LAST_KEY, JSON.stringify(section.count != null ? { count: section.count } : { every: section.every }))
  } catch { /* not kept */ }
}

/** One section over the clip's whole trim with the last choice (every 12 frames the first time). */
export function wholeTrim(item, place = 'after') {
  const { inF, outF } = rangeOf(item)
  return { from: inF, to: outF, ...readLastChoice(), place }
}
