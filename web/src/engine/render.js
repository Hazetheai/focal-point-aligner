// Draw an item's aligned frame (Fill or Place) into a canvas: the browser side of
// aligner_core.render_framed. All math is in original (oriented) pixels via crop.js;
// `source` may be a smaller working copy (its size / the item's size scales the rects).

import {
  clampPlace,
  computeCrop,
  computePlaceRect,
  normalizeFraming,
  sourceCropForFlips,
  transformFocalForFlips,
} from '../crop.js'

/** Focal of an item, or the centre when unset (display only; never saved). */
export function focalOf(item) {
  if (item.focal_x != null && item.focal_y != null) return [item.focal_x, item.focal_y]
  return [item.width / 2, item.height / 2]
}

export function framingOf(item, set) {
  return normalizeFraming(item.framing || set?.default_framing)
}

function mirror(ctx, w, h, flipH, flipV) {
  if (flipH) { ctx.translate(w, 0); ctx.scale(-1, 1) }
  if (flipV) { ctx.translate(0, h); ctx.scale(1, -1) }
}

/**
 * Draw into ctx at 0,0 size w×h (the canvas may be the target size or a display size
 * with the same aspect). `tw, th` = target size the framing is computed for.
 */
export function drawFramed(ctx, source, item, set, tw, th, w = tw, h = th) {
  // A closed bitmap (or an image not loaded yet) has no size, and drawing it throws.
  if (!(source?.width || source?.naturalWidth)) return
  const W = item.width
  const H = item.height
  const k = (source.width || source.naturalWidth) / W
  const [fx, fy] = focalOf(item)
  const flipH = !!item.flip_h
  const flipV = !!item.flip_v
  ctx.save()
  ctx.imageSmoothingEnabled = true
  ctx.imageSmoothingQuality = 'high'
  ctx.clearRect(0, 0, w, h)
  mirror(ctx, w, h, flipH, flipV)
  if (framingOf(item, set) === 'place') {
    // Unflipped focal + place mirrored on flipped axes, under a mirrored context.
    const px = clampPlace(item.place_x ?? 0.5)
    const py = clampPlace(item.place_y ?? 0.5)
    const rect = computePlaceRect(fx, fy, W, H, tw, th, item.crop_scale ?? 1,
      flipH ? 1 - px : px, flipV ? 1 - py : py)
    const s = w / rect.w
    const [rx, ry, rw, rh] = item.trim || [0, 0, W, H]
    ctx.drawImage(source, rx * k, ry * k, rw * k, rh * k,
      (rx - rect.x) * s, (ry - rect.y) * s, rw * s, rh * s)
  } else {
    const f = transformFocalForFlips(fx, fy, W, H, flipH, flipV)
    const crop = sourceCropForFlips(computeCrop(f.x, f.y, W, H, tw, th, item.crop_scale ?? 1), W, H, flipH, flipV)
    ctx.drawImage(source, crop.x * k, crop.y * k, crop.w * k, crop.h * k, 0, 0, w, h)
  }
  ctx.restore()
}

/** A canvas of the aligned frame at w×h (default: the target size). */
export function renderFramed(source, item, set, tw, th, w = tw, h = th) {
  const canvas = document.createElement('canvas')
  canvas.width = Math.max(1, Math.round(w))
  canvas.height = Math.max(1, Math.round(h))
  drawFramed(canvas.getContext('2d'), source, item, set, tw, th, canvas.width, canvas.height)
  return canvas
}

export function canvasBlob(canvas, type = 'image/jpeg', quality = 0.92) {
  return new Promise((resolve, reject) => {
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('Could not encode the picture'))), type, quality)
  })
}

/** Decode a blob, EXIF rotation applied, optionally scaled so the long side ≤ maxSide. */
export async function decode(blob, maxSide = 0) {
  const full = await createImageBitmap(blob, { imageOrientation: 'from-image' })
  if (!maxSide || Math.max(full.width, full.height) <= maxSide) return full
  const k = maxSide / Math.max(full.width, full.height)
  const w = Math.max(1, Math.round(full.width * k))
  const h = Math.max(1, Math.round(full.height * k))
  try {
    const small = await createImageBitmap(full, { resizeWidth: w, resizeHeight: h, resizeQuality: 'high' })
    full.close()
    return small
  } catch {
    const c = document.createElement('canvas')
    c.width = w
    c.height = h
    const ctx = c.getContext('2d')
    ctx.imageSmoothingQuality = 'high'
    ctx.drawImage(full, 0, 0, w, h)
    full.close()
    return createImageBitmap(c)
  }
}
