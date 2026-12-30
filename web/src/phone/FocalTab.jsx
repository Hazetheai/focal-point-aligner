// Focal: the whole photo with the frame the picture will use. Tap = focal here,
// drag = move it (relative, so the finger never hides it), pinch = frame size,
// double-tap = keep and go to the next photo. Every change is saved. A clip shows the frame
// at its playhead; focal and frame size are written as a keyframe there.
import { memo, useEffect, useRef } from 'react'
import {
  clampCropScale,
  clampPlace,
  clampPlaceScale,
  computeCropFrame,
  computePlaceRect,
  sourceCropForFlips,
  transformFocalForFlips,
} from '../crop.js'
import { clearKeyframes, editAt, isVideo, itemAt, rangeOf } from '../engine/clip.js'
import { focalOf, framingOf } from '../engine/render.js'
import ClipBar from './ClipBar.jsx'
import { useClipHead, useClipPlay, useFrame } from './clipHooks.js'
import { useElementSize, useGestures } from './gestures.js'
import { NavRow } from './SetScreen.jsx'
import { hasFocal, thumbVersion, useThumbUrl } from './store.js'
import TagRow from './TagRow.jsx'
import { Btn } from './ui.jsx'

/** The frame (source px, unflipped) the aligned picture shows. */
function frameRect(item, set) {
  const W = item.width
  const H = item.height
  const tw = set.target_width
  const th = set.target_height
  const [fx, fy] = focalOf(item)
  if (framingOf(item, set) === 'place') {
    const px = clampPlace(item.place_x ?? 0.5)
    const py = clampPlace(item.place_y ?? 0.5)
    return computePlaceRect(fx, fy, W, H, tw, th, item.crop_scale ?? 1, item.flip_h ? 1 - px : px, item.flip_v ? 1 - py : py)
  }
  const f = transformFocalForFlips(fx, fy, W, H, item.flip_h, item.flip_v)
  return sourceCropForFlips(computeCropFrame(f.x, f.y, W, H, tw, th, item.crop_scale ?? 1), W, H, item.flip_h, item.flip_v)
}

export default function FocalTab({ set, items, order, index, current, go, updateItem, onRemove, onDuplicate, onStills, onReplaceStills }) {
  const stage = useRef(null)
  const canvas = useRef(null)
  const size = useElementSize(stage)
  const pinchStart = useRef(1)
  const video = isVideo(current)
  const [head, setHead] = useClipHead(current, updateItem)
  const [play] = useClipPlay(current, head, setHead)
  const frameN = play.frame ?? head
  const still = useFrame(current, head)
  const bmp = play.bmp || still
  const shown = video ? itemAt(current, frameN) : current
  const inside = !video || (frameN >= rangeOf(current).inF && frameN <= rangeOf(current).outF)

  // Photo placement on screen (contain, with room for a frame that leaves the photo).
  const W = current?.width || 1
  const H = current?.height || 1
  const pad = 12
  const scale = Math.max(0.0001, Math.min((size.w - 2 * pad) / W, (size.h - 2 * pad) / H))
  const ox = (size.w - W * scale) / 2
  const oy = (size.h - H * scale) / 2
  const place = current ? framingOf(current, set) === 'place' : false

  useEffect(() => {
    const c = canvas.current
    if (!c || !size.w || !shown) return
    const dpr = Math.min(2, window.devicePixelRatio || 1) // 2× is sharp on a phone; 3× draws 2.25× the pixels (battery)
    c.width = Math.round(size.w * dpr)
    c.height = Math.round(size.h * dpr)
    const ctx = c.getContext('2d')
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, size.w, size.h)
    if (bmp?.width) { // a closed bitmap has no size, and drawing it throws
      ctx.imageSmoothingQuality = 'high'
      ctx.drawImage(bmp, ox, oy, W * scale, H * scale)
    }
    const r = frameRect(shown, set)
    const fr = { x: ox + r.x * scale, y: oy + r.y * scale, w: r.w * scale, h: r.h * scale }
    // Dim the photo outside the frame.
    ctx.save()
    ctx.beginPath()
    ctx.rect(ox, oy, W * scale, H * scale)
    ctx.clip() // only the photo is dimmed; empty canvas stays clear
    ctx.beginPath()
    ctx.rect(ox, oy, W * scale, H * scale)
    ctx.rect(fr.x, fr.y, fr.w, fr.h)
    ctx.fillStyle = 'rgba(0,0,0,0.55)'
    ctx.fill('evenodd')
    ctx.restore()
    const set_ = hasFocal(shown)
    ctx.lineWidth = 2
    ctx.strokeStyle = '#fff'
    ctx.setLineDash(set_ ? [] : [6, 5])
    ctx.strokeRect(fr.x, fr.y, fr.w, fr.h)
    ctx.setLineDash([])
    if (set_) {
      const x = ox + shown.focal_x * scale
      const y = oy + shown.focal_y * scale
      ctx.strokeStyle = 'rgba(0,0,0,0.6)'
      ctx.lineWidth = 4
      cross(ctx, x, y)
      ctx.strokeStyle = '#f2a93b'
      ctx.lineWidth = 2
      cross(ctx, x, y)
    }
  }, [bmp, shown, set, size, ox, oy, scale, W, H])

  /** A clip writes its keyframe at the playhead (the first one also seeds In and Out). */
  const edit = (patch) => updateItem(current.id, (it) => editAt(it, head, patch))
  const setFocal = (fx, fy) => edit({
    focal_x: Math.round(Math.max(0, Math.min(W, fx)) * 100) / 100,
    focal_y: Math.round(Math.max(0, Math.min(H, fy)) * 100) / 100,
  })

  useGestures(stage, {
    onStart: () => { if (play.on) play.toggle() },
    onTap: (p) => setFocal((p.x - ox) / scale, (p.y - oy) / scale),
    onDoubleTap: () => go(index + 1),
    onDrag: (dx, dy) => {
      const [fx, fy] = focalOf(shown)
      setFocal(fx + dx / scale, fy + dy / scale)
    },
    onPinchStart: () => { pinchStart.current = shown.crop_scale ?? 1 },
    onPinch: (ratio) => {
      const cs = pinchStart.current * ratio
      edit((it) => ({
        crop_scale: framingOf(it, set) === 'place' ? clampPlaceScale(cs) : clampCropScale(cs),
        ...(hasFocal(it) ? {} : { focal_x: it.width / 2, focal_y: it.height / 2 }),
      }))
    },
  })

  if (!current) return null
  return (
    <div className="tab focal-tab">
      <div ref={stage} className={`stage${place ? ' checker' : ''}`}
        aria-label="Photo: tap the subject, drag to move the focal point, pinch to change the frame, double-tap for the next photo">
        <canvas ref={canvas} />
        {!inside ? <div className="stage-hint">Outside the trim: set In or Out here, or move into it</div>
          : !hasFocal(shown) && <div className="stage-hint">Tap the subject</div>}
      </div>
      {video && <ClipBar item={current} head={frameN} setHead={setHead} updateItem={updateItem} playing={play.on} onPlay={play.toggle}
        onStills={(h) => onStills?.(current, h)} onReplaceStills={() => onReplaceStills?.(current)} />}
      <TagRow item={current} items={items} updateItem={updateItem} />
      <NavRow order={order} index={index} go={go}>
        <Btn icon="placeCenter" label={video ? 'Centre: focal in the middle at the playhead, frame at its default size' : 'Centre: focal in the middle, frame at its default size'}
          onClick={() => edit({ focal_x: W / 2, focal_y: H / 2, crop_scale: 1 })} />
        <Btn icon="close" label={video ? 'Clear every keyframe of this clip (and its focal point)' : 'Clear the focal point'} disabled={!hasFocal(current)}
          onClick={() => updateItem(current.id, video ? clearKeyframes() : { focal_x: null, focal_y: null, crop_scale: 1 })} />
        <Btn icon="duplicate" label="Duplicate: a copy right after this one, with its own focal point" onClick={() => onDuplicate(current.id)} />
        <Btn icon="trash" label="Remove this photo from the set" className="danger-quiet" onClick={() => onRemove(current.id)} />
      </NavRow>
      <Filmstrip order={order} items={items} index={index} go={go} />
    </div>
  )
}

function cross(ctx, x, y) {
  ctx.beginPath()
  ctx.arc(x, y, 9, 0, Math.PI * 2)
  ctx.moveTo(x - 16, y); ctx.lineTo(x - 5, y)
  ctx.moveTo(x + 5, y); ctx.lineTo(x + 16, y)
  ctx.moveTo(x, y - 16); ctx.lineTo(x, y - 5)
  ctx.moveTo(x, y + 5); ctx.lineTo(x, y + 16)
  ctx.stroke()
}

export function Filmstrip({ order, items, index, go }) {
  const strip = useRef(null)
  useEffect(() => {
    strip.current?.children[index]?.scrollIntoView({ block: 'nearest', inline: 'center', behavior: 'smooth' })
  }, [index])
  return (
    <div ref={strip} className="filmstrip" role="list" aria-label="Photos">
      {order.map((id, i) => (
        <FilmThumb key={id} item={items.get(id)} current={i === index} onClick={() => go(i)} n={i + 1} />
      ))}
    </div>
  )
}

const FilmThumb = memo(function FilmThumb({ item, current, onClick, n }) {
  const url = useThumbUrl(item?.id, thumbVersion(item?.id))
  const state = hasFocal(item) ? 'set' : 'unset'
  return (
    <button type="button" role="listitem" className={`film${current ? ' current' : ''}`} onClick={onClick}
      title={`Photo ${n}${hasFocal(item) ? '' : ' (no focal point yet)'}`} aria-label={`Photo ${n}${hasFocal(item) ? ', focal set' : ', no focal point yet'}`}>
      {url && <img src={url} alt="" />}
      {isVideo(item) && <span className="film-video" aria-hidden="true">▶</span>}
      <span className={`dot ${state}`} />
    </button>
  )
})
