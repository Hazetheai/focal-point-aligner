// MP4 writing: the sequence (one video frame per still, lasting that still's hold; a clip's
// trimmed frames at their own timing) and aligned clips. Variable frame rate, like iPhone
// camera clips; H.264 (HEVC when H.264 cannot take the size).
// WebCodecs encodes, Mediabunny writes the MP4.
import { BufferTarget, CanvasSource, Mp4OutputFormat, Output, QUALITY_HIGH, canEncodeVideo } from 'mediabunny'

export const VIDEO_MAX = 3840 // long side, px (H.264 hardware encoders stop around 4K)

/** Video size for a target: long side ≤ VIDEO_MAX, both sides even (4:2:0). */
export function videoSize(tw, th) {
  const k = Math.min(1, VIDEO_MAX / Math.max(tw, th))
  const even = (v) => Math.max(2, 2 * Math.floor((v * k) / 2))
  return { width: even(tw), height: even(th) }
}

export async function pickCodec(width, height) {
  for (const codec of ['avc', 'hevc']) {
    try {
      if (await canEncodeVideo(codec, { width, height })) return codec
    } catch { /* not this one */ }
  }
  return null
}

/**
 * Encode what `produce(add)` paints on `canvas` into an MP4 Blob: after painting a frame,
 * `await add(seconds, key)` adds it for that long (key = start a new key frame there).
 * `frameRate` (optional) rounds timestamps to that rate; leave it out for clips, whose own
 * timing is kept as it is.
 */
export async function encodeCanvas({ canvas, produce, frameRate }) {
  const codec = await pickCodec(canvas.width, canvas.height)
  if (!codec) throw new Error(`This device cannot encode ${canvas.width}×${canvas.height} video`)
  const output = new Output({ format: new Mp4OutputFormat({ fastStart: 'in-memory' }), target: new BufferTarget() })
  const source = new CanvasSource(canvas, { codec, bitrate: QUALITY_HIGH, keyFrameInterval: 2 })
  output.addVideoTrack(source, frameRate ? { frameRate } : {})
  await output.start()
  let t = 0
  const add = async (seconds, key = false) => {
    await source.add(t, seconds, key ? { keyFrame: true } : undefined)
    t += seconds
  }
  try {
    await produce(add)
    await output.finalize()
  } catch (e) {
    await output.cancel?.().catch(() => {})
    throw e
  }
  return { blob: new Blob([output.target.buffer], { type: 'video/mp4' }), codec, duration: t }
}

/**
 * Stills into an MP4: `draw(i)` paints still i on `canvas`, `seconds[i]` is how long it
 * stays. One key frame per still (each is a new picture, and seeking stays exact), 60 fps
 * timescale (Montage's rate).
 */
export function encodeStills({ canvas, seconds, draw, onProgress }) {
  return encodeCanvas({
    canvas,
    frameRate: 60,
    produce: async (add) => {
      for (let i = 0; i < seconds.length; i += 1) {
        await draw(i)
        await add(seconds[i], true)
        onProgress?.(i + 1, seconds.length)
      }
    },
  })
}

/**
 * Draw one aligned frame onto `frame` (the video canvas): the picture via `drawFramed` into
 * `still`, over black / white (video has no clear background, for Place).
 */
export function paintFrame(frame, still, background, paint) {
  const sctx = still.getContext('2d')
  paint(sctx, still.width, still.height)
  const ctx = frame.getContext('2d')
  ctx.fillStyle = background === 'white' ? '#fff' : '#000'
  ctx.fillRect(0, 0, frame.width, frame.height)
  ctx.drawImage(still, 0, 0)
}

/**
 * Add a clip's trimmed frames to an encode: `frames` = async iterator of [n, canvas] over
 * in..out, `times` = the clip's frame table, `draw(n, canvas)` paints frame n aligned (the
 * iterator's canvas is valid until the next step). The first frame is a key frame.
 */
export async function addClipFrames({ add, frames, times, inF, outF, fps, draw, onFrame }) {
  const last = 1 / (fps || 30)
  let first = true
  for await (const [n, canvas] of frames) {
    if (n > outF) break
    await draw(n, canvas)
    // A frame lasts until the next one (the last one 1/fps), as in the clip.
    const next = n < outF && n + 1 < times.length ? times[n + 1] - times[n] : last
    await add(next > 0 ? next : last, first)
    first = false
    onFrame?.(n - inF + 1, outF - inF + 1)
  }
}
