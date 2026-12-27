export const DEFAULT_MAX_ZOOM = 3.0
export const DEFAULT_CROP_SCALE = 1.0
export const MIN_CROP_SCALE = 0.05
export const MAX_CROP_SCALE = 8.0

// ---------------------------------------------------------------- Place framing
// Port of aligner_core's Place helpers: the focal is an anchor that lands at
// (placeX, placeY) of the canvas; the image is scaled by s = s0 / cropScale around it;
// canvas pixels it does not cover are transparent.
export const MAX_PLACE_SCALE = 64.0
export const PLACE_RANGE = [-1, 2]

export function normalizeFraming(value) {
  return String(value || '').trim().toLowerCase() === 'place' ? 'place' : 'fill'
}

export function clampPlaceScale(cropScale) {
  const value = Number(cropScale)
  if (!Number.isFinite(value)) return DEFAULT_CROP_SCALE
  return Math.min(MAX_PLACE_SCALE, Math.max(MIN_CROP_SCALE, value))
}

export function clampPlace(value, fallback = 0.5) {
  const v = Number(value)
  if (!Number.isFinite(v)) return fallback
  return Math.min(PLACE_RANGE[1], Math.max(PLACE_RANGE[0], v))
}

/** Source px -> canvas px. */
export function placeScale(origW, origH, targetW, targetH, cropScale = DEFAULT_CROP_SCALE) {
  const cover = origW && origH ? Math.max(targetW / origW, targetH / origH) : 1
  return Math.max(1, cover) / clampPlaceScale(cropScale)
}

/** cropScale that gives canvas scale `scale`. */
export function placeCropScaleFor(origW, origH, targetW, targetH, scale) {
  const cover = origW && origH ? Math.max(targetW / origW, targetH / origH) : 1
  return clampPlaceScale(Math.max(1, cover) / Math.max(scale, 1e-9))
}

/** cropScale for 'fit' (whole visible image inside), 'fill' (cover) or '1:1'. */
export function placePresetCropScale(preset, origW, origH, targetW, targetH, trim = null) {
  const vw = trim ? trim[2] : origW
  const vh = trim ? trim[3] : origH
  let s = 1
  if (preset === 'fit') s = Math.min(targetW / vw, targetH / vh)
  else if (preset === 'fill') s = Math.max(targetW / vw, targetH / vh)
  return placeCropScaleFor(origW, origH, targetW, targetH, s)
}

/** Source rect { x, y, w, h } that maps onto the whole canvas (may extend past the image). */
export function computePlaceRect(focalX, focalY, origW, origH, targetW, targetH,
  cropScale = DEFAULT_CROP_SCALE, placeX = 0.5, placeY = 0.5) {
  if (!(origW > 0 && origH > 0 && targetW > 0 && targetH > 0)) return { x: 0, y: 0, w: 1, h: 1 }
  const fx = Math.max(0, Math.min(focalX, origW))
  const fy = Math.max(0, Math.min(focalY, origH))
  const s = placeScale(origW, origH, targetW, targetH, cropScale)
  const w = targetW / s
  const h = targetH / s
  return { x: fx - clampPlace(placeX) * w, y: fy - clampPlace(placeY) * h, w, h }
}

/** Trim rect in flipped image space (stored unflipped, like focals). */
export function flipTrim(trim, origW, origH, flipH = false, flipV = false) {
  if (!trim) return null
  let [x, y, w, h] = trim
  if (flipH) x = origW - (x + w)
  if (flipV) y = origH - (y + h)
  return [x, y, w, h]
}

export function clampCropScale(cropScale) {
  const value = Number(cropScale)
  if (!Number.isFinite(value)) return DEFAULT_CROP_SCALE
  return Math.min(MAX_CROP_SCALE, Math.max(MIN_CROP_SCALE, value))
}

function cropScales(focalX, focalY, origW, origH, targetW, targetH, cropScale) {
  const eps = 1e-6
  const fx = Math.max(eps, Math.min(focalX, origW - eps))
  const fy = Math.max(eps, Math.min(focalY, origH - eps))
  const aspect = targetH ? targetW / targetH : 1
  const maxHalfW = Math.min(fx, origW - fx)
  const maxHalfH = Math.min(fy, origH - fy)
  let hFit = 2 * Math.min(maxHalfH, maxHalfW / aspect)
  hFit = Math.max(1, Math.min(hFit, origH))
  let wFit = hFit * aspect
  if (wFit > origW) {
    wFit = origW
    hFit = wFit / aspect
  }

  const cover = Math.max(targetW / origW, targetH / origH)
  const s0 = Math.max(1, cover)
  const sFit = Math.max(targetW / wFit, targetH / hFit)
  const scaleFactor = clampCropScale(cropScale)
  let sReq = s0 / scaleFactor
  const sMax = s0 / MIN_CROP_SCALE
  sReq = Math.max(s0 / MAX_CROP_SCALE, Math.min(sReq, sMax))
  const sEff = Math.max(sReq, sFit)
  return { fx, fy, s0, sReq, sEff, wFit, hFit }
}

/**
 * If edge cover forces magnification beyond the requested crop_scale, bake that
 * into crop_scale so panning back to center keeps the same zoom.
 */
export function bakeCropScale(focalX, focalY, origW, origH, targetW, targetH, cropScale) {
  if (!origW || !origH || !targetW || !targetH) return clampCropScale(cropScale)
  const { s0, sReq, sEff } = cropScales(
    focalX, focalY, origW, origH, targetW, targetH, cropScale,
  )
  if (sEff <= sReq + 1e-9) return clampCropScale(cropScale)
  return clampCropScale(s0 / sEff)
}

/** Effective magnification vs base framing (1 = crop_scale 1 at a center-friendly focal). */
export function zoomFactor(focalX, focalY, origW, origH, targetW, targetH, cropScale) {
  if (!origW || !origH || !targetW || !targetH) return 1
  const { s0, sEff } = cropScales(
    focalX, focalY, origW, origH, targetW, targetH, cropScale,
  )
  if (!s0) return 1
  return sEff / s0
}

/** Port of aligner_core.compute_crop_frame — requested box; may leave the image. */
export function computeCropFrame(focalX, focalY, origW, origH, targetW, targetH, cropScale = DEFAULT_CROP_SCALE) {
  if (!origW || !origH || !targetW || !targetH) {
    return { x: 0, y: 0, w: 1, h: 1 }
  }
  const { fx, fy, sReq } = cropScales(focalX, focalY, origW, origH, targetW, targetH, cropScale)
  const w = Math.max(1, targetW / sReq)
  const h = Math.max(1, targetH / sReq)
  return {
    x: Math.round(fx - w / 2),
    y: Math.round(fy - h / 2),
    w: Math.round(w),
    h: Math.round(h),
  }
}

/** Port of aligner_core.compute_crop — effective in-bounds sample for Preview/export. */
export function computeCrop(focalX, focalY, origW, origH, targetW, targetH, cropScale = DEFAULT_CROP_SCALE) {
  if (!origW || !origH || !targetW || !targetH) {
    return { x: 0, y: 0, w: 1, h: 1 }
  }
  const { fx, fy, sEff, wFit, hFit } = cropScales(
    focalX, focalY, origW, origH, targetW, targetH, cropScale,
  )
  let w = Math.max(1, targetW / sEff)
  let h = Math.max(1, targetH / sEff)
  if (w > wFit + 1e-6 || h > hFit + 1e-6) {
    w = wFit
    h = hFit
  }
  let x = fx - w / 2
  let y = fy - h / 2
  x = Math.min(Math.max(x, 0), Math.max(0, origW - w))
  y = Math.min(Math.max(y, 0), Math.max(0, origH - h))
  return {
    x: Math.round(x),
    y: Math.round(y),
    w: Math.round(w),
    h: Math.round(h),
  }
}

/** Port of aligner_core.crop_to_widget. */
export function cropToWidget(cropX, cropY, cropW, cropH, dispW, dispH, origW, origH) {
  const sx = origW ? dispW / origW : 1
  const sy = origH ? dispH / origH : 1
  return {
    x: cropX * sx,
    y: cropY * sy,
    w: cropW * sx,
    h: cropH * sy,
  }
}

export function targetForMode(session) {
  const landscape = session?.alignment_mode !== 'portrait'
  return landscape
    ? { w: session.target_width, h: session.target_height }
    : { w: session.target_height, h: session.target_width }
}

/** Multiplicative wheel helper for crop_scale. deltaY < 0 zooms in (smaller box). */
export function nudgeCropScale(cropScale, deltaY, factor = 1.08) {
  const next = deltaY < 0 ? cropScale / factor : cropScale * factor
  return clampCropScale(next)
}

/** Map unflipped focal into flipped space.
 * flipH = Flip Y (left ↔ right); flipV = Flip X (upside down).
 */
export function transformFocalForFlips(fx, fy, width, height, flipH = false, flipV = false) {
  let x = Number(fx)
  let y = Number(fy)
  if (flipH) x = (Number(width) - 1) - x
  if (flipV) y = (Number(height) - 1) - y
  return { x, y }
}

/**
 * Map a crop rect computed in flipped space back onto the unflipped source bitmap
 * (Preview draws from the original JPEG without applying canvas transforms).
 */
export function sourceCropForFlips(crop, width, height, flipH = false, flipV = false) {
  if (!crop) return { x: 0, y: 0, w: 1, h: 1 }
  return {
    x: flipH ? Number(width) - crop.x - crop.w : crop.x,
    y: flipV ? Number(height) - crop.y - crop.h : crop.y,
    w: crop.w,
    h: crop.h,
  }
}

/** Draw a rule-of-thirds grid into a canvas context. */
export function drawRuleOfThirds(ctx, width, height, { color = 'rgba(255,255,255,0.85)', lineWidth = 2 } = {}) {
  if (!width || !height) return
  ctx.save()
  // Soft shadow behind lines for contrast on light/dark regions
  ctx.strokeStyle = 'rgba(0, 0, 0, 0.45)'
  ctx.lineWidth = lineWidth + 2
  ctx.beginPath()
  for (const t of [1 / 3, 2 / 3]) {
    const x = width * t
    const y = height * t
    ctx.moveTo(x, 0)
    ctx.lineTo(x, height)
    ctx.moveTo(0, y)
    ctx.lineTo(width, y)
  }
  ctx.stroke()
  ctx.strokeStyle = color
  ctx.lineWidth = lineWidth
  ctx.beginPath()
  for (const t of [1 / 3, 2 / 3]) {
    const x = width * t
    const y = height * t
    ctx.moveTo(x, 0)
    ctx.lineTo(x, height)
    ctx.moveTo(0, y)
    ctx.lineTo(width, y)
  }
  ctx.stroke()
  ctx.restore()
}

/**
 * Draw a B&W composition mask into a destination rect.
 * White (or inverted) regions are filled with a translucent guide color.
 * `fit`: 'contain' | 'cover' — keep mask aspect ratio, centered in the box.
 */
export function drawCompositionMask(ctx, maskImage, dx, dy, dw, dh, {
  invert = false,
  opacity = 0.5,
  color = '255, 220, 60',
  fit = 'contain',
} = {}) {
  if (!maskImage || !dw || !dh) return
  const tw = Math.max(1, Math.round(dw))
  const th = Math.max(1, Math.round(dh))
  const mw = maskImage.naturalWidth || maskImage.width || 0
  const mh = maskImage.naturalHeight || maskImage.height || 0
  if (!mw || !mh) return

  const scale = fit === 'cover'
    ? Math.max(tw / mw, th / mh)
    : Math.min(tw / mw, th / mh)
  const rw = mw * scale
  const rh = mh * scale
  const ox = (tw - rw) / 2
  const oy = (th - rh) / 2

  const off = document.createElement('canvas')
  off.width = tw
  off.height = th
  const octx = off.getContext('2d')
  octx.clearRect(0, 0, tw, th)
  octx.drawImage(maskImage, ox, oy, rw, rh)
  const imageData = octx.getImageData(0, 0, tw, th)
  const data = imageData.data
  const alpha = Math.round(Math.max(0, Math.min(1, opacity)) * 255)
  const [r, g, b] = color.split(',').map((v) => Number(v.trim()))
  for (let i = 0; i < data.length; i += 4) {
    if (data[i + 3] < 8) {
      data[i + 3] = 0
      continue
    }
    const lum = (data[i] + data[i + 1] + data[i + 2]) / 3
    const on = invert ? lum < 128 : lum >= 128
    if (on) {
      data[i] = r
      data[i + 1] = g
      data[i + 2] = b
      data[i + 3] = alpha
    } else {
      data[i + 3] = 0
    }
  }
  octx.putImageData(imageData, 0, 0)
  ctx.save()
  ctx.drawImage(off, dx, dy, dw, dh)
  ctx.restore()
}

export const KEYFRAME_EASES = ['linear', 'ease-in', 'ease-out', 'ease-in-out']
export const DEFAULT_KEYFRAME_EASE = 'ease-in-out'

export function normalizeEase(ease) {
  const e = String(ease || DEFAULT_KEYFRAME_EASE).toLowerCase().trim()
  return KEYFRAME_EASES.includes(e) ? e : DEFAULT_KEYFRAME_EASE
}

export function applyEase(t, ease = DEFAULT_KEYFRAME_EASE) {
  const x = Math.max(0, Math.min(1, Number(t) || 0))
  const e = normalizeEase(ease)
  if (e === 'linear') return x
  if (e === 'ease-in') return x * x
  if (e === 'ease-out') return 1 - (1 - x) * (1 - x)
  if (x < 0.5) return 2 * x * x
  return 1 - ((-2 * x + 2) ** 2) / 2
}

export function normalizeKeyframes(raw) {
  const byFrame = new Map()
  for (const item of raw || []) {
    if (!item || item.frame == null) continue
    const frame = Math.round(Number(item.frame))
    if (!Number.isFinite(frame)) continue
    const fx = Number(item.focal_x)
    const fy = Number(item.focal_y)
    if (!Number.isFinite(fx) || !Number.isFinite(fy)) continue
    const kf = {
      frame,
      focal_x: fx,
      focal_y: fy,
      crop_scale: clampPlaceScale(item.crop_scale ?? DEFAULT_CROP_SCALE),
      ease: normalizeEase(item.ease),
    }
    if (item.place_x != null || item.place_y != null) {
      kf.place_x = clampPlace(item.place_x ?? 0.5)
      kf.place_y = clampPlace(item.place_y ?? 0.5)
    }
    byFrame.set(frame, kf)
  }
  return [...byFrame.values()].sort((a, b) => a.frame - b.frame)
}

/**
 * Return { x, y, cropScale, placeX, placeY } at frame from keyframes, or null.
 * Keys without a place use `placeDefault` ({ x, y }, default 0.5/0.5).
 */
export function interpolateFromKeyframes(keyframes, frame, placeDefault = { x: 0.5, y: 0.5 }) {
  const kfs = normalizeKeyframes(keyframes)
  if (!kfs.length) return null
  const px = (k) => k.place_x ?? placeDefault.x
  const py = (k) => k.place_y ?? placeDefault.y
  const at = (k) => ({ x: k.focal_x, y: k.focal_y, cropScale: k.crop_scale, placeX: px(k), placeY: py(k) })
  const f = Math.round(Number(frame) || 0)
  if (f <= kfs[0].frame) return at(kfs[0])
  if (f >= kfs[kfs.length - 1].frame) return at(kfs[kfs.length - 1])
  for (let i = 0; i < kfs.length - 1; i += 1) {
    const a = kfs[i]
    const b = kfs[i + 1]
    if (a.frame <= f && f <= b.frame) {
      const span = Math.max(1, b.frame - a.frame)
      const t = applyEase((f - a.frame) / span, a.ease)
      return {
        x: a.focal_x + (b.focal_x - a.focal_x) * t,
        y: a.focal_y + (b.focal_y - a.focal_y) * t,
        cropScale: clampPlaceScale(a.crop_scale + (b.crop_scale - a.crop_scale) * t),
        placeX: px(a) + (px(b) - px(a)) * t,
        placeY: py(a) + (py(b) - py(a)) * t,
      }
    }
  }
  return at(kfs[kfs.length - 1])
}

/**
 * The saved framing of an item as it is shown: a clip with keyframes has the one of the frame at its
 * playhead (its own `focal` may still be that of an earlier playhead), anything else its focal and scale.
 */
export function savedFraming(img) {
  const placeX = clampPlace(img?.place_x)
  const placeY = clampPlace(img?.place_y)
  return interpolateFromKeyframes(img?.keyframes, img?.work_frame ?? 0, { x: placeX, y: placeY }) || {
    x: img?.focal?.[0] ?? (img?.width || 0) / 2,
    y: img?.focal?.[1] ?? (img?.height || 0) / 2,
    cropScale: img?.crop_scale ?? DEFAULT_CROP_SCALE,
    placeX,
    placeY,
  }
}

/**
 * Where a clip on Preview stops when it is paused: at the frame it reached, and the chosen keyframe is let go
 * (its crop belongs to its own frame). With unsaved changes on that keyframe it goes back there and keeps them.
 */
export function pauseAt({ playFrame, workFrame, selected, unsaved }) {
  if (unsaved && selected != null) return { frame: selected, selected }
  return { frame: playFrame ?? workFrame ?? 0, selected: null }
}
