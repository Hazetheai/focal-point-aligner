// Playing decoded frames at the clip's own timing, in step with the screen: each refresh shows the
// latest frame that is due. A frame that comes too late for its refresh is left out, and after a
// stop (reading, decoding) the clock carries on from there, so frames never rush by to catch up.

const AHEAD = 3 // decoded frames held ready
const LATE_MS = 100 // later than this is a stop, not a late frame

const screen = { refresh: () => new Promise((r) => requestAnimationFrame(() => r(performance.now()))) }

/**
 * `frames(a, b)`: async iterator of [n, sample] for a..b; samples have close(). `times`: seconds of
 * frame n. Plays from..outF, with `loop` then inF..outF over and over, until `signal` aborts.
 * show(n, sample) paints; the sample is closed after it. Resolves to the last frame shown.
 */
export async function playFrames({ frames, times, from, inF, outF, fps, loop = false, show, signal, clock = screen }) {
  const queue = [] // {n, at: ms on the clip's clock, sample}
  let over = false
  let failed = null
  let room = () => {}
  const aborted = new Promise((r) => { if (signal.aborted) r(null); else signal.addEventListener('abort', () => { room(); r(null) }, { once: true }) })

  const decode = async () => {
    let start = 0 // where this round begins on the clip's clock
    for (let a = from; ; a = inF) {
      let got = 0
      for await (const [n, sample] of frames(a, outF)) {
        while (queue.length >= AHEAD && !signal.aborted) await new Promise((r) => { room = r })
        if (signal.aborted) { sample.close(); return }
        queue.push({ n, at: start + (times[n] - times[a]) * 1000, sample })
        got += 1
      }
      // The next round is decoded while the last frames of this one are still to be shown.
      if (!loop || !got || signal.aborted) return
      start += (times[outF] - times[a]) * 1000 + 1000 / (fps || 30)
    }
  }
  const decoding = decode().catch((e) => { failed = e }).finally(() => { over = true })

  let last = null
  let shown = 0
  let zero = null // the screen's time at 0 on the clip's clock
  let before = null
  let refresh = 1000 / 60
  while (!signal.aborted) {
    const now = await Promise.race([clock.refresh(), aborted])
    if (now === null || signal.aborted) break
    if (before !== null && now - before > 2) refresh = Math.min(refresh, now - before)
    // Drawing the very first frame takes longer (the graphics chip gets ready): the clip starts after it.
    if (shown === 1 && now - before > 1.5 * refresh) zero += now - before - refresh
    before = now
    if (zero === null) {
      if (!queue.length && over) break
      if (queue.length < 2 && !over) continue // a frame in hand for the next refresh too
      zero = now - queue[0].at
    }
    // The next frame was held up for long: go on from it.
    if (queue.length && now - zero - queue[0].at > LATE_MS) zero = now - queue[0].at
    let due = null
    while (queue.length && zero + queue[0].at <= now + refresh / 2) {
      due?.sample.close()
      due = queue.shift()
    }
    if (due) {
      room()
      try { show(due.n, due.sample) } finally { due.sample.close() }
      last = due.n
      shown += 1
    } else if (over && !queue.length) break
  }
  const stopped = signal.aborted
  room()
  for (const f of queue.splice(0)) f.sample.close()
  if (!stopped) await decoding
  if (failed && !stopped) throw failed
  return last
}
