// Weave: picks from several clips (single frames or runs of frames) and photos, in one order.
// A weave is a set of its own; while it is edited the picks are a light list, and "Done"
// turns them into the set's items (see store.makeWeave). UI-free, so node can test it.
//
// A pick: {id, kind: 'still' | 'run' | 'single' | 'item' | 'pattern', src, a, b, hold}
//   still   – frame `a` of clip `src`; becomes a JPEG still (from_clip / from_frame / thread)
//   run     – frames a..b of clip `src`; becomes a clip item that shares the master's file
//   single  – photo `src`; becomes a picture that shares the photo's file
//   item    – an item added to the weave set some other way; kept as it is
//   pattern – clips woven by a rule: {id, kind, steps: [{src, n}], reps, clock, runout, starts: {src: frame}};
//             it becomes runs (one per step played, `piece: true`), see patternPieces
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

/** A run of one frame is a still; a still painted out is a run. A pattern's pieces stay runs. */
export function pickKind(p) {
  if (p.kind === 'run' && p.b <= p.a && !p.piece) return 'still'
  return p.kind
}

// ------------------------------------------------------------------ patterns

export const isPattern = (p) => p?.kind === 'pattern'
export const PATTERN_CAP = 300 // pieces one pattern makes at most, as with stills
export const PATTERN_STEPS_MAX = 6
export const PATTERN_STEP_MAX = 24
export const PATTERN_REPS_MAX = 99
export const CLOCKS = ['carry', 'clock']
export const RUNOUTS = ['loop', 'stop', 'skip']

/** A new pattern of `srcs` (clip ids), one frame each, from `starts` ({src: frame}). */
export function newPattern(id, srcs, starts) {
  return { id, kind: 'pattern', steps: srcs.map((src) => ({ src, n: 1 })), reps: 10, clock: 'carry', runout: 'loop', starts: { ...starts } }
}

/**
 * What a pattern plays, frame by frame: [{src, f, step, occ, r}] (`occ` counts the steps played).
 * carry – each clip picks up where it stopped the last time it played;
 * clock – one clock for every clip, like cutting between cameras: a step shows what its clip
 *         has at that moment, so a clip's frames while another plays are passed over.
 * When a clip runs out: loop (back to its start), stop (the pattern ends), skip (it drops out).
 * `frameCount(src)` = the clip's frames (0 = gone: its steps are left out). At most PATTERN_CAP pieces.
 */
export function patternFrames(p, frameCount) {
  const out = []
  const pos = { ...p.starts }
  const gone = {}
  for (const s of p.steps) if (!(frameCount(s.src) > 0)) gone[s.src] = true
  const allGone = () => p.steps.every((s) => gone[s.src])
  let t = 0
  let occ = 0
  let stopped = false
  let capped = false
  outer: for (let r = 0; r < p.reps; r += 1) { // eslint-disable-line no-labels
    for (let si = 0; si < p.steps.length; si += 1) {
      if (allGone()) break outer // eslint-disable-line no-labels
      const s = p.steps[si]
      if (gone[s.src]) continue
      if (occ >= PATTERN_CAP) { capped = true; break outer } // eslint-disable-line no-labels
      const n = frameCount(s.src)
      const start = Math.max(0, Math.min(n - 1, Math.trunc(p.starts[s.src] ?? 0)))
      let emitted = false
      for (let k = 0; k < s.n; k += 1) {
        let f = p.clock === 'clock' ? start + t : (pos[s.src] ?? start)
        if (f > n - 1) {
          if (p.runout === 'stop') { stopped = true; break outer } // eslint-disable-line no-labels
          if (p.runout === 'skip') { gone[s.src] = true; break }
          f = start + ((f - start) % Math.max(1, n - start))
        }
        out.push({ src: s.src, f, step: si, occ, r })
        emitted = true
        pos[s.src] = f + 1
        t += 1
      }
      if (emitted) occ += 1
    }
  }
  return { out, stopped, capped }
}

/**
 * A pattern as the runs it becomes: one per step played (split where a loop wraps), kind
 * 'run' even for one frame. Ids are `<pattern id>~<n>~<src>`, so Done again keeps a piece
 * that is still there (its frames patched) and makes only new ones.
 */
export function patternPieces(p, frameCount) {
  const res = []
  let prev = null
  for (const x of patternFrames(p, frameCount).out) {
    if (prev && prev.occ === x.occ && prev.f + 1 === x.f) res[res.length - 1].b = x.f
    else res.push({ id: `${p.id}~${res.length}~${x.src}`, kind: 'run', piece: true, pattern: p.id, src: x.src, a: x.f, b: x.f, hold: null })
    prev = x
  }
  return res
}

/** The picks with every pattern spelled out as its pieces; `owner[k]` = the index of the pick piece k comes from. */
export function flattenPicks(picks, frameCount) {
  const flat = []
  const owner = []
  picks.forEach((p, i) => {
    const list = isPattern(p) ? patternPieces(p, frameCount) : [p]
    for (const x of list) { flat.push(x); owner.push(i) }
  })
  return { flat, owner }
}

/** "canal1·market2 ×20": a short name for a pattern from its clips' names. */
export function patternLabel(p, nameOf) {
  const short = (src) => stemOf(nameOf(src) || '?').replace(/^(walk|clip|img|mov|video)[_-]/i, '').slice(0, 8)
  return `${p.steps.map((s) => `${short(s.src)}${s.n}`).join('·')} ×${p.reps}`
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

/** The weave's picks from the weave set's items, in its Original order; a pattern's pieces fold back into it. */
export function picksFromItems(ids, items, patterns = {}) {
  const out = []
  const seen = new Set()
  for (const id of ids) {
    const it = items.get(id)
    if (!it || it.weave_master) continue
    const w = it.weave
    if (!w) { out.push(itemPick(it)); continue }
    if (w.pattern && patterns[w.pattern]) {
      if (!seen.has(w.pattern)) { seen.add(w.pattern); out.push(patterns[w.pattern]) }
      continue
    }
    if (w.kind === 'run') {
      const { inF, outF } = rangeOf(it)
      out.push({ id, kind: 'run', src: w.src, a: inF, b: outF, hold: null, ...(w.pattern || w.piece ? { piece: true } : {}) })
    } else {
      out.push({ id, kind: w.kind, src: w.src, a: w.a ?? 0, b: w.a ?? 0, hold: normalizeHold(it.hold_frames) })
    }
  }
  return out
}

const itemPick = (it) => ({ id: it.id, kind: 'item', src: null, a: 0, b: 0, hold: normalizeHold(it.hold_frames) })

/**
 * A weave left without Done keeps its picks as a draft, and Done drops every item that is not among them.
 * So what joins the set outside the Weave screen joins the draft too: behind the pick `afterId`, else at the end.
 */
export function withPicked(set, added, afterId = null) {
  const picks = set.weave?.picks
  if (!picks) return set
  const i = picks.findIndex((p) => p.id === afterId)
  const at = i < 0 ? picks.length : i + 1
  return { ...set, weave: { ...set.weave, picks: [...picks.slice(0, at), ...added.map(itemPick), ...picks.slice(at)] } }
}

/** The draft without the picks of these items (Undo). */
export function withoutPicked(set, ids) {
  const picks = set.weave?.picks
  return picks ? { ...set, weave: { ...set.weave, picks: picks.filter((p) => !ids.includes(p.id)) } } : set
}

/** Seconds a clip's frames a..b last. */
export function runSeconds(clip, a, b) {
  const t = clip.frame_times
  const fps = clip.fps || 30
  if (t?.length > b) return Math.max(0, t[b] - t[a]) + 1 / fps
  return (b - a + 1) / fps
}

/** How long a pick plays, in 60 fps frames (`paceFrames` for a hold left to the pace). */
export function pickTicks(pick, src, paceFrames, sources) {
  if (isPattern(pick)) {
    if (!sources) return paceFrames
    const pieces = patternPieces(pick, (id) => sources(id)?.frame_count || 0)
    return pieces.reduce((n, x) => n + pickTicks(x, sources(x.src), paceFrames), 0) || paceFrames
  }
  if (pickKind(pick) === 'run' && src) return Math.max(1, Math.round(runSeconds(src, pick.a, pick.b) * HOLD_FPS))
  return normalizeHold(pick.hold) || paceFrames
}

/** Tile width in Result: even, or by how long it plays (a pattern: wider when even). */
export function tileWidth(pick, src, sizes, paceFrames, sources) {
  if (sizes !== 'timed') return isPattern(pick) ? EVEN_PX * 2 + 12 : EVEN_PX
  return Math.max(14, pickTicks(pick, src, paceFrames, sources) * TICK_PX)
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
 * So does one that was removed and can still be brought back (`isGone`): when that time ends its id is deleted.
 * Returns {make: {stills, runs, singles, masters}, patch: [{id, run?: [a, b], patch?}], drop, order, ids, patterns}.
 * `ids` maps a pick's id to its item's id when they differ. Patterns are made as their pieces
 * (runs); `patterns` keeps their rules by id, so the weave can fold the pieces back into them.
 */
export function weavePlan(allPicks, items, sources, newId, isGone = () => false) {
  const patterns = Object.fromEntries(allPicks.filter(isPattern).map((p) => [p.id, p]))
  const picks = flattenPicks(allPicks, (id) => sources(id)?.frame_count || 0).flat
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
    const np = made || isGone(p.id) ? { ...p, id: newId() } : { ...p, kind }
    if (np.id !== p.id) ids[p.id] = np.id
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
  return { make, patch, drop, order, ids, patterns }
}

/** "4 picks · 2 runs · 1 pattern · 12.5 s". */
export function weaveSummary(picks, sources, paceFrames) {
  const runs = picks.filter((p) => pickKind(p) === 'run').length
  const pats = picks.filter(isPattern).length
  const ticks = picks.reduce((n, p) => n + pickTicks(p, sources(p.src), paceFrames, sources), 0)
  return `${picks.length} pick${picks.length === 1 ? '' : 's'}${runs ? ` · ${runs} run${runs === 1 ? '' : 's'}` : ''}${pats ? ` · ${pats} pattern${pats === 1 ? '' : 's'}` : ''} · ${(ticks / HOLD_FPS).toFixed(1)} s`
}

export const isWeaveSet = (set) => !!set?.weave
export const isClip = isVideo
