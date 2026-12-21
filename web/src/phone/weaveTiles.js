// Small pictures for the Weave screen: filmstrip tiles and Result tiles. A clip frame is decoded
// at 512 px (shared with the preview's reader), shrunk to TILE_SIDE and kept; requests run one
// at a time, newest first, and a tile nobody shows any more is skipped.
import { useEffect, useRef, useState } from 'react'
import * as db from '../engine/db.js'
import { isVideo } from '../engine/clip.js'
import { frameBitmap, holdBitmap, thumbBitmap, workBitmap } from './store.js'

export const READ_SIDE = 512
const TILE_SIDE = 200
const KEEP = 400

const cache = new Map() // key -> {p, want, bmp}
const queue = []
let busy = false

async function shrink(big) {
  const k = Math.min(1, TILE_SIDE / Math.max(big.width, big.height))
  if (k >= 1) return createImageBitmap(big)
  return createImageBitmap(big, {
    resizeWidth: Math.max(1, Math.round(big.width * k)), resizeHeight: Math.max(1, Math.round(big.height * k)), resizeQuality: 'medium',
  })
}

async function pump() {
  if (busy) return
  busy = true
  try {
    while (queue.length) {
      const job = queue.pop()
      if (job.entry.want <= 0) { cache.delete(job.key); job.resolve(null); continue }
      try {
        const big = await frameBitmap(job.item, job.frame, READ_SIDE)
        const release = holdBitmap(big)
        const small = big?.width ? await shrink(big) : null
        release()
        // Nothing read (a frame let go of while it was copied): forget it so it is asked again.
        if (!small) cache.delete(job.key)
        job.entry.bmp = small
        job.resolve(small)
      } catch {
        cache.delete(job.key)
        job.resolve(null)
      }
    }
  } finally {
    busy = false
  }
  // Keep the newest KEEP tiles; let go of old ones nobody shows.
  if (cache.size > KEEP) {
    for (const [k, e] of cache) {
      if (cache.size <= KEEP) break
      if (e.want > 0 || !e.bmp) continue
      cache.delete(k)
      e.bmp.close?.()
    }
  }
}

/** Ask for frame `frame` of a clip as a tile: {p, release}. */
function requestTile(item, frame) {
  const key = `${db.fileKey(item)}@${frame}`
  let entry = cache.get(key)
  if (!entry) {
    let resolve
    entry = { p: new Promise((r) => { resolve = r }), want: 0, bmp: null }
    cache.set(key, entry)
    queue.push({ key, entry, item, frame, resolve })
    queueMicrotask(pump)
  } else {
    cache.delete(key)
    cache.set(key, entry) // most recent last
  }
  entry.want += 1
  let done = false
  return { p: entry.p, release: () => { if (!done) { done = true; entry.want -= 1 } } }
}

/** A picture's small bitmap: its thumbnail (the source's, for a pick not made yet). */
function photoTile(item) {
  return thumbBitmap(db.fileKey(item)).then((b) => b || thumbBitmap(item.id))
}

/** Bitmap for a tile of `item` at `frame` (a clip) or the picture itself; null while it loads. */
export function useTile(item, frame) {
  const [got, setGot] = useState(null)
  const video = isVideo(item)
  const key = item ? (video ? `${db.fileKey(item)}@${frame}` : `p:${item.id}`) : ''
  useEffect(() => {
    if (!key) return undefined
    let alive = true
    if (!video) {
      photoTile(item).then((b) => { if (alive) setGot({ key, b }) }).catch(() => {})
      return () => { alive = false }
    }
    let r = null
    let tries = 0
    const ask = () => {
      r = requestTile(item, frame)
      const mine = r
      mine.p.then((b) => {
        if (!alive) return
        if (b) { setGot({ key, b }); return }
        // Not read: try again a little later (a busy reader, a frame let go of meanwhile).
        mine.release()
        tries += 1
        if (tries < 4) setTimeout(() => { if (alive) ask() }, 400 * tries)
      })
    }
    ask()
    return () => { alive = false; r?.release() }
    // key covers the item's file and the frame
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return got?.key === key && got.b?.width ? got.b : null
}

/**
 * The preview's picture: frame `frame` of a clip at READ_SIDE, or a photo's working copy.
 * Only the newest request is loaded; the last picture stays up meanwhile. Returns
 * {bmp, item, frame} as loaded together, so the drawing matches the picture.
 */
export function useLatestFrame(item, frame) {
  const [shown, setShown] = useState(null)
  const want = useRef(null)
  const busyRef = useRef(false)
  const release = useRef(null)
  const key = item ? `${db.fileKey(item)}|${isVideo(item) ? frame : 'p'}|${item.id}` : ''
  useEffect(() => {
    if (!item) return
    want.current = { item, frame }
    const kick = async () => {
      if (busyRef.current) return
      busyRef.current = true
      try {
        while (want.current) {
          const w = want.current
          want.current = null
          const b = await (isVideo(w.item) ? frameBitmap(w.item, w.frame, READ_SIDE) : workBitmap(w.item)).catch(() => null)
          if (!b?.width) continue
          const prev = release.current
          release.current = holdBitmap(b)
          prev?.()
          setShown({ bmp: b, item: w.item, frame: w.frame })
        }
      } finally {
        busyRef.current = false
      }
    }
    kick()
    // key covers the item, its file and the frame
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  useEffect(() => () => { release.current?.(); release.current = null }, [])
  return shown
}

/** Draw `bmp` into a canvas so it covers w×h (centre crop). */
export function drawCover(canvas, bmp, w, h) {
  const dpr = Math.min(2, window.devicePixelRatio || 1)
  canvas.width = Math.max(1, Math.round(w * dpr))
  canvas.height = Math.max(1, Math.round(h * dpr))
  const ctx = canvas.getContext('2d')
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  if (!bmp?.width) return
  const k = Math.max(canvas.width / bmp.width, canvas.height / bmp.height)
  const sw = canvas.width / k
  const sh = canvas.height / k
  ctx.drawImage(bmp, (bmp.width - sw) / 2, (bmp.height - sh) / 2, sw, sh, 0, 0, canvas.width, canvas.height)
}
