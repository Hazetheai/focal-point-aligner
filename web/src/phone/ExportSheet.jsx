// Export: the aligned pictures to Photos, the sequence as a video, one collage picture, or
// the whole set to the Mac (a zip the desktop Opener imports with "Add from phone…").
import { useEffect, useMemo, useRef, useState } from 'react'
import { Icon } from '../icons.jsx'
import * as db from '../engine/db.js'
import { buildFocalPoints, buildMontageSidecar, folderName, jsonText, packPlan } from '../engine/focalJson.js'
import { canvasBlob, drawFramed, framingOf, renderFramed } from '../engine/render.js'
import { isVideo, itemAt, rangeOf, trimSeconds } from '../engine/clip.js'
import { addClipFrames, encodeCanvas, paintFrame, videoSize } from '../engine/video.js'
import { batchSize, LIMITS } from '../engine/batches.js'
import { makeZip } from '../engine/zip.js'
import { holdMs, readPace } from '../hold.js'
import { fullMedia, hasFocal, mediaBitmap, readerFor, shownItem } from './store.js'
import { fromHomeScreen, saveFile, shareFiles } from './share.js'
import { Segmented, Sheet } from './ui.jsx'

const COLLAGE_MAX = 4096 // long side of a collage, px

const pad4 = (n) => String(n).padStart(4, '0')

export default function ExportSheet({ set, items, onClose, showToast }) {
  const order = set.order
  const list = order.map((id) => items.get(id)).filter(Boolean)
  const n = list.length
  const places = list.filter((it) => framingOf(it, set) === 'place').length
  const noFocal = list.filter((it) => !hasFocal(it)).length
  const clips = list.filter(isVideo).length
  const masters = [...items.values()].filter((it) => it.weave_master)
  const runs = list.filter((it) => it.weave?.kind === 'run').length
  const linked = packPlan([...items.values()]).items.filter((it) => isVideo(it) && it.from_clip && it.weave?.kind !== 'run').length // duplicated clips
  const placeClips = list.filter((it) => isVideo(it) && framingOf(it, set) === 'place').length
  const pictureKinds = [
    [n - clips - (places - placeClips), 'JPEG'],
    [places - placeClips, 'PNG with a clear background'],
    [clips, `clip${clips === 1 ? '' : 's'} as MP4 (trimmed, aligned)`],
  ].filter(([k]) => k > 0).map(([k, what]) => `${k} ${what}`).join(', ')
  const [job, setJob] = useState(null) // { label, done, total }
  const [files, setFiles] = useState(null) // prepared pictures, shared in batches
  const [sent, setSent] = useState(0)
  const [ready, setReady] = useState(null) // { kind: 'video' | 'collage', file } (share needs a fresh tap)
  const [zip, setZip] = useState(null) // the packed set
  const [zipSent, setZipSent] = useState(false)
  const [cols, setCols] = useState('auto')
  const [gap, setGap] = useState('thin')
  const [bg, setBg] = useState('black')
  const [videoBg, setVideoBg] = useState('black') // behind Place in videos (no clear there)
  const [pace] = useState(readPace)
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])

  const run = async (label, fn) => {
    setJob({ label, done: 0, total: 0 })
    try {
      await fn((done, total, unit = '') => alive.current && setJob({ label, done, total, unit }))
    } catch (e) {
      showToast(`${label} failed: ${e?.message || e}`)
    }
    if (alive.current) setJob(null)
  }

  // ---------------------------------------------------------------- pictures
  const preparePictures = () => run('Making pictures', async (progress) => {
    const out = []
    for (let i = 0; i < list.length; i += 1) {
      const it = list[i]
      if (isVideo(it)) {
        // A clip: its trim, aligned, as an MP4 (Place over the video background).
        const blob = await alignedClip(it, (d, t) => progress(i + d / t, list.length))
        out.push(new File([blob], `${folderName(set.name)} ${pad4(i + 1)}.mp4`, { type: 'video/mp4' }))
        progress(i + 1, list.length)
        continue
      }
      const bmp = await fullMedia(it)
      const place = framingOf(it, set) === 'place'
      const c = renderFramed(bmp, it, set, set.target_width, set.target_height)
      bmp.close()
      const blob = await canvasBlob(c, place ? 'image/png' : 'image/jpeg', 0.92)
      c.width = 0
      out.push(new File([blob], `${folderName(set.name)} ${pad4(i + 1)}.${place ? 'png' : 'jpg'}`, { type: blob.type }))
      progress(i + 1, list.length)
    }
    if (alive.current) { setFiles(out); setSent(0) }
  })

  // Nothing may be awaited before the sheet is asked for: Safari only opens it right after a tap.
  const share = async (list) => {
    setJob({ label: 'Opening the share sheet', done: 0, total: 0 })
    const r = await shareFiles(list, set.name).catch((e) => { showToast(`Could not share: ${e.message}`); return 'error' })
    if (alive.current) setJob(null)
    return r
  }

  const batch = files ? batchSize(files, sent) : 0
  const shareBatch = async () => {
    const r = await share(files.slice(sent, sent + batch))
    if (r === 'shared' || r === 'downloaded') setSent((n) => n + batch)
  }

  // ---------------------------------------------------------------- video
  const seconds = list.map((it) => (isVideo(it) ? trimSeconds(it) : holdMs(it, pace) / 1000))
  const total = seconds.reduce((a, b) => a + b, 0)
  const ownLength = list.filter((it) => it.hold_frames).length
  const vsize = videoSize(set.target_width, set.target_height)

  /** Canvases at the video size: `frame` is encoded, `still` holds the aligned picture. */
  const videoCanvases = () => {
    const make = () => {
      const c = document.createElement('canvas')
      c.width = vsize.width
      c.height = vsize.height
      return c
    }
    return { frame: make(), still: make() }
  }
  const drawInto = (it, source) => (ctx, w, h) => drawFramed(ctx, source, it, set, set.target_width, set.target_height, w, h)

  /** Add a clip's trim (aligned, full resolution) to an encode. */
  const addClip = async (add, it, frame, still, onFrame) => {
    const reader = await readerFor(it, 1 << 14)
    const { inF, outF } = rangeOf(it)
    await addClipFrames({
      add, frames: reader.frames(inF, outF), times: it.frame_times, inF, outF, fps: it.fps, onFrame,
      draw: (n, canvas) => paintFrame(frame, still, videoBg, drawInto(itemAt(it, n), canvas)),
    })
  }

  const alignedClip = async (it, onFrame) => {
    const { frame, still } = videoCanvases()
    const { blob } = await encodeCanvas({ canvas: frame, produce: (add) => addClip(add, it, frame, still, onFrame) })
    return blob
  }

  const makeVideo = () => run('Making the video', async (progress) => {
    const { frame, still } = videoCanvases()
    const { blob } = await encodeCanvas({
      canvas: frame,
      // Stills only: a 60 fps timescale (Montage's rate); clips keep their own timing.
      frameRate: clips ? undefined : 60,
      produce: async (add) => {
        for (let i = 0; i < list.length; i += 1) {
          const it = list[i]
          if (isVideo(it)) {
            await addClip(add, it, frame, still, (d, t) => progress(i + d / t, list.length))
          } else {
            const bmp = await fullMedia(it)
            paintFrame(frame, still, videoBg, drawInto(it, bmp))
            bmp.close()
            await add(seconds[i], true)
          }
          progress(i + 1, list.length)
        }
      },
    })
    const file = new File([blob], `${folderName(set.name)}.mp4`, { type: 'video/mp4' })
    if (alive.current) setReady({ kind: 'video', file, opts: videoBg })
  })

  // ---------------------------------------------------------------- collage
  const columns = cols === 'auto' ? Math.max(1, Math.ceil(Math.sqrt(n * (set.target_height / set.target_width)))) : Number(cols)
  const rows = Math.ceil(n / Math.max(1, columns))
  const layout = useMemo(() => {
    const g0 = gap === 'none' ? 0 : gap === 'thin' ? 0.02 : 0.06 // of a cell width
    const unitW = columns + (columns + 1) * g0
    const unitH = rows * (set.target_height / set.target_width) + (rows + 1) * g0
    const k = Math.min(COLLAGE_MAX / Math.max(unitW, unitH), set.target_width) // px per cell width
    const cw = Math.max(8, Math.floor(k))
    const ch = Math.round(cw * set.target_height / set.target_width)
    const g = Math.round(cw * g0)
    return { cw, ch, g, W: columns * cw + (columns + 1) * g, H: rows * ch + (rows + 1) * g }
  }, [columns, rows, gap, set.target_width, set.target_height])

  const makeCollage = () => run('Making the collage', async (progress) => {
    const c = document.createElement('canvas')
    c.width = layout.W
    c.height = layout.H
    const ctx = c.getContext('2d')
    if (bg !== 'clear') { ctx.fillStyle = bg === 'white' ? '#fff' : '#000'; ctx.fillRect(0, 0, c.width, c.height) }
    for (let i = 0; i < n; i += 1) {
      const it = list[i]
      const bmp = await mediaBitmap(it)
      const x = layout.g + (i % columns) * (layout.cw + layout.g)
      const y = layout.g + Math.floor(i / columns) * (layout.ch + layout.g)
      const cell = document.createElement('canvas')
      cell.width = layout.cw
      cell.height = layout.ch
      drawFramed(cell.getContext('2d'), bmp, shownItem(it), set, set.target_width, set.target_height, layout.cw, layout.ch)
      ctx.drawImage(cell, x, y)
      progress(i + 1, n)
    }
    const png = bg === 'clear'
    const blob = await canvasBlob(c, png ? 'image/png' : 'image/jpeg', 0.92)
    const file = new File([blob], `${folderName(set.name)} collage.${png ? 'png' : 'jpg'}`, { type: blob.type })
    if (alive.current) setReady({ kind: 'collage', file, opts: `${cols}|${gap}|${bg}` })
  })

  // ---------------------------------------------------------------- Mac
  const packSet = () => run('Packing the set', async (progress) => {
    const folder = folderName(set.name)
    const entries = []
    // Runs and duplicates share their clip's file: it goes in once, they go as entries.
    const { files: packed, items: all } = packPlan([...items.values()])
    for (let i = 0; i < packed.length; i += 1) {
      const blob = await db.getFile(packed[i])
      if (blob) entries.push({ name: `${folder}/${packed[i].name}`, data: blob, date: new Date(packed[i].added || Date.now()) })
    }
    entries.push({ name: `${folder}/focal_points.json`, data: jsonText(buildFocalPoints(set, all)) })
    const sidecar = buildMontageSidecar(all)
    if (sidecar) entries.push({ name: `${folder}/montage.json`, data: jsonText(sidecar, true) })
    const MB = 1048576
    const blob = await makeZip(entries, (done, total) => total >= MB && progress(Math.round(done / MB), Math.round(total / MB), ' MB'))
    if (alive.current) { setZip(new File([blob], `${folder}.zip`, { type: 'application/zip' })); setZipSent(false) }
  })

  // Too large for the share sheet: saved as a file instead.
  const large = !!zip && zip.size > LIMITS.bytes
  const sendZip = async () => {
    if (large) {
      saveFile(zip)
      setZipSent(true)
      return
    }
    const r = await share([zip])
    if (r !== 'shared' && r !== 'downloaded') return
    setZipSent(true)
    showToast(r === 'shared' ? 'Sent. On the Mac: Add from phone…' : 'Zip downloaded')
  }

  const shareReady = async () => {
    const { kind, file } = ready
    const r = await share([file])
    if (r === 'shared' || r === 'downloaded') {
      setReady(null)
      showToast(kind === 'video' ? (r === 'shared' ? 'Video shared' : 'Video downloaded')
        : (r === 'shared' ? 'Collage shared' : 'Collage downloaded'))
    }
  }
  const mb = (f) => `${(f.size / 1048576).toFixed(1)} MB`

  return (
    <Sheet title="Save and send" onClose={onClose} footer={job && (
      <div className="export-job" role="status">
        {job.label}{job.total ? ` · ${Math.floor(job.done)}/${job.total}${job.unit || ''}` : '…'}
        <div className="progress-bar"><span style={{ width: `${job.total ? (100 * job.done) / job.total : 20}%` }} /></div>
      </div>
    )}>
      <section className="export-block">
        <h3><Icon name="download" /> Pictures to Photos</h3>
        <p className="hint">
          {n} aligned picture{n === 1 ? '' : 's'} at {set.target_width}×{set.target_height}: {pictureKinds}
          {noFocal ? ` · ${noFocal} without a focal point use the centre` : ''}. Then choose <em>{clips ? 'Save to Photos' : 'Save Images'}</em>.
        </p>
        {placeClips > 0 && (
          <div className="option-row"><span>Clips behind Place</span>
            <Segmented label="Background behind Place clips" value={videoBg} onChange={(v) => { setVideoBg(v); setFiles(null) }} options={[
              { value: 'black', text: 'Black', title: 'Black behind Place clips (video has no clear background)' },
              { value: 'white', text: 'White', title: 'White behind Place clips (video has no clear background)' }]} />
          </div>
        )}
        {!files ? (
          <button type="button" className="primary wide" disabled={!!job} onClick={preparePictures}>Make {n} picture{n === 1 ? '' : 's'}</button>
        ) : sent < files.length ? (
          <button type="button" className="primary wide" disabled={!!job} onClick={shareBatch}>
            Share {sent + 1}{batch > 1 ? `–${sent + batch}` : ''} of {files.length}
          </button>
        ) : (
          <p className="ok">All {files.length} shared.</p>
        )}
      </section>

      <section className="export-block">
        <h3><Icon name="playSequence" /> Video</h3>
        <p className="hint">
          The sequence as an MP4 at {vsize.width}×{vsize.height}, {total.toFixed(1)} s: {pace.label} per photo
          {ownLength ? ` (${ownLength} with their own length)` : ''}{clips ? `, clips play their trim` : ''}. Change the pace in Play. Then choose <em>Save Video</em>.
        </p>
        {places > 0 && (
          <div className="option-row"><span>Behind Place</span>
            <Segmented label="Background behind Place pictures" value={videoBg} onChange={setVideoBg} options={[
              { value: 'black', text: 'Black', title: 'Black behind Place pictures (video has no clear background)' },
              { value: 'white', text: 'White', title: 'White behind Place pictures (video has no clear background)' }]} />
          </div>
        )}
        {ready?.kind === 'video' && ready.opts === videoBg ? (
          <button type="button" className="primary wide" disabled={!!job} onClick={shareReady}>Share the video ({mb(ready.file)})</button>
        ) : (
          <button type="button" className="secondary wide" disabled={!!job || !n} onClick={() => { setReady(null); makeVideo() }}>Make the video</button>
        )}
      </section>

      <section className="export-block">
        <h3><Icon name="grid" /> Collage</h3>
        <p className="hint">One picture with every photo in order: {columns} × {rows}, {layout.W}×{layout.H} px.</p>
        <div className="option-row"><span>Columns</span>
          <Segmented label="Columns" value={cols} onChange={setCols} options={['auto', '2', '3', '4', '5', '6'].map((v) => ({ value: v, text: v === 'auto' ? 'Auto' : v, title: v === 'auto' ? 'As square as possible' : `${v} columns` }))} />
        </div>
        <div className="option-row"><span>Gaps</span>
          <Segmented label="Gaps" value={gap} onChange={setGap} options={[
            { value: 'none', text: 'None', title: 'No gaps' }, { value: 'thin', text: 'Thin', title: 'Thin gaps' }, { value: 'wide', text: 'Wide', title: 'Wide gaps' }]} />
        </div>
        <div className="option-row"><span>Background</span>
          <Segmented label="Background" value={bg} onChange={setBg} options={[
            { value: 'black', text: 'Black', title: 'Black background (JPEG)' }, { value: 'white', text: 'White', title: 'White background (JPEG)' },
            { value: 'clear', text: 'Clear', title: 'Clear background (PNG)' }]} />
        </div>
        {ready?.kind === 'collage' && ready.opts === `${cols}|${gap}|${bg}` ? (
          <button type="button" className="primary wide" disabled={!!job} onClick={shareReady}>Share the collage ({mb(ready.file)})</button>
        ) : (
          <button type="button" className="secondary wide" disabled={!!job} onClick={() => { setReady(null); makeCollage() }}>Make the collage</button>
        )}
      </section>

      <section className="export-block">
        <h3><Icon name="phoneImport" /> Send to Mac</h3>
        <p className="hint">
          The original photos with their focal points, order and tags, as one zip. AirDrop it to the Mac, then in
          Focal Point Aligner choose <em>Add from phone…</em>
          {masters.length > 0 && ` The ${masters.length} clip${masters.length === 1 ? '' : 's'} the weave picks from go${masters.length === 1 ? 'es' : ''} along once, set aside.`}
          {runs > 0 && ` Its ${runs} run${runs === 1 ? '' : 's'} of frames arrive${runs === 1 ? 's' : ''} as ${runs === 1 ? 'a link' : 'links'} to those clips (needs Aligner 0.8.6 or newer).`}
          {linked > 0 && ` ${linked} duplicated clip${linked === 1 ? ' arrives as a link to its clip' : 's arrive as links to their clips'} (needs Aligner 0.8.6 or newer).`}
        </p>
        {!zip ? (
          <button type="button" className="secondary wide" disabled={!!job} onClick={packSet}>Pack the set</button>
        ) : (
          <>
            {large && (
              <p className="hint">
                {fromHomeScreen()
                  ? <>The set is large, so the iPhone shows it as a file first: tap <em>More…</em>, then AirDrop. <em>✕</em> brings you back here.</>
                  : <>The set is large, so it is saved to Downloads first. Open the Files app and AirDrop it from there.</>}
              </p>
            )}
            {zipSent && <p className="ok">{large ? 'Once AirDrop is done, on the Mac: Add from phone…' : 'Sent.'}</p>}
            <button type="button" className={`${zipSent ? 'secondary' : 'primary'} wide`} disabled={!!job} onClick={sendZip}>
              {zipSent ? 'Send it again' : `Send ${zip.name} (${mb(zip)})`}
            </button>
          </>
        )}
      </section>
    </Sheet>
  )
}
