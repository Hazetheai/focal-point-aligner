// Playing a clip in the desktop app: the engine reads the clip once from start to end and sends its
// frames, smaller than the original, one after another (/media/play); engine/playback.js shows each
// at its time. (Asking for every frame by itself means finding it in the clip each time: 2 to 9 a second.)
import { mediaUrl } from './api.js'
import { playFrames } from './engine/playback.js'

const KEEP = 80e6 // bytes of frames kept, so that a short clip repeats without reading it again
const HEAD = 12 // seconds (8 bytes), length (4 bytes)

/** [seconds, JPEG] for every frame in a reply of /media/play. */
export async function* readFrames(body) {
  const reader = body.getReader()
  let held = new Uint8Array(0)
  try {
    for (;;) {
      const size = held.length >= HEAD ? HEAD + new DataView(held.buffer, held.byteOffset).getUint32(8) : Infinity
      if (held.length >= size) {
        yield [new DataView(held.buffer, held.byteOffset).getFloat64(0), new Blob([held.slice(HEAD, size)], { type: 'image/jpeg' })]
        held = held.subarray(size)
        continue
      }
      const { done, value } = await reader.read()
      if (done) return
      const more = new Uint8Array(held.length + value.length)
      more.set(held)
      more.set(value, held.length)
      held = more
    }
  } finally {
    reader.cancel().catch(() => {})
  }
}

/** A frame that draws like the full-size picture (see `blit`). */
async function decode(blob, img) {
  const bitmap = await createImageBitmap(blob)
  return {
    bitmap, complete: true, naturalWidth: img.width, naturalHeight: img.height,
    kx: bitmap.width / img.width, ky: bitmap.height / img.height,
    close: () => bitmap.close(),
  }
}

/** drawImage with a place in the full-size picture, for pictures and for frames of `playClip`. */
export function blit(ctx, image, x, y, w, h, ...to) {
  if (image.bitmap) ctx.drawImage(image.bitmap, x * image.kx, y * image.ky, w * image.kx, h * image.ky, ...to)
  else ctx.drawImage(image, x, y, w, h, ...to)
}

/** Play a clip's trim over and over from frame `from`, until `signal` aborts. show(frame, image). */
export async function playClip({ img, from, show, signal }) {
  const inF = img.in_frame ?? 0
  const outF = img.out_frame ?? Math.max(0, (img.frame_count || 1) - 1)
  const times = []
  const kept = new Map()
  let bytes = 0

  async function* frames(a, b) {
    let n = a
    for (; n <= b && kept.has(n); n += 1) yield [n, await decode(kept.get(n), img)]
    if (n > b) return
    const res = await fetch(mediaUrl('play', img.id, `?start=${n}&end=${b}&n=${encodeURIComponent(img.filename)}`), { signal })
    if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail || 'This clip could not be read')
    for await (const [time, blob] of readFrames(res.body)) {
      times[n] = time
      if (!kept.has(n) && bytes + blob.size <= KEEP) {
        kept.set(n, blob)
        bytes += blob.size
      }
      yield [n, await decode(blob, img)]
      n += 1
    }
    if (n === a) throw new Error('This clip could not be read')
    times[b] ??= times[n - 1] // a clip that ends before its last frame
  }

  try {
    await playFrames({ frames, times, from: Math.max(inF, Math.min(outF, from ?? inF)), inF, outF, fps: Number(img.fps) || 30, loop: true, show, signal })
  } catch (err) {
    if (!signal.aborted) throw err
  }
}
