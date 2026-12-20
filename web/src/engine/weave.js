// Weave: picks from several clips (single frames or runs of frames) and photos, in one order.
// A weave is a set of its own; while it is edited the picks are a light list, and "Done"
// turns them into the set's items (see store.makeWeave). UI-free, so node can test it.
//
// A pick: {id, kind: 'still' | 'run' | 'single' | 'item', src, a, b, hold}
//   still  – frame `a` of clip `src`; becomes a JPEG still (from_clip / from_frame / thread)
//   run    – frames a..b of clip `src`; becomes a clip item that shares the master's file
//   single – photo `src`; becomes a picture that shares the photo's file
//   item   – an item added to the weave set some other way; kept as it is
// `hold` = hold_frames (60 fps) for stills and singles, null = the player's pace.
// The pick's id is the id of the item it becomes, so edits made later in Focal stay.

import { DEFAULT_KEYFRAME_EASE, interpolateFromKeyframes, normalizeKeyframes } from '../crop.js'
import { HOLD_FPS, HOLD_STEPS, normalizeHold } from '../hold.js'
import { isVideo, rangeOf } from './clip.js'
import { sectionFrames, stemOf, stillHolds } from './stills.js'

export const TICK_PX = 2 // timed sizes: 2 px per 60 fps frame, 120 px a second
export const EVEN_PX = 60
export const SPLIT_EVERY_MAX = 120

// Fields of a clip / photo that belong to that one item, not to a copy of it.
const OWN = ['id', 'set_id', 'name', 'added', 'color', 'weave', 'weave_master', 'file_id', 'still', 'hold_frames',
  'from_clip', 'from_frame']

export function copyFields(src) {
  const out = { ...src }
  for (const k of OWN) delete out[k]
  return out
}

export const isClipPick = (p) => p.kind === 'still' || p.kind === 'run'

/** A run of one frame is a still; a still painted out is a run. */
export function pickKind(p) {
  if (p.kind === 'run' && p.b <= p.a) return 'still'
  return p.kind
}

/** Keyframes of a run a..b of a clip: the clip's keys inside, plus its look at a and b. */
export function runKeyframes(raw, a, b) {
  const kfs = normalizeKeyframes(raw)
  if (!kfs.length) return []
  const keyAt = (f) => {
    const at = interpolateFromKeyframes(kfs, f)
    const seg = [...kfs].reverse().find((k) => k.frame <= f)
    const k = { frame: f, focal_x: at.x, focal_y: at.y, crop_scale: at.cropScale, ease: seg?.ease || DEFAULT_KEYFRAME_EASE }
    if (kfs.some((x) => x.place_x != null)) Object.assign(k, { place_x: at.placeX, place_y: at.placeY })
    return k
  }
  const inside = kfs.filter((k) => k.frame > a && k.frame < b)
  return normalizeKeyframes([keyAt(a), ...inside, ...(b > a ? [keyAt(b)] : [])])
}

/** The fields a run item starts with: the clip's own, trimmed to a..b. */
export function runFields(clip, a, b) {
  const out = { ...copyFields(clip), media_kind: 'video', in_frame: a, out_frame: b, work_frame: a }
  out.keyframes = runKeyframes(clip.keyframes, a, b)
  if (out.keyframes.length) {
    Object.assign(out, { focal_x: out.keyframes[0].focal_x, focal_y: out.keyframes[0].focal_y, crop_scale: out.keyframes[0].crop_scale })
  }
  return out
}

/** `<stem>__run00600.mov`, unique among `taken` (a Set, updated). */
export function runName(clipName, a, taken) {
  const dot = String(clipName).lastIndexOf('.')
  const ext = dot > 0 ? clipName.slice(dot) : '.mov'
  const base = `${stemOf(clipName)}__run${String(Math.trunc(a)).padStart(5, '0')}`
  let name = `${base}${ext}`
  for (let n = 2; taken.has(name); n += 1) name = `${base}_${n}${ext}`
  taken.add(name)
  return name
}

/**
 * The pick as an item the rest of the app can draw and play. `made` = the item it already
 * became (its later edits show), `src` = the clip / photo it comes from.
 * An unmade still is a one-frame clip marked `still`: it holds like a picture.
 */
export function pickItem(pick, src, made, fileKey) {
  const kind = pickKind(pick)
  if (made && matches(pick, made)) {
    if (kind === 'run') {
      const work = Math.max(pick.a, Math.min(pick.b, made.work_frame ?? pick.a))
      return { ...made, in_frame: pick.a, out_frame: pick.b, work_frame: work }
    }
    return { ...made, hold_frames: pick.hold ?? undefined }
  }
  if (!src) return made || null
  if (kind === 'single' || kind === 'item') return { ...src, id: pick.id, file_id: fileKey(src), hold_frames: pick.hold ?? undefined }
  if (kind === 'run') return { ...src, ...runFields(src, pick.a, pick.b), id: pick.id, file_id: fileKey(src) }
  return {
    ...src, id: pick.id, file_id: fileKey(src), in_frame: pick.a, out_frame: pick.a, work_frame: pick.a,
    still: true, hold_frames: pick.hold ?? undefined,
  }
}

/** Does the made item still stand for this pick (same kind, source and frame)? */
export function matches(pick, made) {
  const kind = pickKind(pick)
  const w = made?.weave
  if (kind === 'item') return !!made
  if (!w || w.kind !== kind || w.src !== pick.src) return false
  if (kind === 'still') return w.a === pick.a
  return true
}

/** The weave's picks from the weave set's items, in its Original order. */
export function picksFromItems(ids, items) {
  const out = []
  for (const id of ids) {
    const it = items.get(id)
    if (!it || it.weave_master) continue
    const w = it.weave
    if (!w) { out.push({ id, kind: 'item', src: null, a: 0, b: 0, hold: normalizeHold(it.hold_frames) }); continue }
    if (w.kind === 'run') {
      const { inF, outF } = rangeOf(it)
      out.push({ id, kind: 'run', src: w.src, a: inF, b: outF, hold: null })
    } else {
      out.push({ id, kind: w.kind, src: w.src, a: w.a ?? 0, b: w.a ?? 0, hold: normalizeHold(it.hold_frames) })
    }
  }
  return out
}

/** Seconds a clip's frames a..b last. */
export function runSeconds(clip, a, b) {
  const t = clip.frame_times
  const fps = clip.fps || 30
  if (t?.length > b) return Math.max(0, t[b] - t[a]) + 1 / fps
  return (b - a + 1) / fps
}

/** How long a pick plays, in 60 fps frames (`paceFrames` for a hold left to the pace). */
export function pickTicks(pick, src, paceFrames) {
  if (pickKind(pick) === 'run' && src) return Math.max(1, Math.round(runSeconds(src, pick.a, pick.b) * HOLD_FPS))
  return normalizeHold(pick.hold) || paceFrames
}

/** Tile width in Result: even, or by how long it plays. */
export function tileWidth(pick, src, sizes, paceFrames) {
  if (sizes !== 'timed') return EVEN_PX
  return Math.max(14, pickTicks(pick, src, paceFrames) * TICK_PX)
}

/** Pixels per clip frame when a run is painted out in Result (its own speed at TICK_PX). */
export const pxPerFrame = (src) => Math.max(2, (HOLD_FPS / (src?.fps || 30)) * TICK_PX)

/** Where a new pick goes: before or after the selected one (or at the end). */
export function insertIndex(count, sel, place) {
  if (!count || sel == null || sel < 0) return count
  return place === 'before' ? Math.min(sel, count) : Math.min(sel + 1, count)
}

/** A run cut into stills every `every` frames; with the clip's timing each holds until the next. */
export function splitRun(pick, src, every, clipTiming, newId) {
  const section = { from: pick.a, to: pick.b, every: Math.max(1, Math.trunc(every)) }
  const frames = sectionFrames(section)
  const holds = clipTiming ? stillHolds(section, frames, src?.fps) : frames.map(() => null)
  return frames.map((f, k) => ({ id: newId(), kind: 'still', src: pick.src, a: f, b: f, hold: holds[k] }))
}

/** The next hold step up or down (null = the pace; stepping down from the shortest gives the pace back). */
export function stepHold(hold, dir, paceFrames) {
  const cur = normalizeHold(hold) ?? paceFrames
  let i = HOLD_STEPS.findIndex((v) => v >= cur)
  if (i < 0) i = HOLD_STEPS.length - 1
  if (dir > 0) return HOLD_STEPS[Math.min(HOLD_STEPS.length - 1, HOLD_STEPS[i] > cur ? i : i + 1)]
  const lower = [...HOLD_STEPS].reverse().find((v) => v < cur)
  return lower ?? HOLD_STEPS[0]
}

/**
 * What "Done" has to do to the weave set: which items to make, which to change, which go.
 * `items` = the weave set's items (Map), `sources(id)` = the source clip / photo.
 * A pick whose item no longer stands for it (another kind or frame) is made again under a
 * new id (`newId`), so an item and its file are never overwritten in place.
 * Returns {make: {stills, runs, singles, masters}, patch: [{id, run?: [a, b], patch?}], drop, order, ids}.
 * `ids` maps a pick's id to its item's id when they differ.
 */
export function weavePlan(picks, items, sources, newId) {
  const make = { stills: [], runs: [], singles: [], masters: [] }
  const patch = []
  const keep = new Set()
  const order = []
  const ids = {}
  for (const p of picks) {
    const kind = pickKind(p)
    const made = items.get(p.id)
    if (kind === 'item') {
      if (made) { keep.add(p.id); order.push(p.id) }
      continue
    }
    if (made && matches(p, made)) {
      keep.add(p.id)
      order.push(p.id)
      if (kind === 'run') {
        const { inF, outF } = rangeOf(made)
        if (inF !== p.a || outF !== p.b) patch.push({ id: p.id, run: [p.a, p.b] })
      } else if ((normalizeHold(made.hold_frames) ?? null) !== (normalizeHold(p.hold) ?? null)) {
        patch.push({ id: p.id, patch: { hold_frames: normalizeHold(p.hold) ?? undefined } })
      }
      continue
    }
    if (!sources(p.src)) continue // its source is gone and it was never made
    const np = made ? { ...p, id: newId() } : { ...p, kind }
    if (made) ids[p.id] = np.id
    order.push(np.id)
    if (kind === 'still') make.stills.push({ ...np, kind })
    else if (kind === 'run') make.runs.push({ ...np, kind })
    else make.singles.push({ ...np, kind })
  }
  // A master per clip a still or run comes from: there for Montage to let it run on.
  const inOrder = new Set(order)
  const used = new Set(picks.filter((p) => isClipPick(p) && inOrder.has(ids[p.id] || p.id)).map((p) => p.src))
  const masters = new Map()
  for (const it of items.values()) if (it.weave_master && it.weave?.src) masters.set(it.weave.src, it.id)
  for (const src of used) if (!masters.has(src) && sources(src)) make.masters.push(src)
  for (const [src, id] of masters) if (used.has(src)) keep.add(id)
  const drop = [...items.keys()].filter((id) => !keep.has(id))
  return { make, patch, drop, order, ids }
}

/** "4 picks · 2 runs · 12.5 s". */
export function weaveSummary(picks, sources, paceFrames) {
  const runs = picks.filter((p) => pickKind(p) === 'run').length
  const ticks = picks.reduce((n, p) => n + pickTicks(p, sources(p.src), paceFrames), 0)
  return `${picks.length} pick${picks.length === 1 ? '' : 's'}${runs ? ` · ${runs} run${runs === 1 ? '' : 's'}` : ''} · ${(ticks / HOLD_FPS).toFixed(1)} s`
}

export const isWeaveSet = (set) => !!set?.weave
export const isClip = isVideo
