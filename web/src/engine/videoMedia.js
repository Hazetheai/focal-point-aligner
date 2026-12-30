// Reading clips: probe, the frame table, and frames by index. "Frame n" is the n-th frame in
// presentation order, as on the desktop (aligner_core.video_frame_times): the packet
// timestamps sorted, no decoding needed. Mediabunny demuxes, WebCodecs decodes.
import { ALL_FORMATS, BlobSource, CanvasSink, EncodedPacketSink, Input, VideoSampleSink } from 'mediabunny'

export const VIDEO_TYPES = /^video\//
export const VIDEO_EXT = /\.(mp4|mov|m4v|webm)$/i
export const isVideoFile = (file) => VIDEO_TYPES.test(file.type || '') || VIDEO_EXT.test(file.name || '')

export async function openClip(source) {
  const input = new Input({ formats: ALL_FORMATS, source: source instanceof Blob ? new BlobSource(source) : source })
  const track = await input.getPrimaryVideoTrack()
  if (!track) { input.dispose?.(); throw new Error('No video track') }
  return { input, track }
}

/**
 * { width, height (as shown, rotation applied), rotation, codec, fps (average), frame_count,
 *   duration_ms, times: [seconds of frame n] }.
 */
export async function probeClip(source) {
  const { input, track } = await openClip(source)
  try {
    const sink = new EncodedPacketSink(track)
    const times = []
    for await (const p of sink.packets(undefined, undefined, { metadataOnly: true })) times.push(p.timestamp)
    times.sort((a, b) => a - b)
    const n = times.length
    const last = n ? times[n - 1] : 0
    const span = n > 1 ? last - times[0] : 0
    // Average rate like ffprobe's avg_frame_rate: frames over the time they cover.
    const end = await input.computeDuration([track]).catch(() => last)
    const covered = Math.max(span, end - times[0]) || 1
    return {
      // Display size: pixel aspect and rotation applied (what the frames look like).
      width: await track.getDisplayWidth(),
      height: await track.getDisplayHeight(),
      rotation: await track.getRotation(),
      codec: track.codec,
      fps: n > 1 ? Math.round((n / covered) * 1000) / 1000 : 30,
      frame_count: Math.max(1, n),
      duration_ms: Math.round(covered * 1000),
      times,
    }
  } finally {
    input.dispose?.()
  }
}

export const defaultRange = (n) => ({ in_frame: 0, out_frame: Math.max(0, n - 1), work_frame: Math.floor(Math.max(1, n) / 2) })

/**
 * A clip opened for frames: frameAt(n) → canvas of frame n (rotation applied, at most
 * `maxSide` px), frames(a, b) → async iterator of [n, canvas] for a..b inclusive; samples(a, b)
 * the same with the decoded frames themselves, for playing (framePainter draws them, close() each).
 */
export async function clipReader(blob, times, { maxSide = 2048 } = {}) {
  const { input, track } = await openClip(blob)
  const w0 = await track.getDisplayWidth()
  const h0 = await track.getDisplayHeight()
  const k = Math.min(1, maxSide / Math.max(w0, h0))
  const width = Math.max(2, Math.round(w0 * k))
  const height = Math.max(2, Math.round(h0 * k))
  const sink = new CanvasSink(track, { width, height, fit: 'fill', poolSize: 2 })
  const raw = new VideoSampleSink(track)
  // A frame's own timestamp could land on the previous frame after rounding: aim a hair later.
  const at = (n) => times[Math.max(0, Math.min(times.length - 1, n))] + 1e-6
  return {
    width,
    height,
    async frameAt(n) {
      const w = await sink.getCanvas(at(n))
      return w?.canvas || null
    },
    async *frames(a, b) {
      const end = times[Math.min(times.length - 1, b)] + 1e-6
      let n = a
      for await (const w of sink.canvases(at(a), end + 1e-3)) {
        if (n > b) break
        yield [n, w.canvas, w]
        n += 1
      }
    },
    async *samples(a, b) {
      const end = times[Math.min(times.length - 1, b)] + 1e-6
      let n = a
      for await (const s of raw.samples(at(a), end + 1e-3)) {
        if (n > b) { s.close(); break }
        yield [n, s]
        n += 1
      }
    },
    close() { input.dispose?.() },
  }
}
