// Preview: the aligned picture as it will be saved. Fill: drag pans, pinch zooms.
// Place: drag moves the picture on the canvas (snaps to centre and thirds), pinch scales
// it around the focal; Fit / Fill size / 1:1 / Centre presets. Under the picture: the
// previous / next photo laid over it (to line them up) and this photo's own length.
// A clip shows the frame at its playhead; pan / zoom / Place write the keyframe there,
// and the previous clip lays its Out frame over this one, the next clip its In frame.
import { useEffect, useRef, useState } from 'react'
import {
  bakeCropScale,
  clampCropScale,
  clampPlace,
  clampPlaceScale,
  computeCrop,
  placePresetCropScale,
  placeScale,
  transformFocalForFlips,
} from '../crop.js'
import { editAt, isVideo, itemAt, rangeOf } from '../engine/clip.js'
import { drawFramed, focalOf, framingOf } from '../engine/render.js'
import ClipBar from './ClipBar.jsx'
import { useClipHead, useClipPlay, useFrame } from './clipHooks.js'
import { useElementSize, useGestures } from './gestures.js'
import { NavRow } from './SetScreen.jsx'
import { hasFocal } from './store.js'
import { Btn, Segmented } from './ui.jsx'
import { HoldSlider, OverlaySlider } from './sliders.jsx'

const SNAPS = [1 / 3, 0.5, 2 / 3]
const SNAP_PX = 8

const OVERLAY_KEY = 'fpa-phone-overlay'

export default function PreviewTab({ set, items, order, index, current: item, go, updateItem, onStills, onReplaceStills }) {
  const stage = useRef(null)
  const canvas = useRef(null)
  const over = useRef(null)
  const size = useElementSize(stage)
  const video = isVideo(item)
  const [head, setHead] = useClipHead(item, updateItem)
  const [play] = useClipPlay(item, head, setHead)
  const frameN = play.frame ?? head
  const still = useFrame(item, head)
  const bmp = play.bmp || still
  // `current` = the item as it looks now (a clip: interpolated at the playhead).
  const current = video ? itemAt(item, frameN) : item
  /** Every edit goes through here: a clip writes it on the keyframe at the playhead. */
  const edit = (patch) => updateItem(item.id, (it) => editAt(it, head, patch))
  // −1…1: the previous (−) or next (+) photo over this one; |v| = its opacity. Kept while
  // stepping through the set, so each photo can be lined up with the one before.
  const [overlay, setOverlayState] = useState(() => Number(sessionStorage.getItem(OVERLAY_KEY)) || 0)
  const setOverlay = (v) => { setOverlayState(v); sessionStorage.setItem(OVERLAY_KEY, String(v)) }
  const nbId = overlay < 0 ? order[index - 1] : overlay > 0 ? order[index + 1] : null
  const nbRaw = nbId ? items.get(nbId) : null
  const nbFrame = isVideo(nbRaw) ? (overlay < 0 ? rangeOf(nbRaw).outF : rangeOf(nbRaw).inF) : 0
  const nbItem = isVideo(nbRaw) ? itemAt(nbRaw, nbFrame) : nbRaw
  const nbBmp = useFrame(nbRaw, nbFrame)
  const start = useRef(null)
  const [guides, setGuides] = useState({ x: null, y: null })

  const tw = set.target_width
  const th = set.target_height
  const k = Math.max(0.0001, Math.min((size.w - 16) / tw, (size.h - 16) / th))
  const cw = Math.round(tw * k)
  const ch = Math.round(th * k)
  const place = current ? framingOf(current, set) === 'place' : false

  useEffect(() => {
    const c = canvas.current
    if (!c || !bmp || !current || !cw) return
    const dpr = Math.min(2, window.devicePixelRatio || 1) // 2× is sharp on a phone; 3× draws 2.25× the pixels (battery)
    c.width = Math.round(cw * dpr)
    c.height = Math.round(ch * dpr)
    drawFramed(c.getContext('2d'), bmp, current, set, tw, th, c.width, c.height)
  }, [bmp, current, set, cw, ch, tw, th])

  useEffect(() => {
    const c = over.current
    if (!c || !nbBmp || !nbItem || !cw) return
    const dpr = Math.min(2, window.devicePixelRatio || 1) // 2× is sharp on a phone; 3× draws 2.25× the pixels (battery)
    c.width = Math.round(cw * dpr)
    c.height = Math.round(ch * dpr)
    drawFramed(c.getContext('2d'), nbBmp, nbItem, set, tw, th, c.width, c.height)
  }, [nbBmp, nbItem, set, cw, ch, tw, th])

  const W = current?.width || 1
  const H = current?.height || 1
  const focalPatch = (it) => (hasFocal(it) ? {} : { focal_x: it.width / 2, focal_y: it.height / 2 })

  useGestures(stage, {
    onStart: () => {
      if (play.on) play.toggle()
      // The finger's own (unsnapped) place, so snapping never holds the picture back.
      start.current = { ...current, rawX: current.place_x ?? 0.5, rawY: current.place_y ?? 0.5 }
    },
    onDrag: (dx, dy) => {
      if (place) {
        const raw = start.current
        raw.rawX = clampPlace(raw.rawX + dx / cw)
        raw.rawY = clampPlace(raw.rawY + dy / ch)
        // Snap the focal to the centre and thirds of the canvas.
        const sx = SNAPS.find((v) => Math.abs(v - raw.rawX) * cw < SNAP_PX)
        const sy = SNAPS.find((v) => Math.abs(v - raw.rawY) * ch < SNAP_PX)
        setGuides({ x: sx ?? null, y: sy ?? null })
        edit({ ...focalPatch(current), framing: 'place', place_x: sx ?? raw.rawX, place_y: sy ?? raw.rawY })
        return
      }
      edit((it) => {
        const [fx, fy] = focalOf(it)
        const f = transformFocalForFlips(fx, fy, W, H, it.flip_h, it.flip_v)
        const crop = computeCrop(f.x, f.y, W, H, tw, th, it.crop_scale ?? 1)
        const sx = (dx * crop.w) / cw
        const sy = (dy * crop.h) / ch
        const nx = Math.max(0, Math.min(W, fx + (it.flip_h ? sx : -sx)))
        const ny = Math.max(0, Math.min(H, fy + (it.flip_v ? sy : -sy)))
        return { focal_x: nx, focal_y: ny, crop_scale: bakeCropScale(nx, ny, W, H, tw, th, it.crop_scale ?? 1) }
      })
    },
    onPinchStart: () => { start.current = { ...current } },
    onPinch: (ratio) => edit((it) => {
      const cs = (start.current?.crop_scale ?? 1) / ratio
      if (framingOf(it, set) === 'place') return { ...focalPatch(it), crop_scale: clampPlaceScale(cs) }
      const [fx, fy] = focalOf(it)
      return { ...focalPatch(it), crop_scale: bakeCropScale(fx, fy, W, H, tw, th, clampCropScale(cs)) }
    }),
    onEnd: () => setGuides({ x: null, y: null }),
  })

  if (!item) return null

  const setFraming = (framing) => edit((it) => (framing === 'place'
    ? { ...focalPatch(it), framing, place_x: it.place_x ?? 0.5, place_y: it.place_y ?? 0.5, crop_scale: clampPlaceScale(it.crop_scale ?? 1) }
    : { framing, crop_scale: clampCropScale(it.crop_scale ?? 1) }))

  /** Place preset: size, and (except 1:1) the visible picture centred on the canvas. */
  const preset = (name) => edit((it) => {
    const patch = { ...focalPatch(it), framing: 'place' }
    const [fx, fy] = hasFocal(it) ? focalOf(it) : [W / 2, H / 2]
    const cs = name === 'centre' ? (it.crop_scale ?? 1) : placePresetCropScale(name, W, H, tw, th, it.trim || null)
    patch.crop_scale = cs
    if (name !== '1:1') {
      const [rx, ry, rw, rh] = it.trim || [0, 0, W, H]
      const s = placeScale(W, H, tw, th, cs)
      const ox = ((fx - (rx + rw / 2)) * s) / tw
      const oy = ((fy - (ry + rh / 2)) * s) / th
      patch.place_x = clampPlace(0.5 + (it.flip_h ? -ox : ox))
      patch.place_y = clampPlace(0.5 + (it.flip_v ? -oy : oy))
    }
    return patch
  })

  return (
    <div className="tab preview-tab">
      <div className="toolrow">
        <Segmented label="Framing" value={place ? 'place' : 'fill'} onChange={setFraming} options={[
          { value: 'fill', icon: 'framingFill', text: 'Fill', title: 'Fill: the picture covers the whole frame (JPEG)' },
          { value: 'place', icon: 'framingPlace', text: 'Place', title: 'Place: put the picture anywhere on a clear canvas (PNG)' },
        ]} />
        <span className="toolrow-gap" />
        <Btn icon="flipY" label="Flip left ↔ right" pressed={!!current.flip_h}
          onClick={() => edit((it) => ({ ...focalPatch(it), flip_h: !it.flip_h }))} />
        <Btn icon="flipX" label="Flip upside down" pressed={!!current.flip_v}
          onClick={() => edit((it) => ({ ...focalPatch(it), flip_v: !it.flip_v }))} />
      </div>
      {place && (
        <div className="toolrow">
          <Btn icon="placeFit" label="Fit: the whole picture on the canvas, centred" onClick={() => preset('fit')} />
          <Btn icon="placeFill" label="Fill size: the picture covers the canvas, centred" onClick={() => preset('fill')} />
          <Btn icon="placeActual" label="1:1: one photo pixel per canvas pixel" onClick={() => preset('1:1')} />
          <Btn icon="placeCenter" label="Centre the picture on the canvas" onClick={() => preset('centre')} />
        </div>
      )}
      <div ref={stage} className="stage"
        aria-label={place ? 'Aligned picture: drag to move it on the canvas, pinch to resize it' : 'Aligned picture: drag to pan, pinch to zoom'}>
        <div className={`preview-frame${place ? ' checker' : ''}`} style={{ width: cw, height: ch }}>
          <canvas ref={canvas} style={{ width: cw, height: ch }} />
          {nbItem && nbBmp && (
            <canvas ref={over} className="overlay" style={{ width: cw, height: ch, opacity: Math.abs(overlay) }}
              aria-hidden="true" />
          )}
          {guides.x != null && <span className="guide v" style={{ left: guides.x * cw }} />}
          {guides.y != null && <span className="guide h" style={{ top: guides.y * ch }} />}
        </div>
        {video && (frameN < rangeOf(item).inF || frameN > rangeOf(item).outF) ? <div className="stage-hint">Outside the trim: changes need a frame inside it</div>
          : !hasFocal(current) ? <div className="stage-hint">No focal point yet: showing the centre</div>
          : overlay !== 0 && !nbId ? <div className="stage-hint">No {overlay < 0 ? 'previous' : 'next'} photo</div> : null}
      </div>
      {video && <ClipBar item={item} head={frameN} setHead={setHead} updateItem={updateItem} playing={play.on} onPlay={play.toggle}
        onStills={(h) => onStills?.(item, h)} onReplaceStills={() => onReplaceStills?.(item)} />}
      <OverlaySlider value={overlay} onChange={setOverlay} hasPrev={index > 0} hasNext={index < order.length - 1} />
      {!video && (
        <HoldSlider key={current.id} frames={current.hold_frames}
          onChange={(frames) => updateItem(current.id, { hold_frames: frames })} />
      )}
      <NavRow order={order} index={index} go={go} />
    </div>
  )
}
