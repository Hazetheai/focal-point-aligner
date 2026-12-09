// Clip edits on a phone item, ported from aligner_core (set_video_range,
// _clamp_keyframes_to_trim, add_or_update_keyframe, set_keyframe_ease, delete_keyframe,
// apply_keyframe_place, _sync_display_focal_from_keyframes). Each function returns a patch
// for the item. Frames are indices into the clip's frame table (presentation order).
import {
  DEFAULT_KEYFRAME_EASE, clampPlace, clampPlaceScale, interpolateFromKeyframes, normalizeEase, normalizeKeyframes,
} from '../crop.js'

export const isVideo = (item) => item?.media_kind === 'video'

export function rangeOf(item) {
  const n = Math.max(1, item.frame_count || 1)
  const inF = clampInt(item.in_frame ?? 0, 0, n - 1)
  const outF = clampInt(item.out_frame ?? n - 1, inF, n - 1)
  const work = clampInt(item.work_frame ?? Math.floor(n / 2), inF, outF)
  return { n, inF, outF, work }
}

function clampInt(v, lo, hi) {
  return Math.max(lo, Math.min(hi, Math.round(Number(v) || 0)))
}

const keyOf = (frame, fx, fy, cs, ease, extra = {}) => ({ frame, focal_x: fx, focal_y: fy, crop_scale: clampPlaceScale(cs), ease: normalizeEase(ease), ...extra })

/** Focal / crop_scale shown at the work frame (desktop _sync_display_focal_from_keyframes). */
function displayPatch(kfs, work) {
  const at = interpolateFromKeyframes(kfs, work)
  return at ? { focal_x: at.x, focal_y: at.y, crop_scale: at.cropScale } : {}
}

/** Keep keyframes inside [in, out]; former endpoints move with the trim handles. */
export function clampKeyframesToTrim(raw, oldIn, oldOut, inF, outF) {
  const byFrame = new Map()
  for (const k0 of normalizeKeyframes(raw)) {
    let fr = k0.frame
    if (oldIn != null && fr === oldIn) fr = inF
    else if (oldOut != null && fr === oldOut) fr = outF
    if (fr < inF || fr > outF) continue
    byFrame.set(fr, { ...k0, frame: fr })
  }
  if (byFrame.size) {
    const seed = byFrame.values().next().value
    if (!byFrame.has(inF)) byFrame.set(inF, keyOf(inF, seed.focal_x, seed.focal_y, seed.crop_scale, seed.ease))
    if (!byFrame.has(outF)) {
      const last = byFrame.get(Math.max(...byFrame.keys())) || seed
      byFrame.set(outF, keyOf(outF, last.focal_x, last.focal_y, last.crop_scale, last.ease))
    }
  }
  return normalizeKeyframes([...byFrame.values()]).filter((k) => k.frame >= inF && k.frame <= outF)
}

/** In / Out / playhead (work frame) change. */
export function withRange(item, { in_frame, out_frame, work_frame } = {}) {
  const { n, inF: oldIn, outF: oldOut, work: oldWork } = rangeOf(item)
  let inF = in_frame != null ? clampInt(in_frame, 0, n - 1) : oldIn
  let outF = out_frame != null ? clampInt(out_frame, 0, n - 1) : oldOut
  if (outF < inF) outF = inF
  const work = clampInt(work_frame ?? oldWork, inF, outF)
  const patch = { in_frame: inF, out_frame: outF, work_frame: work }
  if (item.keyframes?.length) {
    patch.keyframes = clampKeyframesToTrim(item.keyframes, oldIn, oldOut, inF, outF)
    Object.assign(patch, displayPatch(patch.keyframes, work))
  }
  return patch
}

/**
 * Focal / scale (and Place position) at `frame`: the first one seeds In and Out (and the
 * frame itself), later ones write the key at `frame` (create=false: only an existing key).
 */
export function upsertKeyframe(item, frame, { focal_x, focal_y, crop_scale, place_x, place_y, ease } = {}, create = true) {
  const { inF, outF } = rangeOf(item)
  const f = clampInt(frame, inF, outF)
  const existing = normalizeKeyframes(item.keyframes)
  const at = interpolateFromKeyframes(existing, f)
  const fx = Number(focal_x ?? at?.x ?? item.focal_x ?? item.width / 2)
  const fy = Number(focal_y ?? at?.y ?? item.focal_y ?? item.height / 2)
  const cs = clampPlaceScale(crop_scale ?? at?.cropScale ?? item.crop_scale ?? 1)
  const place = place_x != null || place_y != null
    ? { place_x: clampPlace(place_x ?? 0.5), place_y: clampPlace(place_y ?? 0.5) } : {}
  const byFrame = new Map(existing.map((k) => [k.frame, { ...k }]))
  const easeV = ease != null ? normalizeEase(ease) : DEFAULT_KEYFRAME_EASE
  if (!existing.length) {
    byFrame.set(inF, keyOf(inF, fx, fy, cs, easeV, place))
    byFrame.set(outF, keyOf(outF, fx, fy, cs, easeV, place))
    if (create && f !== inF && f !== outF) byFrame.set(f, keyOf(f, fx, fy, cs, easeV, place))
  } else {
    if (!byFrame.has(f) && !create && f !== inF && f !== outF) {
      return { focal_x: fx, focal_y: fy, crop_scale: cs }
    }
    const prev = byFrame.get(f) || {}
    const keepPlace = prev.place_x != null ? { place_x: prev.place_x, place_y: prev.place_y } : {}
    byFrame.set(f, keyOf(f, fx, fy, cs, ease != null ? ease : prev.ease ?? easeV, { ...keepPlace, ...place }))
    if (!byFrame.has(inF)) {
      const s = byFrame.get(Math.min(...byFrame.keys()))
      byFrame.set(inF, keyOf(inF, s.focal_x, s.focal_y, s.crop_scale, s.ease))
    }
    if (!byFrame.has(outF)) {
      const s = byFrame.get(Math.max(...byFrame.keys()))
      byFrame.set(outF, keyOf(outF, s.focal_x, s.focal_y, s.crop_scale, s.ease))
    }
  }
  const keyframes = normalizeKeyframes([...byFrame.values()]).filter((k) => k.frame >= inF && k.frame <= outF)
  return { keyframes, focal_x: fx, focal_y: fy, crop_scale: cs, work_frame: f }
}

export function setKeyframeEase(item, frame, ease) {
  const kfs = normalizeKeyframes(item.keyframes).map((k) => (k.frame === frame ? { ...k, ease: normalizeEase(ease) } : k))
  return { keyframes: kfs }
}

/** Remove a mid keyframe (In / Out are the trim handles and stay). */
export function deleteKeyframe(item, frame) {
  const { inF, outF, work } = rangeOf(item)
  if (frame === inF || frame === outF) return null
  const kfs = normalizeKeyframes(item.keyframes).filter((k) => k.frame !== frame)
  return { keyframes: kfs, ...displayPatch(kfs, work) }
}

/** Drop every keyframe (and so the focal) of a clip. */
export const clearKeyframes = () => ({ keyframes: [], focal_x: null, focal_y: null })

/** The item as it looks at `frame`: focal, scale and Place position interpolated. */
export function itemAt(item, frame) {
  if (!isVideo(item) || !item.keyframes?.length) return item
  const at = interpolateFromKeyframes(item.keyframes, frame, { x: item.place_x ?? 0.5, y: item.place_y ?? 0.5 })
  if (!at) return item
  return { ...item, focal_x: at.x, focal_y: at.y, crop_scale: at.cropScale, place_x: at.placeX, place_y: at.placeY }
}

/** Seconds each frame of in..out lasts (the next frame's time; the last one 1/fps). */
export function frameDurations(times, inF, outF, fps) {
  const out = []
  for (let n = inF; n <= outF; n += 1) {
    const d = n + 1 < times.length && n < outF ? times[n + 1] - times[n] : 1 / (fps || 30)
    out.push(d > 0 ? d : 1 / (fps || 30))
  }
  return out
}

/** The trimmed clip's length in seconds. */
export function trimSeconds(item) {
  const { inF, outF } = rangeOf(item)
  const t = item.frame_times
  if (t?.length > outF) return Math.max(0, t[outF] - t[inF]) + 1 / (item.fps || 30)
  return (outF - inF + 1) / (item.fps || 30)
}

/** Place position at `frame` (desktop apply_keyframe_place): written on that key and on keys without one. */
export function withKeyframePlace(item, frame, placeX, placeY) {
  const px = clampPlace(placeX)
  const py = clampPlace(placeY)
  const base = upsertKeyframe(item, frame, {}, true)
  const keyframes = base.keyframes.map((k) => (k.frame === base.work_frame || k.place_x == null ? { ...k, place_x: px, place_y: py } : k))
  return { ...base, keyframes, place_x: px, place_y: py }
}

const KEYED = ['focal_x', 'focal_y', 'crop_scale', 'place_x', 'place_y']

/**
 * An edit made while looking at `frame`, as a patch for the item. For a photo it is the
 * patch itself. For a clip, focal / frame size / Place position go into the keyframe at
 * `frame` (outside the trim they are dropped); framing, flips, trim stay clip-wide.
 * `patch` may be a function of the item as shown at that frame.
 */
export function editAt(item, frame, patch) {
  const shown = isVideo(item) ? itemAt(item, frame) : item
  const p = typeof patch === 'function' ? patch(shown) : patch
  if (!p || !isVideo(item)) return p || {}
  const wide = {}
  const keyed = {}
  for (const [k, v] of Object.entries(p)) (KEYED.includes(k) ? keyed : wide)[k] = v
  if (!Object.keys(keyed).length) return wide
  if (keyed.focal_x === null || keyed.focal_y === null) return { ...wide, ...clearKeyframes() }
  const { inF, outF } = rangeOf(item)
  if (frame < inF || frame > outF) return wide
  const { place_x: px, place_y: py, ...rest } = keyed
  let out = upsertKeyframe(item, frame, rest, true)
  if (px != null || py != null) {
    const placed = withKeyframePlace({ ...item, ...out }, frame, px ?? shown.place_x ?? 0.5, py ?? shown.place_y ?? 0.5)
    out = { ...out, ...placed }
  }
  return { ...wide, ...out }
}
