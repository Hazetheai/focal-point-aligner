import { useCallback, useEffect, useLayoutEffect, useId, useMemo, useRef, useState } from 'react'
import {
  DndContext,
  PointerSensor,
  closestCenter,
  useSensor,
  useSensors,
} from '@dnd-kit/core'
import { SortableContext, arrayMove, rectSortingStrategy, useSortable } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import { api, mediaUrl, onClosing, onSet, ordering, readSse } from './api.js'
import { blit, playClip } from './clipPlay.js'
import {
  computeCrop,
  computeCropFrame,
  cropToWidget,
  nudgeCropScale,
  bakeCropScale,
  zoomFactor,
  targetForMode,
  DEFAULT_CROP_SCALE,
  clampCropScale,
  drawRuleOfThirds,
  drawCompositionMask,
  interpolateFromKeyframes,
  savedFraming,
  pauseAt,
  normalizeFraming,
  clampPlaceScale,
  clampPlace,
  placeScale,
  placePresetCropScale,
  computePlaceRect,
  KEYFRAME_EASES,
  DEFAULT_KEYFRAME_EASE,
} from './crop.js'
import { SIZE_RATIOS, matchRatio, sizeLabel } from './presets.js'
import ExportModeSwitch from './ExportMode.jsx'
import { IconBtn } from './IconBtn.jsx'
import SequencePlayer from './SequencePlayer.jsx'
import HoldControl from './HoldControl.jsx'
import { keepInView } from './keepInView.js'
import StillsPanel from './StillsPanel.jsx'
import { wholeTrim } from './engine/stills.js'
import { holdLabel } from './hold.js'
import { inPlaceNames } from './exportMode.js'
import {
  IconSun,
  IconMoon,
  IconInfo,
  IconPlaySequence,
  IconNeighborsBeside,
  IconNeighborsStacked,
  IconNeighborsOff,
  IconOpenMontage,
  IconPlay,
  IconPause,
  IconWrap,
  IconFlipX,
  IconFlipY,
  IconCommit,
  IconChevronLeft,
  IconChevronRight,
  IconZoomOut,
  IconZoomIn,
  IconDuplicate,
  IconStillsReplace,
  IconExport,
  IconInPlace,
  IconDone,
  IconViewOriginal,
  IconViewAligned,
  IconSwap,
  IconShowSlot,
  IconOverlayPrev,
  IconOverlayClear,
  IconOverlayNext,
  IconArrangeColor,
  IconArrangeDepth,
  IconArrangeLead,
  IconArrangeFaces,
  IconArrangeManual,
  IconHelp,
  IconClose,
  IconTag,
  IconAdd,
  IconFramingFill,
  IconFramingPlace,
  IconPlaceFit,
  IconPlaceFill,
  IconPlaceActual,
  IconPlaceCenter,
  IconTrim,
  IconTrash,
  IconRestore,
} from './icons.jsx'
import { TRASH } from './platform.js'

const PAGE_SIZE = 10
const COLS_KEY = 'fpa-original-cols'
const GRID_KEY = 'fpa-show-grid'
const ARRANGE_ZOOM_KEY = 'fpa-arrange-zoom'
const DEFAULT_COLS = [16, 68, 16]
/** Where the previous / next pictures sit, per tab: beside, above & below, or hidden. */
const NEIGHBORS_KEY = 'fpa-neighbors'
const NEIGHBOR_LAYOUTS = ['beside', 'stacked', 'off']
const NEIGHBOR_DEFAULTS = { original: 'beside', preview: 'off' }
const NEIGHBOR_LABELS = { beside: 'Beside', stacked: 'Above & below', off: 'Off' }
/** Original: pane sizes (previous, picture, next) per direction, as shares of the space. */
const PANES_KEY = 'fpa-original-panes'
const DEFAULT_PANES = { beside: DEFAULT_COLS, stacked: [18, 64, 18] }
const PANE_MAX = 45
const PANE_MIN_STAGE = 30
/** Preview: how much of the space along the neighbours' axis the current frame takes. */
const PREVIEW_SHARE_KEY = 'fpa-preview-neighbor-share'
const DEFAULT_PREVIEW_SHARE = { beside: 0.62, stacked: 0.6 }
const RIGHT_DOUBLE_MS = 400

/** Keys active on every tab. */
const HOTKEYS_SHARED = new Set(['ArrowLeft', 'ArrowRight', 'x', 'X', 'p', 'P', 'o', 'O', 'a', 'A', 'e', 'E', 'Escape', 'r', 'R'])
/** Extra keys on Original. */
const HOTKEYS_ORIGINAL = new Set(['Enter', ' ', 'Delete', 'Backspace', 'h', 'H', 'g', 'G', 'i', 'I', 'd', 'D', 't', 'T', 'f', 'F', 'k', 'K', 'n', 'N'])
/** Extra keys on Preview. */
const HOTKEYS_PREVIEW = new Set(['c', 'C', 'Enter', '<', '>', ',', '.', ' ', 'f', 'F', 'n', 'N'])
/** Extra keys on Arrange. */
const HOTKEYS_ARRANGE = new Set(['0', '1', '2', '3', '4', '5', '6', 'Backspace', 'Delete', 't', 'T'])
const ARRANGEMENT_SLOTS = ['original', '1', '2', '3', '4', '5', '6']
const PREVIEW_WRAP_KEY = 'fpa-preview-wrap'
const MASK_FIT_KEY = 'fpa-mask-fit'

// ------------------------------------------------------------------ Place framing helpers

const SNAP_PX = 6

function isPlace(img) {
  return normalizeFraming(img?.framing) === 'place'
}

/** crop_scale clamp for an item: Place may shrink a picture far below cover. */
function clampScaleFor(img, value) {
  return isPlace(img) ? clampPlaceScale(value) : clampCropScale(value)
}

/** Body fields for POST /focal: crop_scale clamped for the framing, plus framing / place when given. */
function scaleAndPlace(pt, img) {
  const framing = normalizeFraming(pt.framing || img?.framing)
  const raw = pt.cropScale ?? DEFAULT_CROP_SCALE
  const out = { crop_scale: framing === 'place' ? clampPlaceScale(raw) : clampCropScale(raw) }
  if (pt.framing) out.framing = framing
  if (pt.placeX != null) out.place_x = clampPlace(pt.placeX)
  if (pt.placeY != null) out.place_y = clampPlace(pt.placeY)
  return out
}

/** Aligned preview URL; the query carries every framing field so a change never shows a stale file. */
function alignedPreviewUrl(img, orientation, targetW, targetH) {
  const fh = img.flip_h ? 1 : 0
  const fv = img.flip_v ? 1 : 0
  const place = isPlace(img)
    ? `&fr=p&px=${img.place_x ?? 0.5}&py=${img.place_y ?? 0.5}&tr=${(img.trim || []).join('-')}`
    : ''
  return mediaUrl('preview', img.id, `?orientation=${orientation || 'landscape'}&f=${img.focal[0]}-${img.focal[1]}&s=${img.crop_scale ?? 1}&n=${encodeURIComponent(img.filename)}&tw=${targetW}&th=${targetH}&fh=${fh}&fv=${fv}${place}`)
}

/** What the sequence player shows: the aligned picture, or a centred crop for an item without a focal. */
function sequenceUrl(img, orientation, targetW, targetH) {
  if (img.focal) return alignedPreviewUrl(img, orientation, targetW, targetH)
  return mediaUrl('preview', img.id, `?orientation=${orientation || 'landscape'}&n=${encodeURIComponent(img.filename)}&tw=${targetW}&th=${targetH}`)
}

/**
 * Where the visible picture lands on a canvas of dw×dh in Place framing.
 * view: { x, y, cropScale, placeX, placeY, flipH, flipV } (focal in unflipped source px,
 * place in output space). Drawing happens unflipped under a mirrored context, so the
 * place is mirrored on flipped axes; `out` is the box as seen (output space).
 */
function placeLayout(view, w, h, target, dw, dh, trim) {
  const px = view.flipH ? 1 - view.placeX : view.placeX
  const py = view.flipV ? 1 - view.placeY : view.placeY
  const rect = computePlaceRect(view.x, view.y, w, h, target.w, target.h, view.cropScale, px, py)
  const vis = trim ? { x: trim[0], y: trim[1], w: trim[2], h: trim[3] } : { x: 0, y: 0, w, h }
  const kx = dw / rect.w
  const ky = dh / rect.h
  const box = { x: (vis.x - rect.x) * kx, y: (vis.y - rect.y) * ky, w: vis.w * kx, h: vis.h * ky }
  const out = {
    x: view.flipH ? dw - box.x - box.w : box.x,
    y: view.flipV ? dh - box.y - box.h : box.y,
    w: box.w,
    h: box.h,
  }
  return { rect, vis, box, out, focal: { x: clampPlace(view.placeX) * dw, y: clampPlace(view.placeY) * dh } }
}

/** Paint a Place frame (transparent where the picture does not reach). */
function drawPlaced(ctx, image, view, target, dw, dh, trim) {
  const L = placeLayout(view, image.naturalWidth, image.naturalHeight, target, dw, dh, trim)
  ctx.save()
  if (view.flipH || view.flipV) {
    ctx.translate(view.flipH ? dw : 0, view.flipV ? dh : 0)
    ctx.scale(view.flipH ? -1 : 1, view.flipV ? -1 : 1)
  }
  ctx.imageSmoothingEnabled = true
  ctx.imageSmoothingQuality = 'high'
  if (L.box.w > 0 && L.box.h > 0) {
    blit(ctx, image, L.vis.x, L.vis.y, L.vis.w, L.vis.h, L.box.x, L.box.y, L.box.w, L.box.h)
  }
  ctx.restore()
  return L
}

/** Snap the picture's edges / center or the focal to canvas edges, center and thirds. */
function snapPlace(view, w, h, target, dw, dh, trim) {
  const L = placeLayout(view, w, h, target, dw, dh, trim)
  const pick = (cands, size) => {
    const targets = [0, size / 3, size / 2, (2 * size) / 3, size]
    let best = null
    for (const c of cands) {
      for (const t of targets) {
        const d = t - c
        if (Math.abs(d) <= SNAP_PX && (!best || Math.abs(d) < Math.abs(best.d))) best = { d, t }
      }
    }
    return best
  }
  const sx = pick([L.out.x, L.out.x + L.out.w / 2, L.out.x + L.out.w, L.focal.x], dw)
  const sy = pick([L.out.y, L.out.y + L.out.h / 2, L.out.y + L.out.h, L.focal.y], dh)
  return {
    placeX: clampPlace(view.placeX + (sx ? sx.d / dw : 0)),
    placeY: clampPlace(view.placeY + (sy ? sy.d / dh : 0)),
    guides: { x: sx ? sx.t : null, y: sy ? sy.t : null },
  }
}

/** Place that centers the visible picture on the canvas at the view's scale. */
function centeredPlace(view, w, h, target, trim) {
  const s = placeScale(w, h, target.w, target.h, view.cropScale)
  const vis = trim || [0, 0, w, h]
  let dx = ((vis[0] + vis[2] / 2) - view.x) * s / target.w
  let dy = ((vis[1] + vis[3] / 2) - view.y) * s / target.h
  if (view.flipH) dx = -dx
  if (view.flipV) dy = -dy
  return { placeX: clampPlace(0.5 - dx), placeY: clampPlace(0.5 - dy) }
}

let checkerCache = null

/** Canvas pattern of the theme checkerboard (--checker-a / --checker-b). */
function checkerPattern(ctx) {
  const css = getComputedStyle(document.documentElement)
  const a = css.getPropertyValue('--checker-a').trim() || '#1b1b1b'
  const b = css.getPropertyValue('--checker-b').trim() || '#242424'
  const key = `${a}|${b}`
  if (!checkerCache || checkerCache.key !== key) {
    const c = document.createElement('canvas')
    c.width = 16
    c.height = 16
    const g = c.getContext('2d')
    g.fillStyle = a
    g.fillRect(0, 0, 16, 16)
    g.fillStyle = b
    g.fillRect(0, 0, 8, 8)
    g.fillRect(8, 8, 8, 8)
    checkerCache = { key, canvas: c }
  }
  return ctx.createPattern(checkerCache.canvas, 'repeat')
}

function drawSnapGuides(ctx, guides, dw, dh) {
  if (!guides || (guides.x == null && guides.y == null)) return
  ctx.save()
  ctx.strokeStyle = 'rgba(242, 169, 59, 0.95)'
  ctx.lineWidth = 1
  ctx.setLineDash([4, 3])
  ctx.beginPath()
  if (guides.x != null) {
    const x = Math.round(guides.x) + 0.5
    ctx.moveTo(x, 0)
    ctx.lineTo(x, dh)
  }
  if (guides.y != null) {
    const y = Math.round(guides.y) + 0.5
    ctx.moveTo(0, y)
    ctx.lineTo(dw, y)
  }
  ctx.stroke()
  ctx.restore()
}

function hotkeyAllowed(tab, key) {
  if (HOTKEYS_SHARED.has(key)) return true
  if (tab === 'original') return HOTKEYS_ORIGINAL.has(key)
  if (tab === 'preview') return HOTKEYS_PREVIEW.has(key)
  if (tab === 'arrange') return HOTKEYS_ARRANGE.has(key)
  return false
}

function focalFromImage(img, pending) {
  const pendingMatches = pending && (pending.index == null || pending.index === img?.id)

  // Videos: never let a stale pending from another keyframe win over the playhead KF.
  if (img?.media_kind === 'video' && Array.isArray(img.keyframes) && img.keyframes.length) {
    const wf = Number(img.work_frame ?? 0)
    const pendingForWork = pendingMatches
      && pending.keyframeFrame != null
      && Number(pending.keyframeFrame) === wf
    if (pendingForWork) return pending

    const exact = img.keyframes.find((k) => Number(k.frame) === wf)
    if (exact) {
      return {
        x: Number(exact.focal_x),
        y: Number(exact.focal_y),
        autoCenter: false,
        cropScale: clampScaleFor(img, exact.crop_scale ?? img.crop_scale ?? DEFAULT_CROP_SCALE),
        keyframeFrame: wf,
      }
    }
    // Between keyframes: keep an in-progress edit for this work frame, else interpolate.
    if (pendingMatches && (pending.keyframeFrame == null || Number(pending.keyframeFrame) === wf)) {
      return pending
    }
    const interp = interpolateFromKeyframes(img.keyframes, wf)
    if (interp) {
      return {
        x: interp.x,
        y: interp.y,
        autoCenter: false,
        cropScale: clampScaleFor(img, interp.cropScale),
        keyframeFrame: wf,
      }
    }
  }

  if (pendingMatches) return pending
  const cropScale = clampScaleFor(img, img.crop_scale ?? DEFAULT_CROP_SCALE)
  return img.focal
    ? { x: img.focal[0], y: img.focal[1], autoCenter: Boolean(img.auto_center || img.focal_at_center), cropScale }
    : { x: img.width / 2, y: img.height / 2, autoCenter: true, cropScale }
}

function withCropScale(pt, img, pending) {
  const base = (pending && (pending.index == null || pending.index === img?.id)) ? pending : null
  return {
    ...pt,
    index: img?.id,
    cropScale: clampScaleFor(img, 
      pt.cropScale ?? base?.cropScale ?? img?.crop_scale ?? DEFAULT_CROP_SCALE,
    ),
  }
}

function formatBytes(n) {
  if (!n) return '—'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / (1024 * 1024)).toFixed(1)} MB`
}

function dpiLabel(dpi) {
  if (!Array.isArray(dpi) || !dpi[0]) return null
  const x = Math.round(dpi[0])
  const y = Math.round(dpi[1] || dpi[0])
  return x === y ? `${x} DPI` : `${x}×${y} DPI`
}

function useDismissableOpen(initial = false) {
  const [open, setOpen] = useState(initial)
  const rootRef = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const onPointer = (e) => {
      if (rootRef.current && !rootRef.current.contains(e.target)) setOpen(false)
    }
    const onKey = (e) => {
      if (e.key !== 'Escape') return
      // Esc closes the popover only; it must not also reach the Aligner hotkeys (Esc = opener).
      e.stopPropagation()
      setOpen(false)
    }
    document.addEventListener('pointerdown', onPointer, true)
    document.addEventListener('keydown', onKey, true)
    return () => {
      document.removeEventListener('pointerdown', onPointer, true)
      document.removeEventListener('keydown', onKey, true)
    }
  }, [open])
  return [open, setOpen, rootRef]
}

/** Move a multi-selection as one block to the drop target (preserves relative order). */
function reorderMulti(order, selectedSet, activeId, overId) {
  if (!selectedSet.has(activeId) || selectedSet.size <= 1) {
    const from = order.indexOf(activeId)
    const to = order.indexOf(overId)
    if (from < 0 || to < 0) return order
    return arrayMove(order, from, to)
  }
  const selected = order.filter((id) => selectedSet.has(id))
  const without = order.filter((id) => !selectedSet.has(id))
  const activeIdx = order.indexOf(activeId)
  const overIdx = order.indexOf(overId)
  let insertAt = without.indexOf(overId)
  if (insertAt < 0) {
    insertAt = order.slice(0, overIdx).filter((id) => !selectedSet.has(id)).length
  } else if (activeIdx < overIdx) {
    insertAt += 1
  }
  return [...without.slice(0, insertAt), ...selected, ...without.slice(insertAt)]
}

function SortableThumb({
  id, img, selected, current, multiCount, onSelect, onOpen, onDiscard,
  view, orientation, targetW = 2560, targetH = 1440,
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id })
  const style = { transform: CSS.Transform.toString(transform), transition, opacity: isDragging ? 0.45 : 1 }
  const aligned = view === 'aligned'
  const src = aligned && img.focal
    ? alignedPreviewUrl(img, orientation, targetW, targetH)
    : mediaUrl('thumb', img.id, `?n=${encodeURIComponent(img.filename)}`)
  return (
    <div
      ref={setNodeRef}
      style={style}
      className={`thumb ${selected ? 'selected' : ''} ${current ? 'current' : ''} ${img.completed ? 'done' : ''} ${aligned && !img.focal ? 'no-focal' : ''}`}
      onClick={(e) => onSelect(e, img.id, img.filename)}
      onDoubleClick={() => onOpen(img.id)}
      onPointerDownCapture={(e) => {
        if (e.button === 1) {
          e.preventDefault()
          e.stopPropagation()
          if (e.shiftKey && onDiscard) onDiscard(img.id)
        }
      }}
      onAuxClick={(e) => {
        if (e.button === 1) {
          e.preventDefault()
          e.stopPropagation()
        }
      }}
      {...attributes}
      {...listeners}
    >
      <img
        className={aligned && img.focal && isPlace(img) ? 'placed' : undefined}
        crossOrigin="anonymous"
        src={src}
        alt={img.filename}
        loading="lazy"
        draggable={false}
      />
      <span className="idx">{img.id + 1}</span>
      {img.media_kind === 'video' && (
        <span className="thumb-video-badge" title="Video" aria-label="Video">▶</span>
      )}
      {img.media_kind !== 'video' && img.hold_frames && (
        <span className="thumb-hold-badge" title={`Own length: ${holdLabel(img.hold_frames)} (set in Preview)`}
          aria-label={`Own length ${holdLabel(img.hold_frames)}`}>{img.hold_frames}f</span>
      )}
      {isDragging && multiCount > 1 && <span className="thumb-multi-badge">{multiCount}</span>}
      {aligned && !img.focal && <span className="thumb-note">no focal</span>}
    </div>
  )
}

function NavDots({ session, onGo }) {
  const total = session.total
  const current = session.current_idx
  const page = Math.floor(current / PAGE_SIZE)
  const start = page * PAGE_SIZE
  const count = Math.min(PAGE_SIZE, total - start)
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  return (
    <div className="nav-dots" role="navigation" aria-label="Images">
      {pages > 1 && (
        <div className="dot-pages" aria-label="Pages">
          {Array.from({ length: pages }, (_, p) => (
            <button
              key={p}
              type="button"
              className={`page-chip ${p === page ? 'current' : ''}`}
              title={`Page ${p + 1} (images ${p * PAGE_SIZE + 1}–${Math.min(total, (p + 1) * PAGE_SIZE)})`}
              onClick={() => onGo(p * PAGE_SIZE)}
            >
              {p + 1}
            </button>
          ))}
        </div>
      )}
      <div className="dot-row" aria-label="Images on this page">
        {Array.from({ length: count }, (_, i) => {
          const idx = start + i
          const im = session.images[idx]
          const center = Boolean(im?.auto_center || im?.focal_at_center)
          const cls = [
            'dot',
            idx === current ? 'current' : '',
            im?.completed && center ? 'center' : '',
            im?.completed && !center ? 'done' : '',
          ].filter(Boolean).join(' ')
          const state = !im?.completed ? 'no focal' : center ? 'center (unshifted)' : 'focal set'
          return (
            <button
              key={im?.filename || idx}
              type="button"
              className={cls}
              title={`${idx + 1}. ${im?.filename || ''} — ${state}`}
              onClick={() => onGo(idx)}
            />
          )
        })}
      </div>
    </div>
  )
}

function Hotkey({ kbd, label, onClick, danger, disabled, title }) {
  return (
    <button
      type="button"
      className={`hotkey ${danger ? 'danger' : ''} ${disabled ? 'disabled' : ''}`}
      onClick={onClick}
      disabled={disabled}
      title={`${title || `${label} (${kbd})`}${disabled ? ' — unavailable' : ''}`}
      aria-label={`${title || `${label} (${kbd})`}`}
    >
      <span className="hotkey-kbd">{kbd}</span>
      <span className="hotkey-label">{label}</span>
    </button>
  )
}

function arrangeMethodIcon(method) {
  switch (method) {
    case 'color': return <IconArrangeColor />
    case 'depth': return <IconArrangeDepth />
    case 'lead': return <IconArrangeLead />
    case 'faces': return <IconArrangeFaces />
    case 'manual': return <IconArrangeManual />
    default: return null
  }
}

function arrangeMethodLabel(method) {
  switch (method) {
    case 'color': return 'Color'
    case 'depth': return 'Depth'
    case 'lead': return 'Lead match'
    case 'faces': return 'Faces'
    case 'manual': return 'Manual'
    default: return null
  }
}

function KeyframesPanel({ img, apiRef }) {
  const [open, setOpen, rootRef] = useDismissableOpen(false)
  const [snap, setSnap] = useState({ selected: null, playing: false })
  const keyframes = img?.media_kind === 'video' ? (img.keyframes || []) : []

  useEffect(() => {
    if (!apiRef) return undefined
    const tick = () => {
      const a = apiRef.current
      const nextSelected = a?.selectedKfFrame ?? null
      const nextPlaying = Boolean(a?.playing)
      setSnap((prev) => {
        if (prev.selected === nextSelected && prev.playing === nextPlaying) return prev
        return { selected: nextSelected, playing: nextPlaying }
      })
    }
    tick()
    const id = window.setInterval(tick, 200)
    return () => window.clearInterval(id)
  }, [apiRef, img?.id, keyframes.length])

  if (!img || img.media_kind !== 'video' || !keyframes.length) return null

  const selectedOrd = snap.selected != null
    ? keyframes.findIndex((k) => Number(k.frame) === Number(snap.selected)) + 1
    : 0
  const summary = selectedOrd > 0
    ? `${selectedOrd}/${keyframes.length}`
    : `—/${keyframes.length}`

  return (
    <div className="image-facts keyframes-panel" ref={rootRef}>
      <button
        type="button"
        className="facts-toggle"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        title="Select a keyframe to edit"
      >
        <span className="facts-role">Keyframes</span>
        <span>{summary}</span>
        <span className="facts-caret" aria-hidden="true">{open ? '▴' : '▾'}</span>
      </button>
      {open && (
        <div ref={keepInView} className="facts-panel keyframes-facts-panel">
          <div>
            <div className="panel-section-label">Select</div>
            <div className="row wrap preview-kf-select" role="group" aria-label="Keyframes">
              {keyframes.map((kf, i) => {
                const n = i + 1
                const isSelected = Number(snap.selected) === Number(kf.frame)
                return (
                  <button
                    key={`akf-${kf.frame}`}
                    type="button"
                    className={isSelected ? '' : 'secondary'}
                    aria-pressed={isSelected}
                    title={`Keyframe ${n} (frame ${kf.frame})`}
                    disabled={snap.playing}
                    onClick={() => {
                      const frame = Number(kf.frame)
                      setSnap((s) => ({ ...s, selected: frame }))
                      apiRef?.current?.selectKeyframe?.(frame)
                    }}
                  >
                    {n}
                  </button>
                )
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

/** Fill or Place for this item, and the set's default (items that never chose follow it). */
function FramingPanel({ img, defaultFraming, onItem, onDefault }) {
  const [open, setOpen, rootRef] = useDismissableOpen(false)
  const place = isPlace(img)
  const def = normalizeFraming(defaultFraming)
  const choice = (value, current, onPick, scope) => (
    <button
      type="button"
      className={current === value ? '' : 'secondary'}
      aria-pressed={current === value}
      title={value === 'place'
        ? `Place ${scope}: the picture keeps its shape anywhere on a clear canvas`
        : `Fill ${scope}: the picture covers the canvas, focal in the middle`}
      onClick={() => onPick(value)}
    >
      {value === 'place' ? <IconFramingPlace /> : <IconFramingFill />}
      {value === 'place' ? 'Place' : 'Fill'}
    </button>
  )
  return (
    <div className="image-facts framing-panel" ref={rootRef}>
      <button
        type="button"
        className="facts-toggle"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        title="Framing: Fill covers the canvas, Place puts the picture anywhere on a clear canvas (F switches)"
      >
        <span className="facts-role">Framing</span>
        <span>{place ? 'Place' : 'Fill'}{img?.trim ? ' · trimmed' : ''}</span>
        <span className="facts-caret" aria-hidden="true">{open ? '▴' : '▾'}</span>
      </button>
      {open && (
        <div ref={keepInView} className="facts-panel framing-facts-panel">
          <div>
            <div className="panel-section-label">This item (F)</div>
            <div className="row" role="group" aria-label="Framing of this item">
              {choice('fill', place ? 'place' : 'fill', onItem, 'this item')}
              {choice('place', place ? 'place' : 'fill', onItem, 'this item')}
            </div>
          </div>
          <div>
            <div className="panel-section-label">Default for this set</div>
            <div className="row" role="group" aria-label="Default framing of this set">
              {choice('fill', def, onDefault, 'by default')}
              {choice('place', def, onDefault, 'by default')}
            </div>
          </div>
          <p className="muted framing-note">
            Place: drag on Preview to position, wheel to scale, Alt turns snapping off.
            Trim (K) on Original masks the picture to a box. Place exports PNG, or HAP Alpha for video.
          </p>
        </div>
      )}
    </div>
  )
}

function SizePanel({ width, height, onApply }) {
  const [open, setOpen, rootRef] = useDismissableOpen(false)
  const [manualW, setManualW] = useState(width)
  const [manualH, setManualH] = useState(height)
  const [pickedRatio, setPickedRatio] = useState(null)
  const ratioId = pickedRatio || matchRatio(width, height)
  const ratioLabel = ratioId || 'Custom'
  const ratioPreset = SIZE_RATIOS.find((r) => r.id === ratioId) || null

  useEffect(() => {
    setManualW(width)
    setManualH(height)
    setPickedRatio(null)
  }, [width, height])

  return (
    <div className="image-facts size-panel" ref={rootRef}>
      <button type="button" className="facts-toggle" onClick={() => setOpen((v) => !v)} aria-expanded={open} title="Target size">
        <span className="facts-role">Size</span>
        <span>{ratioLabel} · {width}×{height}</span>
        <span className="facts-caret" aria-hidden="true">{open ? '▴' : '▾'}</span>
      </button>
      {open && (
        <div ref={keepInView} className="facts-panel size-facts-panel">
          <div>
            <div className="panel-section-label">Ratio</div>
            <div className="row wrap">
              {SIZE_RATIOS.map((r) => (
                <button
                  key={r.id}
                  type="button"
                  className={ratioId === r.id ? '' : 'secondary'}
                  onClick={() => {
                    setPickedRatio(r.id)
                    const match = r.sizes.find(([w, h]) => w === Number(width) && h === Number(height))
                    const [w, h] = match || r.sizes[Math.min(1, r.sizes.length - 1)]
                    onApply(w, h)
                  }}
                >
                  {r.label}
                </button>
              ))}
            </div>
          </div>
          <div>
            <div className="panel-section-label">Resolution</div>
            <div className="row wrap">
              {(ratioPreset ? ratioPreset.sizes : SIZE_RATIOS.flatMap((r) => r.sizes)).map(([w, h]) => (
                <button
                  key={`${w}x${h}`}
                  type="button"
                  className={w === Number(width) && h === Number(height) ? '' : 'secondary'}
                  onClick={() => onApply(w, h)}
                >
                  {sizeLabel([w, h])}
                </button>
              ))}
            </div>
          </div>
          <div>
            <div className="panel-section-label">Manual</div>
            <div className="row">
              <label>W <input type="number" min={1} value={manualW} onChange={(e) => setManualW(e.target.value)} /></label>
              <label>H <input type="number" min={1} value={manualH} onChange={(e) => setManualH(e.target.value)} /></label>
              <button
                type="button"
                onClick={() => {
                  const w = Number(manualW)
                  const h = Number(manualH)
                  if (w >= 1 && h >= 1) onApply(w, h)
                }}
              >
                Apply
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function OverlayPanel({
  showGrid, setShowGrid,
  maskImage, showMask, setShowMask,
  maskInvert, setMaskInvert,
  maskHalfOpacity, setMaskHalfOpacity,
  maskFit, setMaskFit,
  onPickMask,
}) {
  const [open, setOpen, rootRef] = useDismissableOpen(false)
  const bits = []
  if (showGrid) bits.push('Grid')
  if (showMask) bits.push(maskInvert ? 'Mask↕' : 'Mask')
  if (showMask) bits.push(maskFit === 'cover' ? 'Cover' : 'Contain')
  if (showMask && maskHalfOpacity) bits.push('50%')
  else if (showMask) bits.push('100%')
  const summary = bits.length ? bits.join(' · ') : 'Guides off'

  return (
    <div className="image-facts overlay-panel" ref={rootRef}>
      <button type="button" className="facts-toggle" onClick={() => setOpen((v) => !v)} aria-expanded={open} title="Composition guides">
        <span className="facts-role">Guides</span>
        <span>{summary}</span>
        <span className="facts-caret" aria-hidden="true">{open ? '▴' : '▾'}</span>
      </button>
      {open && (
        <div ref={keepInView} className="facts-panel overlay-facts-panel">
          {maskImage ? (
            <div className="mask-thumb-wrap">
              <img className="mask-thumb" src={maskImage.src} alt="Composition mask" />
              <span className="muted">Mask preview</span>
            </div>
          ) : (
            <p className="muted">No mask loaded — upload a black &amp; white image (white = guide).</p>
          )}
          <div className="row wrap">
            <button type="button" className="secondary" onClick={onPickMask}>Upload mask…</button>
            <button
              type="button"
              aria-pressed={showGrid}
              className={showGrid ? '' : 'secondary'}
              onClick={() => setShowGrid((v) => !v)}
            >
              Grid {showGrid ? 'On' : 'Off'}
            </button>
            <button
              type="button"
              aria-pressed={showMask}
              className={showMask ? '' : 'secondary'}
              disabled={!maskImage}
              onClick={() => setShowMask((v) => !v)}
            >
              Mask {showMask ? 'On' : 'Off'}
            </button>
            <button
              type="button"
              aria-pressed={maskFit === 'contain'}
              className={maskFit === 'contain' ? '' : 'secondary'}
              disabled={!maskImage}
              onClick={() => setMaskFit('contain')}
              title="Fit entire mask inside the crop (letterbox)"
            >
              Contain
            </button>
            <button
              type="button"
              aria-pressed={maskFit === 'cover'}
              className={maskFit === 'cover' ? '' : 'secondary'}
              disabled={!maskImage}
              onClick={() => setMaskFit('cover')}
              title="Fill the crop with the mask (may crop edges)"
            >
              Cover
            </button>
            <button
              type="button"
              aria-pressed={maskInvert}
              className={maskInvert ? '' : 'secondary'}
              disabled={!maskImage}
              onClick={() => setMaskInvert((v) => !v)}
            >
              Invert
            </button>
            <button
              type="button"
              aria-pressed={maskHalfOpacity}
              className={maskHalfOpacity ? '' : 'secondary'}
              disabled={!maskImage}
              onClick={() => setMaskHalfOpacity((v) => !v)}
            >
              {maskHalfOpacity ? 'Opacity 50%' : 'Opacity 100%'}
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

function ImageFacts({ img, pending }) {
  const [open, setOpen, rootRef] = useDismissableOpen(false)
  const [pathExpanded, setPathExpanded] = useState(false)
  const [copied, setCopied] = useState(false)
  const copyTimer = useRef(null)

  useEffect(() => {
    setPathExpanded(false)
    setCopied(false)
  }, [img?.id, img?.path])

  useEffect(() => () => {
    if (copyTimer.current) clearTimeout(copyTimer.current)
  }, [])

  if (!img) return null
  const mp = img.megapixels || (img.width && img.height ? (img.width * img.height) / 1e6 : 0)
  const dpi = dpiLabel(img.dpi)
  const focal = pending || (img.focal ? { x: img.focal[0], y: img.focal[1] } : null)

  function toggleOpen() {
    setOpen((v) => {
      if (v) {
        setPathExpanded(false)
        setCopied(false)
      }
      return !v
    })
  }

  async function onPathClick() {
    if (!pathExpanded) {
      setPathExpanded(true)
      return
    }
    try {
      await navigator.clipboard.writeText(img.path)
      setCopied(true)
      if (copyTimer.current) clearTimeout(copyTimer.current)
      copyTimer.current = setTimeout(() => setCopied(false), 1400)
    } catch {
      /* ignore clipboard failures */
    }
  }

  return (
    <div className="image-facts" ref={rootRef}>
      <button type="button" className="facts-toggle" onClick={toggleOpen} aria-expanded={open} title="Image details">
        <span className="facts-role">Details</span>
        <span>{img.width} × {img.height} px{mp ? ` · ${Number(mp).toFixed(1)} MP` : ''}{dpi ? ` · ${dpi}` : ''}</span>
        <span className="facts-caret" aria-hidden="true">{open ? '▴' : '▾'}</span>
      </button>
      {open && (
        <dl ref={keepInView} className="facts-panel">
          <div><dt>File</dt><dd className="facts-filename">{img.filename}</dd></div>
          <div><dt>Pixels</dt><dd>{img.width.toLocaleString()} × {img.height.toLocaleString()} ({Number(mp).toFixed(2)} MP)</dd></div>
          <div><dt>DPI</dt><dd>{dpi || 'not tagged'}</dd></div>
          <div><dt>Size</dt><dd>{formatBytes(img.bytes)}</dd></div>
          <div><dt>Format</dt><dd>{(img.format || '—').toUpperCase()}{img.mode ? ` · ${img.mode}` : ''}</dd></div>
          <div><dt>EXIF orientation</dt><dd>{img.orientation || 1}</dd></div>
          <div><dt>Focal</dt><dd>{focal ? `${Math.round(focal.x)}, ${Math.round(focal.y)}${pending ? ' (pending)' : ''}` : 'not set'}</dd></div>
          <div><dt>Crop scale</dt><dd>{clampScaleFor(img, pending?.cropScale ?? img.crop_scale ?? DEFAULT_CROP_SCALE).toFixed(2)}×</dd></div>
          <div>
            <dt>Path</dt>
            <dd>
              <button
                type="button"
                className={`facts-path ${pathExpanded ? 'expanded' : ''} ${copied ? 'copied' : ''}`}
                onClick={onPathClick}
                title={pathExpanded ? 'Click to copy path' : 'Click to show full path'}
              >
                {img.path}
              </button>
              {copied && <span className="facts-copied">Copied</span>}
            </dd>
          </div>
        </dl>
      )}
    </div>
  )
}

function readJson(key) {
  try {
    const raw = localStorage.getItem(key)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

function writeJson(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* private mode */ }
}

const validPanes = (p) => Array.isArray(p) && p.length === 3 && p.every((n) => Number.isFinite(n) && n >= 0)

/** Original pane sizes per neighbour direction: { beside: [prev, picture, next], stacked: [...] }. */
function usePaneSizes() {
  const [panes, setPanes] = useState(() => {
    const saved = readJson(PANES_KEY) || {}
    const oldCols = readJson(COLS_KEY) // before neighbours could sit above and below
    return {
      beside: validPanes(saved.beside) ? saved.beside : validPanes(oldCols) ? oldCols : DEFAULT_PANES.beside,
      stacked: validPanes(saved.stacked) ? saved.stacked : DEFAULT_PANES.stacked,
    }
  })
  useEffect(() => { writeJson(PANES_KEY, panes) }, [panes])
  return [panes, setPanes]
}

/** Neighbour layout per tab ('original' / 'preview'), remembered. */
function useNeighborLayout() {
  const [layout, setLayout] = useState(() => {
    const saved = readJson(NEIGHBORS_KEY) || {}
    const pick = (tab) => (NEIGHBOR_LAYOUTS.includes(saved[tab]) ? saved[tab] : NEIGHBOR_DEFAULTS[tab])
    return { original: pick('original'), preview: pick('preview') }
  })
  useEffect(() => { writeJson(NEIGHBORS_KEY, layout) }, [layout])
  const set = useCallback((tab, value) => setLayout((l) => ({ ...l, [tab]: value })), [])
  const cycle = useCallback((tab) => setLayout((l) => {
    const i = NEIGHBOR_LAYOUTS.indexOf(l[tab])
    return { ...l, [tab]: NEIGHBOR_LAYOUTS[(i + 1) % NEIGHBOR_LAYOUTS.length] }
  }), [])
  return [layout, set, cycle]
}

/** Preview frame share along the neighbours' axis, per direction. */
function usePreviewShare() {
  const [share, setShare] = useState(() => {
    const saved = readJson(PREVIEW_SHARE_KEY) || {}
    const ok = (v, d) => (Number.isFinite(v) && v >= 0.2 && v <= 1 ? v : d)
    return {
      beside: ok(saved.beside, DEFAULT_PREVIEW_SHARE.beside),
      stacked: ok(saved.stacked, DEFAULT_PREVIEW_SHARE.stacked),
    }
  })
  useEffect(() => { writeJson(PREVIEW_SHARE_KEY, share) }, [share])
  return [share, setShare]
}

function useShowGrid() {
  const [showGrid, setShowGrid] = useState(() => {
    try {
      return localStorage.getItem(GRID_KEY) === '1'
    } catch {
      return false
    }
  })
  useEffect(() => {
    localStorage.setItem(GRID_KEY, showGrid ? '1' : '0')
  }, [showGrid])
  return [showGrid, setShowGrid]
}

function useArrangeZoom() {
  const [zoom, setZoom] = useState(() => {
    try {
      const n = Number(localStorage.getItem(ARRANGE_ZOOM_KEY))
      if (Number.isFinite(n)) return Math.min(2, Math.max(0.6, n))
    } catch { /* ignore */ }
    return 1
  })
  useEffect(() => {
    localStorage.setItem(ARRANGE_ZOOM_KEY, String(zoom))
  }, [zoom])
  const nudge = (delta) => setZoom((z) => Math.min(2, Math.max(0.6, Math.round((z + delta) * 10) / 10)))
  return [zoom, nudge]
}

/** Drag bar between panes; works with mouse, pen and touch. Double-click resets. */
function SplitHandle({ axis = 'x', onBegin, onDrag, onReset, className = '' }) {
  const vertical = axis === 'y'
  const title = `Drag to resize${onReset ? '; double-click resets' : ''}`
  return (
    <div
      className={`split-handle${vertical ? ' split-handle-y' : ''} ${className}`.trim()}
      role="separator"
      aria-orientation={vertical ? 'horizontal' : 'vertical'}
      aria-label="Resize"
      title={title}
      onPointerDown={(e) => {
        if (e.button !== 0) return
        e.preventDefault()
        e.stopPropagation()
        const el = e.currentTarget
        el.setPointerCapture?.(e.pointerId)
        const start = vertical ? e.clientY : e.clientX
        onBegin?.()
        el.classList.add('dragging')
        const move = (ev) => onDrag((vertical ? ev.clientY : ev.clientX) - start)
        const up = () => {
          el.classList.remove('dragging')
          el.removeEventListener('pointermove', move)
          el.removeEventListener('pointerup', up)
          el.removeEventListener('pointercancel', up)
        }
        el.addEventListener('pointermove', move)
        el.addEventListener('pointerup', up)
        el.addEventListener('pointercancel', up)
      }}
      onDoubleClick={onReset}
    />
  )
}

/** Where the previous / next pictures sit (Original and Preview each remember their own). */
function NeighborsPanel({ tab, value, onChange }) {
  const [open, setOpen, rootRef] = useDismissableOpen(false)
  const icon = { beside: <IconNeighborsBeside />, stacked: <IconNeighborsStacked />, off: <IconNeighborsOff /> }
  const titles = {
    beside: 'Previous and next pictures beside this one (left and right)',
    stacked: 'Previous and next pictures above and below this one',
    off: 'Hide the previous and next pictures',
  }
  return (
    <div className="image-facts neighbors-panel" ref={rootRef}>
      <button
        type="button"
        className="facts-toggle"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        title={`Neighbours: ${NEIGHBOR_LABELS[value]}. Where the previous and next pictures sit (N switches)`}
        aria-label={`Neighbours: ${NEIGHBOR_LABELS[value]}`}
      >
        <span className="facts-role">Neighbours</span>
        <span className="neighbors-value">{icon[value]}</span>
        <span className="facts-caret" aria-hidden="true">{open ? '▴' : '▾'}</span>
      </button>
      {open && (
        <div ref={keepInView} className="facts-panel neighbors-facts-panel">
          <div>
            <div className="panel-section-label">{tab === 'preview' ? 'On Preview (N)' : 'On Original (N)'}</div>
            <div className="row" role="group" aria-label="Where the neighbours sit">
              {NEIGHBOR_LAYOUTS.map((v) => (
                <button
                  key={v}
                  type="button"
                  className={value === v ? '' : 'secondary'}
                  aria-pressed={value === v}
                  title={titles[v]}
                  aria-label={titles[v]}
                  onClick={() => onChange(v)}
                >
                  {icon[v]}
                  {NEIGHBOR_LABELS[v]}
                </button>
              ))}
            </div>
          </div>
          <p className="muted framing-note">
            {tab === 'preview'
              ? 'Shows the finished neighbouring frames against this one, to see how the cut moves. Drag the edge of the frame to give the neighbours more or less room.'
              : 'Drag the bars between the panes to resize them; drag one to the edge to close it, double-click to reset.'}
          </p>
        </div>
      )}
    </div>
  )
}

function SidePane({ img, label, onOpen }) {
  if (!img) {
    return (
      <div className="side-thumb empty">
        <span className="muted">{label}</span>
      </div>
    )
  }
  const src = img.media_kind === 'video'
    ? mediaUrl('frame', img.id, `?frame=${img.work_frame ?? 0}&n=${encodeURIComponent(img.filename)}&wf=${img.work_frame ?? 0}`)
    : mediaUrl('original', img.id, `?n=${encodeURIComponent(img.filename)}`)
  return (
    <button type="button" className="side-thumb" onClick={onOpen} title={`Go to ${img.filename}`}>
      <span className="side-label">{label}</span>
      <span className="side-frame">
        <img crossOrigin="anonymous" src={src} alt={img.filename} />
      </span>
      <span className="side-name">{img.filename}</span>
    </button>
  )
}

function originalStageSrc(img) {
  if (!img) return ''
  if (img.media_kind === 'video') {
    const wf = img.work_frame ?? 0
    return mediaUrl('frame', img.id, `?frame=${wf}&n=${encodeURIComponent(img.filename)}&wf=${wf}`)
  }
  return mediaUrl('original', img.id, `?n=${encodeURIComponent(img.filename)}`)
}

function VideoScrubber({
  img, onSession, onLocalWork, onError, pending, onSelectKeyframe, onLeaveFrame, playing = false, playFrame = null, onPlay,
}) {
  const trackRef = useRef(null)
  const leavingFrame = useRef(null)
  /** Moving the playhead: a zoom or centring not saved yet is written to its own frame first. */
  const leaveFrame = () => {
    leavingFrame.current = onLeaveFrame?.()
    return leavingFrame.current
  }
  const dragRef = useRef(null)
  const [busy, setBusy] = useState(false)
  const [activeHandle, setActiveHandle] = useState('in')
  const [localIn, setLocalIn] = useState(img?.in_frame ?? 0)
  const [localOut, setLocalOut] = useState(img?.out_frame ?? 0)
  const localRef = useRef({ in: 0, out: 0 })
  const [kfMenu, setKfMenu] = useState(null)
  const [draggingKf, setDraggingKf] = useState(null)

  const keyframes = img?.keyframes || []
  const workFrame = (playing ? playFrame : null) ?? img?.work_frame ?? localIn

  useEffect(() => {
    const max = Math.max(0, (img?.frame_count || 1) - 1)
    const nextIn = img?.in_frame ?? 0
    const nextOut = img?.out_frame ?? max
    setLocalIn(nextIn)
    setLocalOut(nextOut)
    localRef.current = { in: nextIn, out: nextOut }
    setActiveHandle('in')
    setKfMenu(null)
    onLocalWork?.(nextIn)
  }, [img?.id, img?.in_frame, img?.out_frame, img?.frame_count, img?.filename])

  useEffect(() => {
    localRef.current = { in: localIn, out: localOut }
  }, [localIn, localOut])

  function currentFocal() {
    const base = focalFromImage(img, pending)
    return {
      x: base.x,
      y: base.y,
      cropScale: clampScaleFor(img, base.cropScale ?? img?.crop_scale ?? DEFAULT_CROP_SCALE),
    }
  }

  if (!img || img.media_kind !== 'video') return null
  const frameCount = Math.max(1, img.frame_count || 1)
  const maxFrame = frameCount - 1
  const inF = Math.max(0, Math.min(maxFrame, localIn))
  const outF = Math.max(inF, Math.min(maxFrame, localOut))

  function frameFromClientX(clientX) {
    const el = trackRef.current
    if (!el) return 0
    const rect = el.getBoundingClientRect()
    const t = rect.width > 0 ? (clientX - rect.left) / rect.width : 0
    return Math.round(Math.max(0, Math.min(1, t)) * maxFrame)
  }

  function pctFor(frame) {
    return maxFrame > 0 ? (frame / maxFrame) * 100 : 0
  }

  function showFrame(which, inVal, outVal) {
    onLocalWork?.(which === 'out' ? outVal : inVal)
  }

  function applyDrag(which, clientX) {
    const f = frameFromClientX(clientX)
    const prev = dragRef.current
    let curIn = prev?.in ?? inF
    let curOut = prev?.out ?? outF
    if (which === 'in') {
      curIn = Math.min(f, curOut)
      setLocalIn(curIn)
    } else {
      curOut = Math.max(f, curIn)
      setLocalOut(curOut)
    }
    dragRef.current = { which, in: curIn, out: curOut }
    showFrame(which, curIn, curOut)
  }

  function onPointerDown(which, e) {
    if (busy) return
    e.preventDefault()
    e.stopPropagation()
    setActiveHandle(which)
    setKfMenu(null)
    leaveFrame()
    e.currentTarget.setPointerCapture?.(e.pointerId)
    const startX = e.clientX
    applyDrag(which, e.clientX)
    dragRef.current = { ...dragRef.current, startX, moved: false }
  }

  function onPointerMove(e) {
    if (draggingKf != null) {
      const f = Math.max(inF, Math.min(outF, frameFromClientX(e.clientX)))
      dragRef.current = { ...(dragRef.current || {}), kf: true, kfTo: f }
      onLocalWork?.(f)
      return
    }
    if (!dragRef.current || dragRef.current.kf) return
    if (!dragRef.current.which) return
    if (dragRef.current.startX != null && Math.abs(e.clientX - dragRef.current.startX) > 4) {
      dragRef.current.moved = true
    }
    applyDrag(dragRef.current.which, e.clientX)
  }

  async function onPointerUp() {
    if (draggingKf != null) {
      const from = draggingKf
      const to = dragRef.current?.kfTo ?? from
      setDraggingKf(null)
      dragRef.current = null
      if (to !== from) {
        setBusy(true)
        try {
          await flushLocalRangeIfNeeded()
          const next = await api.videoKeyframeMove({ index: img.id, from_frame: from, to_frame: to })
          onSession(next)
        } catch (err) {
          onError?.(err.message)
        } finally {
          setBusy(false)
        }
      }
      return
    }
    const drag = dragRef.current
    dragRef.current = null
    if (!drag || drag.kf) return
    const nextIn = Math.max(0, Math.min(maxFrame, drag.in))
    const nextOut = Math.max(nextIn, Math.min(maxFrame, drag.out))
    setLocalIn(nextIn)
    setLocalOut(nextOut)
    localRef.current = { in: nextIn, out: nextOut }
    showFrame(drag.which, nextIn, nextOut)
    // Persist trim so endpoint keyframes remap with the handles (never create markers).
    if (drag.moved) {
      setBusy(true)
      try {
        await flushLocalRangeIfNeeded()
      } catch (err) {
        onError?.(err.message)
      } finally {
        setBusy(false)
      }
      return
    }
    // Click In/Out → ease popover only (no keyframe create).
    if (drag.which === 'in' || drag.which === 'out') {
      await openEndpointMenu(drag.which)
    }
  }

  async function flushLocalRangeIfNeeded() {
    await leavingFrame.current
    const li = localRef.current.in
    const lo = localRef.current.out
    if ((img.in_frame ?? 0) === li && (img.out_frame ?? maxFrame) === lo) return null
    const next = await api.videoRange({
      index: img.id,
      in_frame: li,
      out_frame: lo,
      work_frame: Math.max(li, Math.min(lo, workFrame)),
    })
    onSession(next)
    return next
  }

  async function openEndpointMenu(which) {
    const frame = which === 'out' ? localRef.current.out : localRef.current.in
    setActiveHandle(which)
    setBusy(true)
    try {
      await flushLocalRangeIfNeeded()
      const sought = await api.videoRange({ index: img.id, work_frame: frame })
      onSession(sought)
      const entry = sought.images?.find((im) => im.id === img.id) || img
      const existing = (entry.keyframes || []).find((k) => Number(k.frame) === frame)
      // Seek + load focal for editing — never create a keyframe here.
      if (existing) {
        onSelectKeyframe?.(existing)
        setKfMenu({ frame, leftPct: pctFor(frame) })
      } else {
        setKfMenu(null)
      }
    } catch (err) {
      onError?.(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function onTrackClick(e) {
    if (busy) return
    if (e.target.closest('.video-scrubber-handle') || e.target.closest('.video-kf-marker')) return
    const f = frameFromClientX(e.clientX)
    if (e.shiftKey) {
      if (f < inF || f > outF) return
      const focal = currentFocal()
      setBusy(true)
      try {
        await leaveFrame()
        onLocalWork?.(f) // the next click on the picture is for this keyframe
        await flushLocalRangeIfNeeded()
        const placeAt = isPlace(img)
          ? interpolateFromKeyframes(img.keyframes || [], f, { x: clampPlace(img.place_x), y: clampPlace(img.place_y) })
          : null
        const next = await api.videoKeyframe({
          index: img.id,
          frame: f,
          focal_x: focal.x,
          focal_y: focal.y,
          crop_scale: focal.cropScale,
          ...(placeAt ? { place_x: placeAt.placeX, place_y: placeAt.placeY } : {}),
        })
        onSession(next)
        setKfMenu({ frame: f, leftPct: pctFor(f) })
      } catch (err) {
        onError?.(err.message)
      } finally {
        setBusy(false)
      }
      return
    }
    const wf = Math.max(inF, Math.min(outF, f))
    await leaveFrame()
    onLocalWork?.(wf)
    try {
      const next = await api.videoRange({ index: img.id, work_frame: wf })
      onSession(next)
    } catch (err) {
      onError?.(err.message)
    }
  }

  function onKfPointerDown(frame, e) {
    if (busy) return
    e.preventDefault()
    e.stopPropagation()
    leaveFrame()
    setDraggingKf(frame)
    dragRef.current = { kf: true, kfFrom: frame, kfTo: frame }
    e.currentTarget.setPointerCapture?.(e.pointerId)
  }

  async function onKfClick(frame, e) {
    e.preventDefault()
    e.stopPropagation()
    if (draggingKf != null) return
    setKfMenu({ frame, leftPct: pctFor(frame) })
    await leaveFrame()
    // Seek first (drops stale pending), then load this keyframe's focal.
    onLocalWork?.(frame)
    const localKf = (img.keyframes || []).find((k) => Number(k.frame) === frame)
    if (localKf) onSelectKeyframe?.(localKf)
    try {
      const next = await api.videoRange({ index: img.id, work_frame: frame })
      onSession(next)
      const entry = next.images?.find((im) => im.id === img.id) || img
      const kf = (entry.keyframes || []).find((k) => Number(k.frame) === frame)
      if (kf) onSelectKeyframe?.(kf)
    } catch (err) {
      onError?.(err.message)
    }
  }

  async function setEase(frame, ease) {
    setBusy(true)
    try {
      const next = await api.videoKeyframeEase({ index: img.id, frame, ease })
      onSession(next)
    } catch (err) {
      onError?.(err.message)
    } finally {
      setBusy(false)
    }
  }

  async function deleteKf(frame) {
    if (frame === inF || frame === outF) return
    setBusy(true)
    try {
      await flushLocalRangeIfNeeded()
      const next = await api.videoKeyframeDelete({ index: img.id, frame })
      onSession(next)
      setKfMenu(null)
    } catch (err) {
      onError?.(err.message)
    } finally {
      setBusy(false)
    }
  }

  const inPct = pctFor(inF)
  const outPct = pctFor(outF)
  const workPct = pctFor(Math.max(inF, Math.min(outF, workFrame)))
  // In/Out are keyframes in data, but only mid frames get diamond markers.
  const midKeyframes = keyframes.filter((k) => {
    const f = Number(k.frame)
    return f !== inF && f !== outF
  })
  const activeKf = keyframes.find((k) => Number(k.frame) === kfMenu?.frame)
  const activeIsEndpoint = Boolean(activeKf && (Number(activeKf.frame) === inF || Number(activeKf.frame) === outF))

  return (
    <div className="video-scrubber">
      <div
        className="video-scrubber-track-wrap"
        ref={trackRef}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        onClick={onTrackClick}
      >
        <div className="video-scrubber-rail" />
        <div
          className="video-scrubber-range"
          style={{ left: `${inPct}%`, width: `${Math.max(0, outPct - inPct)}%` }}
        />
        {midKeyframes.map((kf) => {
          const showF = draggingKf === kf.frame && dragRef.current?.kfTo != null
            ? dragRef.current.kfTo
            : kf.frame
          return (
            <button
              key={`kf-${kf.frame}`}
              type="button"
              className={`video-kf-marker${kfMenu?.frame === kf.frame ? ' is-active' : ''}`}
              style={{ left: `${pctFor(showF)}%` }}
              disabled={busy}
              title={`Keyframe @ ${kf.frame} (${kf.ease || DEFAULT_KEYFRAME_EASE})`}
              aria-label={`Keyframe at frame ${kf.frame}`}
              onPointerDown={(e) => onKfPointerDown(kf.frame, e)}
              onClick={(e) => onKfClick(kf.frame, e)}
            />
          )
        })}
        <button
          type="button"
          className="video-scrubber-handle work"
          style={{ left: `${workPct}%` }}
          disabled={busy}
          aria-label="Work frame"
          title={`Work frame ${workFrame}`}
          onPointerDown={(e) => { e.preventDefault(); e.stopPropagation() }}
        />
        <button
          type="button"
          className={`video-scrubber-handle in${activeHandle === 'in' ? ' is-active' : ''}${kfMenu?.frame === inF ? ' is-kf-active' : ''}`}
          style={{ left: `${inPct}%` }}
          disabled={busy}
          aria-label="Start frame keyframe"
          aria-pressed={activeHandle === 'in'}
          title="Drag to set In · click for ease curve"
          onPointerDown={(e) => onPointerDown('in', e)}
        />
        <button
          type="button"
          className={`video-scrubber-handle out${activeHandle === 'out' ? ' is-active' : ''}${kfMenu?.frame === outF ? ' is-kf-active' : ''}`}
          style={{ left: `${outPct}%` }}
          disabled={busy}
          aria-label="End frame keyframe"
          aria-pressed={activeHandle === 'out'}
          title="Drag to set Out · click for ease curve"
          onPointerDown={(e) => onPointerDown('out', e)}
        />
        {kfMenu && activeKf && (
          <div
            key={kfMenu.frame}
            ref={keepInView}
            className="video-kf-popover"
            style={{ left: `${kfMenu.leftPct}%` }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="video-kf-popover-title">
              {activeIsEndpoint
                ? (activeKf.frame === inF ? 'Start' : 'End')
                : `Frame ${activeKf.frame}`}
            </div>
            <div className="video-kf-ease" role="group" aria-label="Outgoing ease">
              {KEYFRAME_EASES.map((ease) => (
                <button
                  key={ease}
                  type="button"
                  className={(activeKf.ease || DEFAULT_KEYFRAME_EASE) === ease ? '' : 'secondary'}
                  aria-pressed={(activeKf.ease || DEFAULT_KEYFRAME_EASE) === ease}
                  disabled={busy}
                  onClick={() => setEase(activeKf.frame, ease)}
                >
                  {ease}
                </button>
              ))}
            </div>
            <div className="video-kf-popover-actions">
              <button type="button" className="secondary" disabled={busy} onClick={() => setKfMenu(null)}>Close</button>
              {!activeIsEndpoint && (
                <button type="button" disabled={busy} onClick={() => deleteKf(activeKf.frame)}>Delete</button>
              )}
            </div>
          </div>
        )}
      </div>
      <div className="video-scrubber-row">
        <IconBtn
          icon={playing ? <IconPause /> : <IconPlay />}
          className="secondary"
          title={playing ? 'Pause: the playhead stays at this frame' : 'Play from In to Out, over and over'}
          label={playing ? 'Pause' : 'Play'}
          pressed={playing}
          disabled={busy}
          onClick={onPlay}
        />
        <span className="muted video-scrubber-meta">
          {activeHandle === 'in' ? 'start' : 'end'} {activeHandle === 'in' ? inF : outF}
          {' · '}
          {inF}–{outF} / {maxFrame}
          {keyframes.length ? ` · ${keyframes.length} kf` : ''}
          {img.fps ? ` · ${Number(img.fps).toFixed(1)} fps` : ''}
        </span>
        <span className="muted video-scrubber-hint">Shift+click add keyframe</span>
      </div>
    </div>
  )
}

function FocalStage({
  session, pending, setPending, onConfirm, onSaveKeyframe, onDiscard, showGrid,
  maskImage, showMask, maskInvert, maskHalfOpacity, maskFit,
  trimMode = false, onTrim, playing = false, playFrom, onPlayFrame, onStop,
}) {
  const [trimDraft, setTrimDraft] = useState(null)
  const canvasRef = useRef(null)
  const imgRef = useRef(null)
  const stageRef = useRef(null)
  const photoRef = useRef(null)
  const lastRight = useRef(0)
  const drag = useRef(null)
  const drawLatest = useRef(() => {})
  const pendingRef = useRef(pending)
  pendingRef.current = pending
  const img = session.images[session.current_idx]
  const focal = img ? focalFromImage(img, pending) : { x: 0, y: 0, cropScale: 1 }
  const stageSrc = originalStageSrc(img)
  const playingRef = useRef(playing)
  playingRef.current = playing
  const held = useRef(false) // the last frame played stays until its own picture is there

  // Playing: every frame is painted over the picture, with its own framing.
  useEffect(() => {
    if (!playing) return undefined
    const stop = new AbortController()
    playClip({
      img, from: playFrom, signal: stop.signal,
      show: (n, image) => { drawLatest.current({ n, image }); held.current = true; onPlayFrame(n) },
    }).catch((err) => onStop(err))
    return () => stop.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing, img?.id])

  function sourceSize() {
    const image = imgRef.current
    const srcW = image?.naturalWidth || 0
    const srcH = image?.naturalHeight || 0
    return {
      origW: srcW || img?.width || 1,
      origH: srcH || img?.height || 1,
    }
  }

  /** Photo box relative to the stage (for full-stage overlay mapping). */
  function photoLayout() {
    const stage = stageRef.current
    const photo = photoRef.current
    const image = imgRef.current
    if (!stage || !photo || !image) return null
    const stageRect = stage.getBoundingClientRect()
    const photoRect = photo.getBoundingClientRect()
    const dw = image.complete && image.naturalWidth > 0
      ? Math.max(1, Math.round(image.clientWidth))
      : 0
    const dh = image.complete && image.naturalWidth > 0
      ? Math.max(1, Math.round(image.clientHeight))
      : 0
    if (!dw || !dh) return null
    return {
      left: photoRect.left - stageRect.left,
      top: photoRect.top - stageRect.top,
      dw,
      dh,
      stageW: Math.max(1, Math.round(stage.clientWidth)),
      stageH: Math.max(1, Math.round(stage.clientHeight)),
    }
  }

  /** `live`: the frame being played, {n, image}. */
  function draw(live = null) {
    if (!live) {
      if (playingRef.current || (held.current && !imgRef.current?.complete)) return
      held.current = false
    }
    const canvas = canvasRef.current
    const image = live?.image || imgRef.current
    const stage = stageRef.current
    if (!img || !canvas || !image || !stage) return
    const layout = photoLayout()
    const stageW = Math.max(1, Math.round(stage.clientWidth))
    const stageH = Math.max(1, Math.round(stage.clientHeight))
    canvas.width = stageW
    canvas.height = stageH
    const ctx = canvas.getContext('2d')
    ctx.clearRect(0, 0, stageW, stageH)
    const showOverlay = Boolean(pending || img.focal)
    if (!layout) return
    const { left, top, dw, dh } = layout
    const at = (live && interpolateFromKeyframes(img.keyframes || [], live.n, { x: clampPlace(img.place_x), y: clampPlace(img.place_y) })) || focal
    if (live) blit(ctx, image, 0, 0, image.naturalWidth, image.naturalHeight, left, top, dw, dh)
    if (!showOverlay) {
      if (showMask && maskImage) {
        drawCompositionMask(ctx, maskImage, left, top, dw, dh, {
          invert: maskInvert,
          opacity: maskHalfOpacity ? 0.5 : 0.72,
          fit: maskFit,
        })
      }
      if (showGrid) {
        ctx.save()
        ctx.translate(left, top)
        drawRuleOfThirds(ctx, dw, dh)
        ctx.restore()
      }
      return
    }
    const { origW, origH } = sourceSize()
    const target = targetForMode(session)
    if (isPlace(img)) {
      drawPlaceOverlay(ctx, image, layout, origW, origH, target, at, live?.n ?? img.work_frame ?? 0)
      drawFocalMark(ctx, left + (at.x / origW) * dw, top + (at.y / origH) * dh)
      return
    }
    const frame = computeCropFrame(at.x, at.y, origW, origH, target.w, target.h, at.cropScale)
    const sample = computeCrop(at.x, at.y, origW, origH, target.w, target.h, at.cropScale)
    const box = cropToWidget(frame.x, frame.y, frame.w, frame.h, dw, dh, origW, origH)
    const boxStage = { x: left + box.x, y: top + box.y, w: box.w, h: box.h }
    // Dim the photo; the crop box is filled with the Preview-equivalent sample.
    ctx.fillStyle = 'rgba(8, 8, 14, 0.55)'
    ctx.fillRect(left, top, dw, dh)
    if (boxStage.w > 0 && boxStage.h > 0 && sample.w > 0 && sample.h > 0) {
      ctx.save()
      ctx.imageSmoothingEnabled = true
      ctx.imageSmoothingQuality = 'high'
      blit(
        ctx, image,
        sample.x, sample.y, sample.w, sample.h,
        boxStage.x, boxStage.y, boxStage.w, boxStage.h,
      )
      ctx.restore()
    }
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.95)'
    ctx.lineWidth = 2
    ctx.strokeRect(boxStage.x + 1, boxStage.y + 1, Math.max(0, boxStage.w - 2), Math.max(0, boxStage.h - 2))
    if (showMask && maskImage && boxStage.w > 0 && boxStage.h > 0) {
      drawCompositionMask(ctx, maskImage, boxStage.x, boxStage.y, boxStage.w, boxStage.h, {
        invert: maskInvert,
        opacity: maskHalfOpacity ? 0.5 : 0.72,
        fit: maskFit,
      })
    }
    if (showGrid && boxStage.w > 0 && boxStage.h > 0) {
      ctx.save()
      ctx.beginPath()
      ctx.rect(boxStage.x, boxStage.y, boxStage.w, boxStage.h)
      ctx.clip()
      ctx.translate(boxStage.x, boxStage.y)
      drawRuleOfThirds(ctx, boxStage.w, boxStage.h)
      ctx.restore()
    }
    drawFocalMark(ctx, left + (at.x / origW) * dw, top + (at.y / origH) * dh)
  }

  function drawFocalMark(ctx, fx, fy) {
    ctx.strokeStyle = pending ? '#f2a93b' : '#ff4a3d'
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.moveTo(fx - 12, fy)
    ctx.lineTo(fx + 12, fy)
    ctx.moveTo(fx, fy - 12)
    ctx.lineTo(fx, fy + 12)
    ctx.stroke()
    ctx.beginPath()
    ctx.arc(fx, fy, 6, 0, Math.PI * 2)
    ctx.stroke()
  }

  /** Place: the canvas frame sits where the focal lands; inside it the visible picture
   *  (trim ∩ photo) shows undimmed over a checkerboard (transparent in the export). */
  function drawPlaceOverlay(ctx, image, layout, origW, origH, target, at, frameN) {
    const { left, top, dw, dh } = layout
    let place = { x: clampPlace(img.place_x), y: clampPlace(img.place_y) }
    if (img.media_kind === 'video' && img.keyframes?.length) {
      const interp = interpolateFromKeyframes(img.keyframes, frameN, place)
      if (interp) place = { x: interp.placeX, y: interp.placeY }
    }
    const px = img.flip_h ? 1 - place.x : place.x
    const py = img.flip_v ? 1 - place.y : place.y
    const rect = computePlaceRect(at.x, at.y, origW, origH, target.w, target.h, at.cropScale, px, py)
    const fb = cropToWidget(rect.x, rect.y, rect.w, rect.h, dw, dh, origW, origH)
    const frame = { x: left + fb.x, y: top + fb.y, w: fb.w, h: fb.h }
    const trim = trimDraft || img.trim
    const vis = trim || [0, 0, origW, origH]
    const vb = cropToWidget(vis[0], vis[1], vis[2], vis[3], dw, dh, origW, origH)
    const visStage = { x: left + vb.x, y: top + vb.y, w: vb.w, h: vb.h }

    ctx.fillStyle = 'rgba(8, 8, 14, 0.55)'
    ctx.fillRect(left, top, dw, dh)
    if (frame.w > 0 && frame.h > 0) {
      ctx.save()
      ctx.beginPath()
      ctx.rect(frame.x, frame.y, frame.w, frame.h)
      ctx.clip()
      ctx.fillStyle = checkerPattern(ctx)
      ctx.fillRect(frame.x, frame.y, frame.w, frame.h)
      if (visStage.w > 0 && visStage.h > 0) {
        ctx.imageSmoothingEnabled = true
        ctx.imageSmoothingQuality = 'high'
        blit(ctx, image, vis[0], vis[1], vis[2], vis[3], visStage.x, visStage.y, visStage.w, visStage.h)
      }
      if (showMask && maskImage) {
        drawCompositionMask(ctx, maskImage, frame.x, frame.y, frame.w, frame.h, {
          invert: maskInvert,
          opacity: maskHalfOpacity ? 0.5 : 0.72,
          fit: maskFit,
        })
      }
      if (showGrid) {
        ctx.translate(frame.x, frame.y)
        drawRuleOfThirds(ctx, frame.w, frame.h)
      }
      ctx.restore()
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.95)'
      ctx.lineWidth = 2
      ctx.strokeRect(frame.x + 1, frame.y + 1, Math.max(0, frame.w - 2), Math.max(0, frame.h - 2))
    }
    if (trim || trimMode) {
      ctx.save()
      ctx.strokeStyle = '#f2a93b'
      ctx.lineWidth = 1.5
      ctx.setLineDash([5, 4])
      if (trim) ctx.strokeRect(visStage.x + 0.5, visStage.y + 0.5, visStage.w - 1, visStage.h - 1)
      ctx.restore()
    }
  }
  drawLatest.current = draw

  useEffect(() => {
    drawLatest.current()
  })

  useEffect(() => {
    const redraw = () => drawLatest.current()
    const stage = stageRef.current
    const image = imgRef.current
    const canvas = canvasRef.current
    if (!stage) return undefined
    const ro = new ResizeObserver(redraw)
    ro.observe(stage)
    if (image) ro.observe(image)
    window.addEventListener('resize', redraw)
    const onWheel = (e) => {
      e.preventDefault()
      e.stopPropagation()
      if (!img || playingRef.current) return
      const base = focalFromImage(img, pendingRef.current)
      const next = {
        ...base,
        index: img.id,
        autoCenter: false,
        saved: false,
        cropScale: isPlace(img)
          ? clampPlaceScale((base.cropScale ?? DEFAULT_CROP_SCALE) * (e.deltaY < 0 ? 1 / 1.08 : 1.08))
          : nudgeCropScale(base.cropScale ?? DEFAULT_CROP_SCALE, e.deltaY),
      }
      if (img.media_kind === 'video') {
        next.keyframeFrame = base.keyframeFrame ?? pendingRef.current?.keyframeFrame ?? img.work_frame ?? 0
      }
      setPending(next)
    }
    canvas?.addEventListener('wheel', onWheel, { passive: false })
    return () => {
      ro.disconnect()
      window.removeEventListener('resize', redraw)
      canvas?.removeEventListener('wheel', onWheel)
    }
  }, [img?.id, img?.filename, img, setPending])

  function toOrig(ev) {
    const layout = photoLayout()
    if (!layout || !img) return { x: 0, y: 0 }
    const stage = stageRef.current
    if (!stage) return { x: 0, y: 0 }
    const stageRect = stage.getBoundingClientRect()
    const { origW, origH } = sourceSize()
    const lx = ev.clientX - stageRect.left - layout.left
    const ly = ev.clientY - stageRect.top - layout.top
    const x = Math.max(0, Math.min(origW, (lx / layout.dw) * origW))
    const y = Math.max(0, Math.min(origH, (ly / layout.dh) * origH))
    const pt = withCropScale({ x, y, autoCenter: false }, img, pendingRef.current)
    if (img.media_kind === 'video') {
      pt.keyframeFrame = pendingRef.current?.keyframeFrame ?? img.work_frame ?? 0
    }
    return pt
  }

  /** Pointer position in source px, clamped to the photo (for the trim box). */
  function toSource(ev) {
    const layout = photoLayout()
    const stage = stageRef.current
    if (!layout || !stage) return null
    const stageRect = stage.getBoundingClientRect()
    const { origW, origH } = sourceSize()
    const lx = ev.clientX - stageRect.left - layout.left
    const ly = ev.clientY - stageRect.top - layout.top
    return {
      x: Math.max(0, Math.min(origW, (lx / layout.dw) * origW)),
      y: Math.max(0, Math.min(origH, (ly / layout.dh) * origH)),
    }
  }

  function trimFrom(a, b) {
    const x = Math.min(a.x, b.x)
    const y = Math.min(a.y, b.y)
    return [Math.round(x), Math.round(y), Math.round(Math.abs(b.x - a.x)), Math.round(Math.abs(b.y - a.y))]
  }

  const trimHandlers = {
    onDoubleClick: (e) => {
      if (e.button !== 0) return
      setTrimDraft(null)
      onTrim?.(null)
    },
    onContextMenu: (e) => e.preventDefault(),
    onPointerDown: (e) => {
      if (e.button === 1 && e.shiftKey) {
        e.preventDefault()
        onDiscard()
        return
      }
      if (e.button !== 0) return
      const pt = toSource(e)
      if (!pt) return
      e.preventDefault()
      drag.current = { pointerId: e.pointerId, start: pt, trim: true }
      try { e.currentTarget.setPointerCapture(e.pointerId) } catch { /* ignore */ }
    },
    onPointerMove: (e) => {
      if (!drag.current?.trim || drag.current.pointerId !== e.pointerId) return
      const pt = toSource(e)
      if (pt) setTrimDraft(trimFrom(drag.current.start, pt))
    },
    onPointerUp: (e) => {
      if (!drag.current?.trim || drag.current.pointerId !== e.pointerId) return
      try { e.currentTarget.releasePointerCapture(e.pointerId) } catch { /* ignore */ }
      const pt = toSource(e)
      const box = pt ? trimFrom(drag.current.start, pt) : null
      drag.current = null
      if (box && box[2] >= 4 && box[3] >= 4) {
        Promise.resolve(onTrim?.(box)).finally(() => setTrimDraft(null))
      } else {
        setTrimDraft(null)
      }
    },
    onPointerCancel: () => {
      drag.current = null
      setTrimDraft(null)
    },
  }

  function centerPending() {
    const { origW, origH } = sourceSize()
    const pt = withCropScale({ x: origW / 2, y: origH / 2, autoCenter: true }, img, pendingRef.current)
    if (img?.media_kind === 'video') {
      pt.keyframeFrame = pendingRef.current?.keyframeFrame ?? img.work_frame ?? 0
    }
    return pt
  }

  if (!img) return null

  const pointerHandlers = {
    onDoubleClick: (e) => {
      if (e.button !== 0 || !photoLayout()) return
      const pt = toOrig(e)
      setPending(pt)
      onConfirm(pt)
    },
    onContextMenu: (e) => e.preventDefault(),
    onPointerDown: (e) => {
      if (e.button === 1) {
        e.preventDefault()
        e.stopPropagation()
        if (e.shiftKey) onDiscard()
        return
      }
      if (e.button === 2) {
        e.preventDefault()
        const now = Date.now()
        const center = centerPending()
        if (now - lastRight.current < RIGHT_DOUBLE_MS) {
          lastRight.current = 0
          setPending(center)
          onConfirm(center)
        } else {
          lastRight.current = now
          setPending(center)
        }
        return
      }
      if (e.button !== 0 || !photoLayout()) return // no picture there yet (just after a pause): no place to take
      e.preventDefault()
      const pt = toOrig(e)
      setPending(pt)
      drag.current = {
        pointerId: e.pointerId,
        x: e.clientX,
        y: e.clientY,
        moved: false,
      }
      try { e.currentTarget.setPointerCapture(e.pointerId) } catch { /* ignore */ }
    },
    onPointerMove: (e) => {
      if (!drag.current || drag.current.pointerId !== e.pointerId) return
      const dx = e.clientX - drag.current.x
      const dy = e.clientY - drag.current.y
      if (!drag.current.moved && (dx * dx + dy * dy) < 9) return
      drag.current.moved = true
      setPending(toOrig(e))
    },
    onPointerUp: (e) => {
      if (!drag.current || drag.current.pointerId !== e.pointerId) return
      try { e.currentTarget.releasePointerCapture(e.pointerId) } catch { /* ignore */ }
      drag.current = null
      // Videos: write the keyframe as soon as the focal moves (click or drag).
      if (img?.media_kind === 'video' && onSaveKeyframe) {
        const pt = pendingRef.current
        if (pt) onSaveKeyframe(pt)
      }
    },
    onPointerCancel: (e) => {
      if (!drag.current || drag.current.pointerId !== e.pointerId) return
      drag.current = null
    },
  }

  return (
    <div className="stage" ref={stageRef}>
      <div className="stage-photo" ref={photoRef}>
        <img
          ref={imgRef}
          className="full"
          crossOrigin="anonymous"
          src={stageSrc}
          alt=""
          draggable={false}
          onLoad={() => drawLatest.current()}
        />
      </div>
      <canvas
        ref={canvasRef}
        className={`stage-overlay${trimMode ? ' trim-mode' : ''}`}
        {...(playing ? { onPointerDown: () => onStop(), onContextMenu: (e) => e.preventDefault() } : trimMode ? trimHandlers : pointerHandlers)}
      />
    </div>
  )
}

const TELL_MS = 100 // while a clip plays: how often the page around the picture follows
let previewSize = null // the frame's last size: the next picture starts with it, so nothing jumps while it loads
function sizePreview(canvas, stage, w, h) {
  previewSize = [w, h]
  for (const el of [canvas, stage]) { el.style.width = `${w}px`; el.style.height = `${h}px` }
}

function PreviewStage({
  session, onCommit, onSession, onError, showGrid, draftFlushRef,
  maskImage, showMask, maskInvert, maskHalfOpacity, maskFit,
  wrapNav, setWrapNav, compareApiRef,
  neighborLayout = 'off', neighborShare = 1, setNeighborShare, onGo, onHold, holdFlushRef,
}) {
  const viewportRef = useRef(null)
  const stageRef = useRef(null)
  const canvasRef = useRef(null)
  const imgRef = useRef(null)
  const drag = useRef(null)
  const drawLatest = useRef(() => {})
  const loadGenRef = useRef(0)
  const viewRef = useRef({ x: 0, y: 0, cropScale: 1, flipH: false, flipV: false })
  useLayoutEffect(() => {
    if (previewSize && canvasRef.current && stageRef.current) sizePreview(canvasRef.current, stageRef.current, ...previewSize)
  }, [])
  const img = session.images[session.current_idx]
  const prevImg = session.images[session.current_idx - 1]
  const nextImg = session.images[session.current_idx + 1]
  const isVideo = img?.media_kind === 'video'
  const [playFrame, setPlayFrame] = useState(null)
  const [playing, setPlaying] = useState(false)
  const [selectedKfFrame, setSelectedKfFrame] = useState(null)
  const keyframes = isVideo ? (img?.keyframes || []) : []
  const selectedKfRef = useRef(selectedKfFrame)
  selectedKfRef.current = selectedKfFrame
  const displayFrame = isVideo
    ? (playFrame != null ? playFrame : (img.work_frame ?? 0))
    : 0
  const playAt = useRef(null) // the frame shown right now; `playFrame` follows a few times a second
  // Freeze the <img> URL while playing — frames are painted from a prefetch
  // loop so thrashing src would only race the canvas.
  const sourceSrc = img
    ? (isVideo
      ? mediaUrl(
        'frame',
        img.id,
        `?frame=${playing ? (img.work_frame ?? displayFrame) : displayFrame}&n=${encodeURIComponent(img.filename)}&wf=${playing ? (img.work_frame ?? displayFrame) : displayFrame}`,
      )
      : mediaUrl('original', img.id, `?n=${encodeURIComponent(img.filename)}`))
    : ''
  const committed = useMemo(() => {
    const kfs = img?.keyframes || []
    const kf = selectedKfFrame != null
      ? kfs.find((k) => Number(k.frame) === selectedKfFrame)
      : null
    const framing = normalizeFraming(img?.framing)
    const placeX = clampPlace(img?.place_x)
    const placeY = clampPlace(img?.place_y)
    if (kf) {
      return {
        x: kf.focal_x,
        y: kf.focal_y,
        cropScale: clampScaleFor(img, kf.crop_scale ?? DEFAULT_CROP_SCALE),
        flipH: Boolean(img?.flip_h),
        flipV: Boolean(img?.flip_v),
        framing,
        placeX: clampPlace(kf.place_x ?? placeX),
        placeY: clampPlace(kf.place_y ?? placeY),
      }
    }
    const saved = savedFraming(img)
    return {
      ...saved,
      cropScale: clampScaleFor(img, saved.cropScale),
      flipH: Boolean(img?.flip_h),
      flipV: Boolean(img?.flip_v),
      framing,
    }
  }, [img, selectedKfFrame])
  const placeMode = committed.framing === 'place'
  const [snapGuides, setSnapGuides] = useState(null)
  const [draft, setDraft] = useState(committed)
  const [compare, setCompare] = useState(false)
  // -1 = previous fully on top, 0 = current only, +1 = next fully on top
  const [neighbor, setNeighbor] = useState(0)
  const [committing, setCommitting] = useState(false)
  const [focalPulse, setFocalPulse] = useState(0)
  const [sourceReady, setSourceReady] = useState(false)

  function nudgeNeedFocal() {
    if (img?.focal) return
    setFocalPulse((n) => n + 1)
  }

  useEffect(() => {
    setCompare(false)
    setNeighbor(0)
    setFocalPulse(0)
    setPlaying(false)
    setPlayFrame(null)
    setSelectedKfFrame(null)
  }, [img?.id])

  useEffect(() => {
    setDraft(committed)
  }, [img?.id, committed.x, committed.y, committed.cropScale, committed.flipH, committed.flipV,
    committed.framing, committed.placeX, committed.placeY])

  function clearCanvas() {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.clearRect(0, 0, canvas.width || 0, canvas.height || 0)
  }

  function drawDecoded(image, frameForInterp = null) {
    const canvas = canvasRef.current
    const viewport = viewportRef.current
    const stage = stageRef.current
    if (!img || !canvas || !image || !viewport || !stage) return false
    if (!image.complete || !image.naturalWidth) return false
    const target = targetForMode(session)
    // With neighbours shown the frame takes only part of the space along their axis.
    const maxW = Math.max(1, viewport.clientWidth * (neighborLayout === 'beside' ? neighborShare : 1))
    const maxH = Math.max(1, viewport.clientHeight * (neighborLayout === 'stacked' ? neighborShare : 1))
    const fit = Math.min(maxW / target.w, maxH / target.h)
    const dw = Math.max(1, Math.round(target.w * fit))
    const dh = Math.max(1, Math.round(target.h * fit))
    canvas.width = dw
    canvas.height = dh
    sizePreview(canvas, stage, dw, dh)
    const w = image.naturalWidth
    const h = image.naturalHeight
    let vx = viewRef.current.x
    let vy = viewRef.current.y
    let vScale = viewRef.current.cropScale
    let vPlace = { x: viewRef.current.placeX, y: viewRef.current.placeY }
    if (frameForInterp != null && img.keyframes?.length) {
      const interp = interpolateFromKeyframes(img.keyframes, frameForInterp, vPlace)
      if (interp) {
        vx = interp.x
        vy = interp.y
        vScale = interp.cropScale
        vPlace = { x: interp.placeX, y: interp.placeY }
      }
    }
    if (viewRef.current.framing === 'place') {
      const ctx = canvas.getContext('2d')
      ctx.clearRect(0, 0, dw, dh)
      drawPlaced(ctx, image, {
        ...viewRef.current, x: vx, y: vy, cropScale: vScale, placeX: vPlace.x, placeY: vPlace.y,
      }, target, dw, dh, img.trim)
      if (showGrid) drawRuleOfThirds(ctx, dw, dh)
      return true
    }
    const crop = computeCrop(
      vx, vy, w, h,
      target.w, target.h, vScale,
    )
    const ctx = canvas.getContext('2d')
    ctx.clearRect(0, 0, dw, dh)
    ctx.save()
    const { flipH, flipV } = viewRef.current
    if (flipH || flipV) {
      ctx.translate(flipH ? dw : 0, flipV ? dh : 0)
      ctx.scale(flipH ? -1 : 1, flipV ? -1 : 1)
    }
    blit(ctx, image, crop.x, crop.y, crop.w, crop.h, 0, 0, dw, dh)
    ctx.restore()
    if (showMask && maskImage) {
      drawCompositionMask(ctx, maskImage, 0, 0, dw, dh, {
        invert: maskInvert,
        opacity: maskHalfOpacity ? 0.5 : 0.72,
        fit: maskFit,
      })
    }
    if (showGrid) {
      drawRuleOfThirds(ctx, dw, dh)
    }
    return true
  }

  const drawFrame = useRef(drawDecoded)
  drawFrame.current = drawDecoded

  useEffect(() => {
    if (!playing || !isVideo || !img) return undefined
    const stop = new AbortController()
    playAt.current = null
    setSourceReady(true)
    let told = 0
    playClip({
      img, from: playFrame ?? img.work_frame, signal: stop.signal,
      show: (n, image) => {
        drawFrame.current(image, n)
        playAt.current = n
        const now = performance.now()
        if (now - told < TELL_MS) return
        told = now
        setPlayFrame(n)
      },
    }).catch((err) => {
      setPlaying(false)
      setPlayFrame(null)
      onError?.(err.message || String(err))
    })
    return () => stop.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing, isVideo, img?.id, img?.in_frame, img?.out_frame, img?.fps])

  async function togglePlay() {
    if (!isVideo) return
    if (playing) {
      setPlaying(false)
      const { frame, selected } = pauseAt({
        playFrame: playAt.current ?? playFrame, workFrame: img.work_frame, selected: selectedKfFrame, unsaved: dirty,
      })
      setSelectedKfFrame(selected)
      setPlayFrame(frame)
      try {
        const next = await api.videoRange({ index: img.id, work_frame: frame })
        onSession?.(next)
        setPlayFrame(null)
      } catch (err) {
        onError?.(err.message || String(err))
      }
      return
    }
    setPlaying(true)
  }

  async function selectKeyframe(frame) {
    if (!isVideo || playing) return false
    const kf = (img.keyframes || []).find((k) => Number(k.frame) === Number(frame))
    if (!kf) return false
    if (dirty && !(await commit())) return false // this keyframe's framing first
    setSelectedKfFrame(kf.frame)
    setDraft((d) => ({
      ...d,
      x: kf.focal_x,
      y: kf.focal_y,
      cropScale: clampScaleFor(img, kf.crop_scale),
      placeX: clampPlace(kf.place_x ?? img.place_x),
      placeY: clampPlace(kf.place_y ?? img.place_y),
    }))
    setCompare(false)
    setPlayFrame(kf.frame)
    try {
      const next = await api.videoRange({ index: img.id, work_frame: kf.frame })
      onSession?.(next)
    } catch (err) {
      onError?.(err.message || String(err))
      return false
    }
    return true
  }

  const togglePlayRef = useRef(togglePlay)
  togglePlayRef.current = togglePlay
  const selectKeyframeRef = useRef(selectKeyframe)
  selectKeyframeRef.current = selectKeyframe

  useEffect(() => {
    // During playback we paint from prefetched Images — don't wipe the stage
    // every time the reactive frame URL changes.
    if (playing && isVideo) return undefined
    loadGenRef.current += 1
    const token = loadGenRef.current
    setSourceReady(false)
    clearCanvas()
    const check = () => {
      if (token !== loadGenRef.current) return
      const image = imgRef.current
      if (!image) return
      let matches = false
      try {
        const abs = new URL(sourceSrc, window.location.href).href
        matches = image.currentSrc === abs || image.src === abs || image.getAttribute('src') === sourceSrc
      } catch {
        matches = image.getAttribute('src') === sourceSrc
      }
      if (matches && image.complete && image.naturalWidth) {
        setSourceReady(true)
        drawLatest.current()
      }
    }
    requestAnimationFrame(check)
  }, [img?.id, sourceSrc, playing, isVideo])

  const view = compare ? committed : draft
  viewRef.current = view
  const dirty = Boolean(img?.focal) && (
    Math.abs(draft.x - committed.x) > 0.5
    || Math.abs(draft.y - committed.y) > 0.5
    || Math.abs(draft.cropScale - committed.cropScale) > 0.001
    || Boolean(draft.flipH) !== Boolean(committed.flipH)
    || Boolean(draft.flipV) !== Boolean(committed.flipV)
    || Math.abs((draft.placeX ?? 0.5) - committed.placeX) > 1e-4
    || Math.abs((draft.placeY ?? 0.5) - committed.placeY) > 1e-4
  )
  /** Place fields for a commit (Fill sends none, so it keeps following the set default). */
  const placeFields = placeMode
    ? { framing: 'place', placeX: draft.placeX, placeY: draft.placeY }
    : {}

  async function commit() {
    if (!img || !dirty || committing) return false
    setCommitting(true)
    try {
      await onCommit({
        x: draft.x,
        y: draft.y,
        cropScale: draft.cropScale,
        flipH: Boolean(draft.flipH),
        flipV: Boolean(draft.flipV),
        autoCenter: false,
        keyframeFrame: selectedKfRef.current,
        ...placeFields,
      })
      setCompare(false)
      return true
    } catch (err) {
      onError?.(err.message || String(err))
      return false
    } finally {
      setCommitting(false)
    }
  }

  const commitRef = useRef(commit)
  commitRef.current = commit

  function stepNeighbor(delta) {
    setNeighbor((n) => {
      let next = Math.round((n + delta) * 10) / 10
      next = Math.max(-1, Math.min(1, next))
      if (!prevImg && next < 0) next = 0
      if (!nextImg && next > 0) next = 0
      return next
    })
  }

  const stepNeighborRef = useRef(stepNeighbor)
  stepNeighborRef.current = stepNeighbor

  useEffect(() => {
    if (!compareApiRef) return undefined
    compareApiRef.current = {
      dirty,
      compare,
      canToggle: dirty,
      canCommit: dirty && !compare && !committing,
      toggle: () => {
        if (!dirty) return false
        setCompare((v) => !v)
        return true
      },
      commit: () => {
        if (!dirty || compare || committing) return false
        return commitRef.current?.()
      },
      stepNeighbor: (delta) => {
        stepNeighborRef.current?.(delta)
        return true
      },
      nudgeNeedFocal: () => {
        if (img?.focal) return false
        setFocalPulse((n) => n + 1)
        return true
      },
      togglePlay: () => togglePlayRef.current?.(),
      selectKeyframe: (frame) => selectKeyframeRef.current?.(frame),
      playing,
      isVideo,
      selectedKfFrame,
    }
    return () => {
      if (compareApiRef) compareApiRef.current = null
    }
  }, [dirty, compare, committing, compareApiRef, img?.focal, playing, isVideo, selectedKfFrame])

  useEffect(() => {
    if (!draftFlushRef) return undefined
    if (dirty && img) {
      draftFlushRef.current = {
        x: draft.x,
        y: draft.y,
        cropScale: draft.cropScale,
        flipH: Boolean(draft.flipH),
        flipV: Boolean(draft.flipV),
        autoCenter: false,
        index: img.id,
        keyframeFrame: selectedKfFrame,
        ...placeFields,
      }
    } else {
      draftFlushRef.current = null
    }
    return () => {
      if (draftFlushRef) draftFlushRef.current = null
    }
  }, [dirty, draft.x, draft.y, draft.cropScale, draft.flipH, draft.flipV, draft.placeX, draft.placeY,
    placeMode, img, draftFlushRef, selectedKfFrame])

  function applyDraftScale(nextScale, x, y) {
    // Place scales around the focal freely: no edge bake.
    if (placeMode) return clampPlaceScale(nextScale)
    const image = imgRef.current
    if (!image?.naturalWidth) return clampCropScale(nextScale)
    const target = targetForMode(session)
    return bakeCropScale(
      x, y, image.naturalWidth, image.naturalHeight,
      target.w, target.h, clampCropScale(nextScale),
    )
  }

  function sourceMatches() {
    const image = imgRef.current
    if (!image || !sourceSrc) return false
    try {
      return image.currentSrc === new URL(sourceSrc, window.location.href).href
        || image.src === new URL(sourceSrc, window.location.href).href
        || image.getAttribute('src') === sourceSrc
    } catch {
      return image.getAttribute('src') === sourceSrc
    }
  }

  function draw() {
    // Playback paints via drawDecoded from prefetched frames — leave the
    // last good frame on the canvas instead of racing the <img> src churn.
    if (playing && isVideo) return
    const canvas = canvasRef.current
    const image = imgRef.current
    const viewport = viewportRef.current
    const stage = stageRef.current
    if (!img || !canvas || !image || !viewport || !stage) return
    if (!sourceReady || !sourceMatches() || !image.complete || !image.naturalWidth) {
      clearCanvas()
      return
    }
    const target = targetForMode(session)
    // With neighbours shown the frame takes only part of the space along their axis.
    const maxW = Math.max(1, viewport.clientWidth * (neighborLayout === 'beside' ? neighborShare : 1))
    const maxH = Math.max(1, viewport.clientHeight * (neighborLayout === 'stacked' ? neighborShare : 1))
    const fit = Math.min(maxW / target.w, maxH / target.h)
    const dw = Math.max(1, Math.round(target.w * fit))
    const dh = Math.max(1, Math.round(target.h * fit))
    canvas.width = dw
    canvas.height = dh
    sizePreview(canvas, stage, dw, dh)
    const w = image.naturalWidth
    const h = image.naturalHeight
    if (view.framing === 'place') {
      const ctx = canvas.getContext('2d')
      ctx.clearRect(0, 0, dw, dh)
      drawPlaced(ctx, image, view, target, dw, dh, img.trim)
      if (showMask && maskImage) {
        drawCompositionMask(ctx, maskImage, 0, 0, dw, dh, {
          invert: maskInvert,
          opacity: maskHalfOpacity ? 0.5 : 0.72,
          fit: maskFit,
        })
      }
      if (showGrid) drawRuleOfThirds(ctx, dw, dh)
      drawSnapGuides(ctx, snapGuides, dw, dh)
      return
    }
    // Focal stays in unflipped EXIF space; flip the drawn crop to match export
    // (flip image then crop around transformed focal ≡ crop then flip result).
    const crop = computeCrop(
      view.x, view.y, w, h,
      target.w, target.h, view.cropScale,
    )
    const ctx = canvas.getContext('2d')
    ctx.clearRect(0, 0, dw, dh)
    ctx.save()
    if (view.flipH || view.flipV) {
      ctx.translate(view.flipH ? dw : 0, view.flipV ? dh : 0)
      ctx.scale(view.flipH ? -1 : 1, view.flipV ? -1 : 1)
    }
    blit(ctx, image, crop.x, crop.y, crop.w, crop.h, 0, 0, dw, dh)
    ctx.restore()
    if (showMask && maskImage) {
      drawCompositionMask(ctx, maskImage, 0, 0, dw, dh, {
        invert: maskInvert,
        opacity: maskHalfOpacity ? 0.5 : 0.72,
        fit: maskFit,
      })
    }
    if (showGrid) {
      drawRuleOfThirds(ctx, dw, dh)
    }
  }
  drawLatest.current = draw

  useEffect(() => { drawLatest.current() })

  useEffect(() => {
    const redraw = () => drawLatest.current()
    const viewport = viewportRef.current
    const stage = stageRef.current
    if (!viewport) return undefined
    const ro = new ResizeObserver(redraw)
    ro.observe(viewport)
    window.addEventListener('resize', redraw)
    const onWheelNative = (e) => {
      if (!img?.focal) {
        e.preventDefault()
        nudgeNeedFocal()
        return
      }
      if (compare) return
      e.preventDefault()
      setDraft((d) => {
        const next = nudgeScale(d.cropScale, e.deltaY)
        return { ...d, cropScale: applyDraftScale(next, d.x, d.y) }
      })
      setCompare(false)
    }
    stage?.addEventListener('wheel', onWheelNative, { passive: false })
    return () => {
      ro.disconnect()
      window.removeEventListener('resize', redraw)
      stage?.removeEventListener('wheel', onWheelNative)
    }
  }, [img?.id, img?.focal, compare, placeMode])

  useEffect(() => {
    const onKey = (e) => {
      if (e.target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) return
      if (e.key === '<' || e.key === ',') {
        e.preventDefault()
        stepNeighborRef.current?.(-0.1)
      } else if (e.key === '>' || e.key === '.') {
        e.preventDefault()
        stepNeighborRef.current?.(0.1)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  function nudgeScale(scale, deltaY) {
    if (!placeMode) return nudgeCropScale(scale, deltaY)
    return clampPlaceScale(deltaY < 0 ? scale / 1.08 : scale * 1.08)
  }

  /** Place: move where the focal sits on the canvas (output space: no flip negation). */
  function movePlace(raw, snap) {
    const canvas = canvasRef.current
    const image = imgRef.current
    if (!canvas || !image?.naturalWidth) return
    const target = targetForMode(session)
    const dw = canvas.clientWidth || 1
    const dh = canvas.clientHeight || 1
    // raw is absolute (accumulated in the drag), so the latest draft from render is enough.
    let v = { ...draft, placeX: clampPlace(raw.x), placeY: clampPlace(raw.y) }
    if (snap) {
      const r = snapPlace(v, image.naturalWidth, image.naturalHeight, target, dw, dh, img.trim)
      v = { ...v, placeX: r.placeX, placeY: r.placeY }
      setSnapGuides(r.guides)
    } else {
      setSnapGuides(null)
    }
    setDraft(v)
    setCompare(false)
  }

  /** Place presets: fit / fill size (and center the picture), 1:1 (scale only), center. */
  function applyPlacePreset(preset) {
    const image = imgRef.current
    if (!img?.focal) {
      nudgeNeedFocal()
      return
    }
    if (!image?.naturalWidth || compare) return
    const w = image.naturalWidth
    const h = image.naturalHeight
    const target = targetForMode(session)
    setDraft((d) => {
      let v = d
      if (preset !== 'center') {
        v = { ...v, cropScale: placePresetCropScale(preset, w, h, target.w, target.h, img.trim) }
      }
      if (preset !== '1:1') v = { ...v, ...centeredPlace(v, w, h, target, img.trim) }
      return v
    })
    setCompare(false)
  }

  function panBy(dx, dy) {
    const canvas = canvasRef.current
    const image = imgRef.current
    if (!canvas || !image?.naturalWidth) return
    const target = targetForMode(session)
    const w = image.naturalWidth
    const h = image.naturalHeight
    const crop = computeCrop(
      draft.x, draft.y, w, h,
      target.w, target.h, draft.cropScale,
    )
    const sx = crop.w / canvas.clientWidth
    const sy = crop.h / canvas.clientHeight
    // Negate screen deltas under canvas flips so drag direction matches content.
    let panDx = dx
    let panDy = dy
    if (draft.flipH) panDx = -panDx
    if (draft.flipV) panDy = -panDy
    setDraft((d) => {
      const x = Math.max(0, Math.min(w, d.x - panDx * sx))
      const y = Math.max(0, Math.min(h, d.y - panDy * sy))
      return {
        ...d,
        x,
        y,
        cropScale: bakeCropScale(
          x, y, w, h,
          target.w, target.h, d.cropScale,
        ),
      }
    })
    setCompare(false)
  }

  function toggleFlip(axis) {
    if (!img?.focal) {
      nudgeNeedFocal()
      return
    }
    // Focal stays in unflipped space; canvas scale flips the preview (and export
    // applies the same flips to the full bitmap before cropping).
    setDraft((d) => {
      if (axis === 'h') return { ...d, flipH: !d.flipH }
      return { ...d, flipV: !d.flipV }
    })
    setCompare(false)
  }

  function nudgeZoom(deltaY) {
    if (!img?.focal) {
      nudgeNeedFocal()
      return
    }
    if (compare) return
    setDraft((d) => {
      const next = nudgeScale(d.cropScale, deltaY)
      return { ...d, cropScale: applyDraftScale(next, d.x, d.y) }
    })
    setCompare(false)
  }

  function onPointerDown(e) {
    if (!img?.focal) {
      if (e.button === 0 || e.button === 1) {
        e.preventDefault()
        nudgeNeedFocal()
      }
      return
    }
    if (compare) return
    if (e.button === 0 && placeMode) {
      e.preventDefault()
      const canvas = canvasRef.current
      drag.current = {
        mode: 'place',
        x: e.clientX,
        y: e.clientY,
        rx: draft.placeX ?? 0.5,
        ry: draft.placeY ?? 0.5,
        w: canvas?.clientWidth || 1,
        h: canvas?.clientHeight || 1,
      }
      e.currentTarget.setPointerCapture(e.pointerId)
    } else if (e.button === 0) {
      e.preventDefault()
      drag.current = { mode: 'pan', x: e.clientX, y: e.clientY }
      e.currentTarget.setPointerCapture(e.pointerId)
    } else if (e.button === 1) {
      e.preventDefault()
      drag.current = { mode: 'zoom', y: e.clientY, scale: draft.cropScale }
      e.currentTarget.setPointerCapture(e.pointerId)
    }
  }

  function onPointerMove(e) {
    if (!drag.current) return
    if (drag.current.mode === 'place') {
      const d = drag.current
      const rx = d.rx + (e.clientX - d.x) / d.w
      const ry = d.ry + (e.clientY - d.y) / d.h
      drag.current = { ...d, x: e.clientX, y: e.clientY, rx, ry }
      movePlace({ x: rx, y: ry }, !e.altKey)
    } else if (drag.current.mode === 'pan') {
      const dx = e.clientX - drag.current.x
      const dy = e.clientY - drag.current.y
      drag.current = { ...drag.current, x: e.clientX, y: e.clientY }
      panBy(dx, dy)
    } else if (drag.current.mode === 'zoom') {
      const dy = e.clientY - drag.current.y
      const raw = drag.current.scale * (2 ** (dy / 180))
      const next = placeMode ? clampPlaceScale(raw) : clampCropScale(raw)
      setDraft((d) => ({ ...d, cropScale: applyDraftScale(next, d.x, d.y) }))
      setCompare(false)
    }
  }

  function onPointerUp(e) {
    if (drag.current) {
      drag.current = null
      setSnapGuides(null)
      try { e.currentTarget.releasePointerCapture(e.pointerId) } catch { /* ignore */ }
    }
  }

  function onSourceLoad() {
    const token = loadGenRef.current
    const image = imgRef.current
    if (!image || token !== loadGenRef.current) return
    if (!sourceMatches() || !image.complete || !image.naturalWidth) return
    setSourceReady(true)
    drawLatest.current()
  }

  const shareDrag = useRef(null)
  function beginShareDrag() {
    const viewport = viewportRef.current
    const stage = stageRef.current
    if (!viewport || !stage) return
    const stacked = neighborLayout === 'stacked'
    shareDrag.current = {
      frame: stacked ? stage.offsetHeight : stage.offsetWidth,
      space: Math.max(1, stacked ? viewport.clientHeight : viewport.clientWidth),
    }
  }
  /** grow: px the frame edge moved outward; the frame stays centred, so it grows twice that. */
  function dragShare(grow) {
    const s = shareDrag.current
    if (!s || !setNeighborShare) return
    const next = (s.frame + 2 * grow) / s.space
    setNeighborShare(Math.round(Math.min(1, Math.max(0.2, next)) * 1000) / 1000)
  }

  if (!img) return null

  function neighborMedia(other) {
    if (!other) return null
    return other.focal
      ? alignedPreviewUrl(other, session.alignment_mode, session.target_width, session.target_height)
      : mediaUrl('original', other.id, `?n=${encodeURIComponent(other.filename)}`)
  }

  const showPrev = neighbor < 0
  const showNext = neighbor > 0
  const neighborOpacity = Math.abs(neighbor)
  const neighborSrc = showPrev ? neighborMedia(prevImg) : showNext ? neighborMedia(nextImg) : null

  const target = targetForMode(session)
  const zoomLabel = img.focal && placeMode
    ? `${placeScale(img.width || 1, img.height || 1, target.w, target.h, view.cropScale).toFixed(2)}× pixels`
    : img.focal
    ? `${zoomFactor(
      view.x, view.y, img.width || 0, img.height || 0,
      target.w, target.h, view.cropScale,
    ).toFixed(2)}×`
    : '—'

  const prevDisabled = !prevImg || neighbor <= -1
  const nextDisabled = !nextImg || neighbor >= 1
  const overlayAmt = Math.round(neighborOpacity * 100)
  const prevOverlayTitle = !prevImg
    ? 'No previous overlay'
    : showPrev
      ? `Previous overlay · ${overlayAmt}%`
      : 'Previous overlay (−10%)'
  const nextOverlayTitle = !nextImg
    ? 'No next overlay'
    : showNext
      ? `Next overlay · ${overlayAmt}%`
      : 'Next overlay (+10%)'

  return (
    <div className="workspace preview">
      <div className="preview-toolbar">
        <div className="preview-toolbar-left">
          <IconBtn
            icon={<IconShowSlot />}
            title={
              !img.focal
                ? 'Set a focal on Original first'
                : dirty
                  ? 'Toggle saved vs draft framing (C)'
                  : 'Make a pan/zoom change to enable Compare'
            }
            label="Compare"
            selected={compare}
            disabled={Boolean(img.focal) && !dirty}
            onClick={() => {
              if (!img.focal) {
                nudgeNeedFocal()
                return
              }
              setCompare((v) => !v)
            }}
          />
          <IconBtn
            icon={<IconCommit />}
            title={!img.focal ? 'Set a focal on Original first' : committing ? 'Saving…' : 'Commit draft framing (Enter)'}
            label={committing ? 'Saving' : 'Commit'}
            className=""
            disabled={Boolean(img.focal) && (!dirty || committing || compare)}
            onClick={() => {
              if (!img.focal) {
                nudgeNeedFocal()
                return
              }
              commit()
            }}
          />
          <IconBtn
            icon={<IconFlipX />}
            title={!img.focal ? 'Set a focal on Original first' : 'Flip on the X axis (upside down)'}
            label="Flip X (upside down)"
            pressed={Boolean(view.flipV)}
            disabled={Boolean(img.focal) && compare}
            onClick={() => toggleFlip('v')}
          />
          <IconBtn
            icon={<IconFlipY />}
            title={!img.focal ? 'Set a focal on Original first' : 'Flip on the Y axis (left ↔ right)'}
            label="Flip Y (left ↔ right)"
            pressed={Boolean(view.flipH)}
            disabled={Boolean(img.focal) && compare}
            onClick={() => toggleFlip('h')}
          />
          <IconBtn
            icon={<IconZoomOut />}
            title={img.focal ? `Zoom out (now ${zoomLabel})` : 'Zoom out'}
            label="Zoom out"
            disabled={!img.focal || compare}
            onClick={() => nudgeZoom(1)}
          />
          <IconBtn
            icon={<IconZoomIn />}
            title={img.focal ? `Zoom in (now ${zoomLabel})` : 'Zoom in'}
            label="Zoom in"
            disabled={!img.focal || compare}
            onClick={() => nudgeZoom(-1)}
          />
          {placeMode && (
            <>
              <span className="toolbar-sep" aria-hidden="true" />
              <IconBtn
                icon={<IconPlaceFit />}
                title="Fit: whole picture inside the canvas, centered"
                label="Fit"
                disabled={!img.focal || compare}
                onClick={() => applyPlacePreset('fit')}
              />
              <IconBtn
                icon={<IconPlaceFill />}
                title="Fill: picture covers the canvas, centered"
                label="Fill size"
                disabled={!img.focal || compare}
                onClick={() => applyPlacePreset('fill')}
              />
              <IconBtn
                icon={<IconPlaceActual />}
                title="1:1: one source pixel per canvas pixel"
                label="Actual size"
                disabled={!img.focal || compare}
                onClick={() => applyPlacePreset('1:1')}
              />
              <IconBtn
                icon={<IconPlaceCenter />}
                title="Center the picture on the canvas"
                label="Center"
                disabled={!img.focal || compare}
                onClick={() => applyPlacePreset('center')}
              />
            </>
          )}
        </div>
        <div className="preview-toolbar-center">
          <IconBtn
            icon={<IconOverlayPrev />}
            className="secondary icon-btn-overlay"
            title={prevOverlayTitle}
            label="Previous overlay"
            disabled={prevDisabled}
            onClick={() => stepNeighbor(-0.1)}
          />
          <IconBtn
            icon={<IconOverlayClear />}
            className="secondary icon-btn-overlay"
            title={neighbor === 0 ? 'No overlay' : `Clear overlay (${overlayAmt}%)`}
            label="Clear overlay"
            disabled={neighbor === 0}
            onClick={() => setNeighbor(0)}
          />
          <IconBtn
            icon={<IconOverlayNext />}
            className="secondary icon-btn-overlay"
            title={nextOverlayTitle}
            label="Next overlay"
            disabled={nextDisabled}
            onClick={() => stepNeighbor(0.1)}
          />
        </div>
        <div className="preview-toolbar-right">
          {img && !isVideo && (
            <HoldControl
              key={img.filename}
              frames={img.hold_frames}
              flushRef={holdFlushRef}
              onChange={((name) => (frames) => onHold(name, frames))(img.filename)}
            />
          )}
          {isVideo && (
            <IconBtn
              icon={playing ? <IconPause /> : <IconPlay />}
              title={playing ? 'Pause playback (Space)' : 'Play in→out range (Space)'}
              label={playing ? 'Pause' : 'Play'}
              pressed={playing}
              onClick={() => togglePlay()}
            />
          )}
          <IconBtn
            icon={<IconWrap />}
            title={wrapNav ? 'Wrapping on: arrows loop the list' : 'Wrapping off: stop at first/last'}
            label={wrapNav ? 'Wrap on' : 'Wrap off'}
            pressed={wrapNav}
            onClick={() => setWrapNav((v) => !v)}
          />
        </div>
      </div>
      <div className={`preview-viewport neighbors-${neighborLayout}`} ref={viewportRef}>
        <div className="preview-frame-wrap">
        {neighborLayout !== 'off' && (
          <>
            <NeighborCell side="prev" img={prevImg} session={session} onGo={() => onGo?.(session.current_idx - 1)} />
            <NeighborCell side="next" img={nextImg} session={session} onGo={() => onGo?.(session.current_idx + 1)} />
            <SplitHandle
              axis={neighborLayout === 'stacked' ? 'y' : 'x'}
              className="preview-share-handle prev"
              onBegin={() => beginShareDrag()}
              onDrag={(d) => dragShare(-d)}
              onReset={() => setNeighborShare?.(DEFAULT_PREVIEW_SHARE[neighborLayout])}
            />
            <SplitHandle
              axis={neighborLayout === 'stacked' ? 'y' : 'x'}
              className="preview-share-handle next"
              onBegin={() => beginShareDrag()}
              onDrag={(d) => dragShare(d)}
              onReset={() => setNeighborShare?.(DEFAULT_PREVIEW_SHARE[neighborLayout])}
            />
          </>
        )}
        <div
          className={`preview-frame ${img.focal && !compare ? 'interactive' : ''}${sourceReady ? '' : ' is-loading'}${view.framing === 'place' ? ' place' : ''}`}
          ref={stageRef}
          style={{ opacity: (sourceReady || (playing && isVideo)) ? 1 : 0 }}
        >
          <img
            ref={imgRef}
            className="preview-source"
            crossOrigin="anonymous"
            src={sourceSrc}
            alt=""
            draggable={false}
            onLoad={onSourceLoad}
          />
          <canvas
            ref={canvasRef}
            className="preview-base"
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            onPointerCancel={onPointerUp}
            onContextMenu={(e) => e.preventDefault()}
          />
          {neighborSrc && neighborOpacity > 0 && (
            <img
              className="preview-neighbor"
              crossOrigin="anonymous"
              src={neighborSrc}
              alt=""
              draggable={false}
              style={{ opacity: neighborOpacity }}
            />
          )}
          {!img.focal && (
            <span
              key={focalPulse || 'idle'}
              className={`stage-note need-focal${focalPulse ? ' is-pulsing' : ''}`}
              role="status"
            >
              Set a focal on Original to fine-tune
            </span>
          )}
          {compare && <span className="stage-note">Compare: saved</span>}
          {isVideo && playing && (() => {
            const inF = img.in_frame ?? 0
            const outF = img.out_frame ?? Math.max(0, (img.frame_count || 1) - 1)
            const span = Math.max(1, outF - inF)
            const cur = Math.max(inF, Math.min(outF, displayFrame))
            const trimIdx = cur - inF
            const trimTotal = outF - inF
            const pct = (trimIdx / span) * 100
            return (
              <div
                className="preview-play-progress"
                role="progressbar"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={Math.round(pct)}
                title={`${trimIdx} / ${trimTotal} of trim`}
              >
                <div style={{ width: `${pct}%` }} />
                <span className="preview-play-fraction">{trimIdx}/{trimTotal}</span>
              </div>
            )
          })()}
        </div>
        </div>
      </div>
    </div>
  )
}

/** A finished neighbouring frame against the Preview frame, at the same scale (clipped by the viewport). */
function NeighborCell({ side, img, session, onGo }) {
  const label = side === 'prev' ? 'Previous' : 'Next'
  if (!img) return <div className={`preview-neighbor-cell ${side} empty`} aria-hidden="true" />
  const src = sequenceUrl(img, session.alignment_mode, session.target_width, session.target_height)
  return (
    <button
      type="button"
      className={`preview-neighbor-cell ${side}`}
      title={`${label}: ${img.filename}${img.focal ? '' : ' (no focal point yet: centred)'}. Click to go there`}
      aria-label={`Go to the ${label.toLowerCase()} picture`}
      onClick={onGo}
    >
      <img crossOrigin="anonymous" src={src} alt="" draggable={false} />
      <span className="preview-neighbor-label">{label}</span>
    </button>
  )
}

// ------------------------------------------------------------------ Montage tags (montage.json)

const EMPTY_TAGS = { loading: true, available: false, error: null, folder_tags: [], files: {}, vocabulary: {} }
const TAG_SUGGESTIONS = 8

/** Tags typed in an input: comma/semicolon separated, lowercase, inner spaces as '_' (server rule). */
function splitTagInput(text) {
  return String(text || '')
    .split(/[,;]/)
    .map((t) => t.trim().toLowerCase().replace(/\s+/g, '_'))
    .filter(Boolean)
}

/** Suggestions for the segment being typed: prefix matches first, then word / substring
 *  matches; tags already used in this folder rank above the library's. */
function rankTags(vocabulary, localCounts, exclude, query, limit = TAG_SUGGESTIONS) {
  const q = query.trim()
  const rows = []
  for (const [tag, total] of Object.entries(vocabulary || {})) {
    if (exclude?.has(tag)) continue
    let rank
    if (!q) rank = localCounts[tag] ? 0 : 1
    else if (tag === q) continue
    else if (tag.startsWith(q)) rank = 0
    else if (tag.includes(`_${q}`) || tag.includes(`-${q}`)) rank = 1
    else if (tag.includes(q)) rank = 2
    else continue
    rows.push([tag, rank, localCounts[tag] || 0, Number(total) || 0])
  }
  rows.sort((a, b) => a[1] - b[1] || b[2] - a[2] || b[3] - a[3] || a[0].localeCompare(b[0]))
  return rows.slice(0, limit).map((r) => ({ tag: r[0], here: r[2], total: r[3] }))
}

/** The session folder's montage.json tags, loaded per folder / file count, plus an edit call. */
function useMontageTags(session, setError) {
  const [info, setInfo] = useState(EMPTY_TAGS)
  const folder = session?.input_folder
  const count = session?.images?.length || 0
  useEffect(() => {
    if (!folder) return undefined
    let alive = true
    api.tags()
      .then((data) => { if (alive) setInfo({ ...EMPTY_TAGS, ...data, loading: false }) })
      .catch((err) => { if (alive) setInfo({ ...EMPTY_TAGS, loading: false, error: err.message }) })
    return () => { alive = false }
  }, [folder, count])

  /** Resolves true when saved; on failure shows the toast and resolves false. */
  const edit = useCallback(async (files, add = [], remove = []) => {
    if (!files?.length || (!add.length && !remove.length)) return true
    try {
      const res = await api.editTags({ files, add, remove })
      setInfo((prev) => {
        const vocab = { ...prev.vocabulary }
        for (const [name, tags] of Object.entries(res.files || {})) {
          const before = new Set(prev.files?.[name] || [])
          for (const t of tags) if (!before.has(t)) vocab[t] = (vocab[t] || 0) + 1
        }
        return { ...prev, files: { ...prev.files, ...res.files }, vocabulary: vocab }
      })
      return true
    } catch (err) {
      setError(err.message)
      return false
    }
  }, [setError])

  const localCounts = useMemo(() => {
    const c = {}
    for (const tags of Object.values(info.files || {})) for (const t of tags) c[t] = (c[t] || 0) + 1
    return c
  }, [info.files])

  return { info, edit, localCounts }
}

/** Text field with autocomplete from the vocabulary. Enter adds (comma separates several),
 *  ↑↓ pick a suggestion, Tab completes, Esc leaves. Keys never reach the Aligner hotkeys. */
function TagInput({
  vocabulary, localCounts, exclude, onAdd, onBackspaceEmpty, inputRef, disabled,
  placeholder, label, dropUp = false, autoFocus = false,
}) {
  const [text, setText] = useState('')
  const [open, setOpen] = useState(false)
  const [hi, setHi] = useState(-1)
  const listId = `tag-suggest-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`
  const segments = text.split(/[,;]/)
  const query = segments[segments.length - 1].trim().toLowerCase().replace(/\s+/g, '_')
  const head = segments.slice(0, -1).join(',')
  const typed = useMemo(() => new Set(splitTagInput(head)), [head])
  const suggestions = useMemo(() => {
    const ex = new Set([...(exclude || []), ...typed])
    return rankTags(vocabulary, localCounts, ex, query)
  }, [vocabulary, localCounts, exclude, typed, query])
  const showList = open && !disabled && suggestions.length > 0

  const commit = async (raw) => {
    const tags = splitTagInput(raw)
    if (!tags.length) return
    setHi(-1)
    // Keep the text when the save is refused, so nothing typed is lost.
    if ((await onAdd(tags)) !== false) setText('')
  }
  const withSegment = (tag) => [...segments.slice(0, -1), tag].join(', ')

  const onKeyDown = (e) => {
    e.stopPropagation()
    const k = e.key
    if (k === 'Escape') {
      e.preventDefault()
      setOpen(false)
      e.currentTarget.blur()
    } else if (k === 'ArrowDown' && suggestions.length) {
      e.preventDefault()
      setOpen(true)
      setHi((h) => Math.min(suggestions.length - 1, h + 1))
    } else if (k === 'ArrowUp' && suggestions.length) {
      e.preventDefault()
      setHi((h) => Math.max(-1, h - 1))
    } else if (k === 'Tab' && showList && query) {
      e.preventDefault()
      setText(withSegment(suggestions[Math.max(0, hi)].tag))
    } else if (k === 'Enter') {
      e.preventDefault()
      if (showList && hi >= 0 && suggestions[hi]) commit(withSegment(suggestions[hi].tag))
      else commit(text)
    } else if (k === 'Backspace' && !text && onBackspaceEmpty) {
      e.preventDefault()
      onBackspaceEmpty()
    }
  }

  return (
    <div className={`tag-input${dropUp ? ' drop-up' : ''}`}>
      <input
        ref={inputRef}
        type="text"
        value={text}
        disabled={disabled}
        placeholder={placeholder}
        title={label}
        aria-label={label}
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={showList}
        aria-controls={listId}
        aria-activedescendant={showList && hi >= 0 ? `${listId}-${hi}` : undefined}
        autoComplete="off"
        spellCheck={false}
        autoFocus={autoFocus}
        onChange={(e) => { setText(e.target.value); setOpen(true); setHi(-1) }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={onKeyDown}
        onKeyUp={(e) => e.stopPropagation()}
      />
      {showList && (
        <ul className="tag-suggest" id={listId} role="listbox" aria-label="Tag suggestions">
          {suggestions.map((s, i) => (
            <li
              key={s.tag}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === hi}
              title={`${s.tag} — ${s.here ? `${s.here} here, ` : ''}${s.total} in library and folder`}
              onMouseDown={(e) => { e.preventDefault(); commit(withSegment(s.tag)) }}
              onMouseEnter={() => setHi(i)}
            >
              <span className="tag-suggest-name">{s.tag}</span>
              <span className="tag-count">{s.here ? `${s.here} here` : s.total}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** One tag. × removes it; a partial tag (some of the selection) also offers + to give it to all. */
function TagChip({ tag, onRemove, removeTitle, onAddAll, addTitle, count, total, muted, title }) {
  const partial = total != null && count < total
  return (
    <span
      className={`tag-chip${muted ? ' muted' : ''}${partial ? ' partial' : ''}`}
      title={title || (partial ? `${tag} — on ${count} of ${total}` : tag)}
    >
      <span className="tag-chip-name">{tag}</span>
      {partial && <span className="tag-chip-count">{count}/{total}</span>}
      {partial && onAddAll && (
        <IconBtn icon={<IconAdd />} title={addTitle} label={addTitle} onClick={onAddAll} />
      )}
      {onRemove && (
        <IconBtn icon={<IconClose />} title={removeTitle} label={removeTitle} onClick={onRemove} />
      )}
    </span>
  )
}

/** Original tab: the current file's tags, an input (T) and the folder's own tags (read-only). */
function TagStrip({ tagState, filename, inputRef }) {
  const { info, edit, localCounts } = tagState
  const tags = useMemo(() => (filename && info.files?.[filename]) || [], [info.files, filename])
  const unavailable = !info.loading && !info.available
  const exclude = useMemo(() => new Set(tags), [tags])
  return (
    <div className="tag-strip" role="group" aria-label="Montage tags for this file">
      <span
        className="tag-strip-label"
        title={info.sidecar ? `Montage tags, saved in ${info.sidecar}` : 'Montage tags (montage.json)'}
      >
        <IconTag />
        Tags
      </span>
      <TagInput
        inputRef={inputRef}
        vocabulary={info.vocabulary}
        localCounts={localCounts}
        exclude={exclude}
        disabled={unavailable || info.loading || !filename}
        dropUp
        placeholder={unavailable ? 'Tags unavailable' : 'Add tag (T)'}
        label="Add tags to this file (T) — Enter adds, comma separates, Esc leaves"
        onAdd={(add) => edit([filename], add, [])}
        onBackspaceEmpty={tags.length ? () => edit([filename], [], [tags[tags.length - 1]]) : undefined}
      />
      <div className="tag-chips">
        {tags.map((t) => (
          <TagChip
            key={`t-${t}`}
            tag={t}
            removeTitle={`Remove tag “${t}”`}
            onRemove={() => edit([filename], [], [t])}
          />
        ))}
        {(info.folder_tags || []).map((t) => (
          <TagChip
            key={`f-${t}`}
            tag={t}
            muted
            title={`${t} — folder tag in montage.json (applies to every file here)`}
          />
        ))}
        {unavailable && (
          <span className="tag-status" title={info.error || ''}>
            {info.error || 'Tags unavailable'}
          </span>
        )}
      </div>
    </div>
  )
}

/** Arrange tab: the multi-selection's tags (all / some), remove from all, add to all. */
function ArrangeTagsPanel({ tagState, files, open, setOpen, rootRef }) {
  const { info, edit, localCounts } = tagState
  const n = files.length
  const unavailable = !info.loading && !info.available
  const rows = useMemo(() => {
    const c = {}
    for (const f of files) for (const t of info.files?.[f] || []) c[t] = (c[t] || 0) + 1
    // Alphabetical, so adding or removing a tag never reorders the chips under the pointer.
    return Object.entries(c).sort((a, b) => a[0].localeCompare(b[0]))
  }, [files, info.files])
  const onAll = useMemo(() => new Set(rows.filter(([, c]) => c === n).map(([t]) => t)), [rows, n])
  const what = n === 1 ? '1 selected' : `${n} selected`
  return (
    <div className="image-facts tags-panel" ref={rootRef}>
      <button
        type="button"
        className="facts-toggle"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        title={`Tags of the ${what} (T)`}
        aria-label={`Tags of the ${what} (T)`}
      >
        <span className="facts-role">Tags</span>
        <span>{what}</span>
        <span className="facts-caret" aria-hidden="true">{open ? '▴' : '▾'}</span>
      </button>
      {open && (
        <div ref={keepInView} className="facts-panel tags-facts-panel">
          <div>
            <div className="panel-section-label">On the {what}</div>
            <div className="tag-chips wrap">
              {rows.map(([t, c]) => (
                <TagChip
                  key={t}
                  tag={t}
                  count={c}
                  total={n}
                  title={c === n ? `${t} — on all ${what}` : `${t} — on ${c} of ${n}`}
                  addTitle={`Add “${t}” to all ${what}`}
                  onAddAll={() => edit(files, [t], [])}
                  removeTitle={`Remove “${t}” from all ${what}`}
                  onRemove={() => edit(files, [], [t])}
                />
              ))}
              {!rows.length && <span className="muted">{unavailable ? '—' : 'No tags yet'}</span>}
            </div>
          </div>
          <div>
            <div className="panel-section-label">Add to all</div>
            <TagInput
              vocabulary={info.vocabulary}
              localCounts={localCounts}
              exclude={onAll}
              disabled={unavailable || info.loading || !n}
              autoFocus
              placeholder={unavailable ? 'Tags unavailable' : 'Tag, tag…'}
              label={`Add tags to all ${what} — Enter adds, comma separates, Esc closes`}
              onAdd={(add) => edit(files, add, [])}
            />
          </div>
          {unavailable && <div className="tag-status" role="alert">{info.error || 'Tags unavailable'}</div>}
        </div>
      )}
    </div>
  )
}

const KEY_WAIT_MS = 2000
const NO_ANSWER_MS = 10000
const noAnswer = () => new Promise((_, no) => { setTimeout(() => no(new Error('the engine does not answer')), NO_ANSWER_MS) })

export default function Aligner({ session, setSession: show, batchMode, onFinished, theme = 'dark', onToggleTheme, onOpenHelp }) {
  const [tab, setTab] = useState('original')
  const [pending, setPending] = useState(null)
  const [exportOpen, setExportOpen] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [exportDone, setExportDone] = useState(false)
  const [resetOpen, setResetOpen] = useState(false)
  const [resetting, setResetting] = useState(false)
  const [clearSlotOpen, setClearSlotOpen] = useState(false)
  const [clearSlotTarget, setClearSlotTarget] = useState(null)
  const [clearingSlot, setClearingSlot] = useState(false)
  const [progress, setProgress] = useState(null)
  const [exportError, setExportError] = useState('')
  // Where this export goes; starts at the working directory's mode each time the dialog opens.
  const [exportMode, setExportMode] = useState(session.export_mode || 'copy')
  async function openExport() {
    try {
      await stopPlaying()
      await flushPending() // the picture being worked on exports as it looks now
    } catch (err) {
      setError(err.message)
      return
    }
    setExportMode(session.export_mode || 'copy')
    setExportOpen(true)
  }
  const [error, setError] = useState('')
  const [playerOpen, setPlayerOpen] = useState(false)
  const [montage, setMontage] = useState(null) // { available } from GET /montage
  const [montageNote, setMontageNote] = useState('')
  const [stillsRun, setStillsRun] = useState(null) // {done, total} while stills are made
  const [stillsUndo, setStillsUndo] = useState(null) // {text, token}: the toast after a run
  const [montageBusy, setMontageBusy] = useState(false)
  const [panes, setPanes] = usePaneSizes()
  const [neighbors, setNeighbors, cycleNeighbors] = useNeighborLayout()
  const [previewShare, setPreviewShare] = usePreviewShare()
  const paneDir = neighbors.original === 'stacked' ? 'stacked' : 'beside'
  const cols = panes[paneDir]
  const [showGrid, setShowGrid] = useShowGrid()
  const [arrangeZoom, nudgeArrangeZoom] = useArrangeZoom()
  const [previewWrap, setPreviewWrap] = useState(() => {
    try { return localStorage.getItem(PREVIEW_WRAP_KEY) === '1' } catch { return false }
  })
  const [previewCompareReady, setPreviewCompareReady] = useState(false)
  const [previewCommitReady, setPreviewCommitReady] = useState(false)
  const previewCompareRef = useRef(null)
  const [maskImage, setMaskImage] = useState(null)
  const [showMask, setShowMask] = useState(false)
  const [maskInvert, setMaskInvert] = useState(false)
  const [maskHalfOpacity, setMaskHalfOpacity] = useState(true)
  const [maskFit, setMaskFit] = useState(() => {
    try {
      const v = localStorage.getItem(MASK_FIT_KEY)
      return v === 'cover' ? 'cover' : 'contain'
    } catch { return 'contain' }
  })
  const maskFileRef = useRef(null)
  const [arrangeView, setArrangeView] = useState('original')
  const [arrangeBusy, setArrangeBusy] = useState(false)
  const [arrangeStatus, setArrangeStatus] = useState('')
  const [arrangeProgress, setArrangeProgress] = useState(null) // { done, total, filename }
  const [leadHover, setLeadHover] = useState(false)
  const [arrangeSelected, setArrangeSelected] = useState(() => new Set())
  const arrangeAnchorRef = useRef(null)
  const [arrangeDragging, setArrangeDragging] = useState(null)
  const [arrangeMenuOpen, setArrangeMenuOpen, arrangeMenuRef] = useDismissableOpen(false)
  const [tagsOpen, setTagsOpen, tagsMenuRef] = useDismissableOpen(false)
  const tagInputRef = useRef(null)
  const tagState = useMontageTags(session, setError)
  const [trimMode, setTrimMode] = useState(false)
  const [clipPlaying, setClipPlaying] = useState(false) // a clip plays in Original (Preview has its own)
  const [clipFrame, setClipFrame] = useState(null)
  const clipAt = useRef({ frame: null, told: 0 })
  const [discardedOpen, setDiscardedOpen, discardedMenuRef] = useDismissableOpen(false)
  const workspaceRef = useRef(null)
  const colsRef = useRef(cols)
  const dragOrigin = useRef(cols)
  const discarding = useRef(false)
  const pendingRef = useRef(null)
  const previewDraftRef = useRef(null)
  const holdFlushRef = useRef(null)
  const sessionRef = useRef(session)
  sessionRef.current = session
  const leaving = useRef(false)
  const notSaved = useRef(undefined) // the edit that could not be saved when leaving (null: a length)
  const dropping = useRef(false) // X, Del or Reset is on its way: closing the page must not save the edit it drops
  colsRef.current = cols
  pendingRef.current = pending
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 8 } }))

  useEffect(() => {
    try { localStorage.setItem(MASK_FIT_KEY, maskFit) } catch { /* ignore */ }
  }, [maskFit])

  useEffect(() => {
    try { localStorage.setItem(PREVIEW_WRAP_KEY, previewWrap ? '1' : '0') } catch { /* ignore */ }
  }, [previewWrap])

  useEffect(() => {
    if (tab !== 'original' || !isPlace(session.images[session.current_idx])) setTrimMode(false)
  }, [tab, session.images, session.current_idx])

  // Montage (the TouchDesigner player) is optional: its button shows only when it is installed.
  useEffect(() => {
    let alive = true
    api.montage().then((m) => { if (alive) setMontage(m) }).catch(() => { if (alive) setMontage(null) })
    return () => { alive = false }
  }, [])

  useEffect(() => {
    if (!stillsUndo) return undefined
    const t = setTimeout(() => setStillsUndo(null), 10000)
    return () => clearTimeout(t)
  }, [stillsUndo])

  useEffect(() => {
    if (!montageNote) return undefined
    const t = setTimeout(() => setMontageNote(''), 9000)
    return () => clearTimeout(t)
  }, [montageNote])

  // focal_points.json changed on disk (DepthSeg, another window) and was merged on save, or the
  // working copy took changes from its source when the set opened: say what happened.
  const externalMerge = session?.external_merge
  const externalKey = externalMerge ? `${externalMerge.at}|${externalMerge.n}` : ''
  useEffect(() => {
    if (externalKey && externalMerge?.text) setMontageNote(externalMerge.text)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [externalKey])

  // focal_points.json of a version this app does not write (another major version: read-only) or a
  // newer minor one (kept as it is): say so once per set and message.
  const versionText = session?.write_refused
    ? `${session.write_refused}. Your changes here are not saved.`
    : session?.version_note || ''
  useEffect(() => {
    if (versionText) setMontageNote(versionText)
  }, [versionText])

  async function openInMontage() {
    if (montageBusy) return
    setMontageBusy(true)
    setMontageNote('Opening Montage…')
    try {
      const r = await api.montageOpen({ arrangement: session.arrangement_active || 'original' })
      const how = r.use === 'aligned' ? 'your aligned export' : 'the original files with these focal points'
      setMontageNote(`${r.started ? 'Started Montage. ' : ''}Its Make page is open in the browser, using ${how}.${r.note ? ` ${r.note}` : ''}`)
    } catch (err) {
      setMontageNote('')
      setError(err.message)
    } finally {
      setMontageBusy(false)
    }
  }

  function closePlayer(pos) {
    setPlayerOpen(false)
    if (Number.isInteger(pos) && pos !== session.current_idx) {
      goTo(pos).catch((err) => setError(err.message))
    }
  }

  useEffect(() => {
    // Drop any pending tied to another image when selection changes.
    setPending((p) => (p && p.index != null && p.index !== session.current_idx ? null : p))
  }, [session.current_idx])

  useEffect(() => {
    const name = session.images[session.current_idx]?.filename
    if (!name) return
    setArrangeSelected((prev) => {
      if (prev.size <= 1) return new Set([name])
      if (prev.has(name)) return prev
      return new Set([name])
    })
  }, [session.current_idx])

  useEffect(() => {
    if (tab !== 'preview') {
      setPreviewCompareReady(false)
      setPreviewCommitReady(false)
      return undefined
    }
    const tick = () => {
      const api = previewCompareRef.current
      setPreviewCompareReady(Boolean(api?.canToggle))
      setPreviewCommitReady(Boolean(api?.canCommit))
    }
    tick()
    const id = window.setInterval(tick, 200)
    return () => window.clearInterval(id)
  }, [tab, session.current_idx])

  const ids = useMemo(() => session.images.map((im) => im.filename), [session])
  const arrangeTagFiles = useMemo(() => {
    const names = session.images.map((im) => im.filename).filter((n) => arrangeSelected.has(n))
    if (names.length) return names
    const cur = session.images[session.current_idx]?.filename
    return cur ? [cur] : []
  }, [session, arrangeSelected])

  // The set on screen; null once this page is left. A sort or stills can answer after that.
  const setHere = useRef(null)
  useEffect(() => {
    setHere.current = session.input_folder
    onSet(session.input_folder)
    return () => { setHere.current = null; onSet(null) }
  }, [session.input_folder])

  const setSession = (next) => {
    if (typeof next === 'function') show((s) => s && next(s))
    // Not the answer for a set left meanwhile; nor one from before a new order still on its way (that one's has it all).
    else if (next.input_folder === setHere.current && !ordering()) show(next)
  }

  const apply = (next) => {
    if (next.input_folder !== setHere.current || ordering()) return
    setSession(next)
    setPending(null)
    pendingRef.current = null
    previewDraftRef.current = null
  }

  /** What POST /focal gets for an edit of the current picture. */
  const focalBody = (p) => {
    const img = session.images[session.current_idx]
    const kfFrame = p.keyframeFrame != null
      ? p.keyframeFrame
      : (img?.media_kind === 'video' ? (img.work_frame ?? undefined) : undefined)
    return {
      x: p.x,
      y: p.y,
      auto_center: Boolean(p.autoCenter),
      ...scaleAndPlace(p, img),
      flip_h: p.flipH != null ? Boolean(p.flipH) : undefined,
      flip_v: p.flipV != null ? Boolean(p.flipV) : undefined,
      index: session.current_idx,
      keyframe_frame: kfFrame,
    }
  }

  /** Run a request that throws the edit in progress away. */
  const drop = async (request) => {
    dropping.current = true
    try { return await request() } finally { dropping.current = false }
  }

  // Closing or reloading the page: the request outlives it.
  const onPageHide = useRef(null)
  onPageHide.current = () => {
    if (dropping.current) return
    const p = pendingRef.current || previewDraftRef.current
    if (p && !p.saved) api.setFocal(focalBody(p), { keepalive: true }).catch(() => {})
  }
  useEffect(() => {
    const away = () => onPageHide.current()
    window.addEventListener('pagehide', away)
    return () => window.removeEventListener('pagehide', away)
  }, [])

  // The desktop app closing: it waits for this, so a picture's length still settling is saved too.
  const beforeClosing = useRef(null)
  beforeClosing.current = async () => { if (!dropping.current) await flushPending() }
  useEffect(() => onClosing(() => beforeClosing.current()), [])

  /** Persist pending Original / Preview crop changes for the current image before leaving it. */
  useEffect(() => setClipPlaying(false), [tab, session.input_folder, session.images[session.current_idx]?.filename])

  /** Original: the clip's playhead goes to a frame; a draft for another frame is dropped. */
  const showClipFrame = (id, wf) => {
    setPending((prev) => {
      if (!prev || prev.index !== id) return prev
      if (prev.keyframeFrame != null && Number(prev.keyframeFrame) === Number(wf)) return prev
      return null
    })
    setSession((s) => ({ ...s, images: s.images.map((im) => (im.id === id ? { ...im, work_frame: wf } : im)) }))
  }

  const playInOriginal = async () => {
    try {
      await flushPending()
      clipAt.current = { frame: null, told: 0 }
      setClipFrame(null)
      setClipPlaying(true)
    } catch (err) {
      setError(err.message)
    }
  }

  const onClipFrame = (n) => {
    const now = performance.now()
    clipAt.current.frame = n
    if (now - clipAt.current.told < TELL_MS) return
    clipAt.current.told = now
    setClipFrame(n)
  }

  /** Pause: the playhead stays where the clip stopped. */
  const pauseOriginal = async (err) => {
    setClipPlaying(false)
    if (err) setError(err.message)
    const now = sessionRef.current.images[sessionRef.current.current_idx]
    const { frame } = clipAt.current
    if (frame == null || now?.media_kind !== 'video') return
    showClipFrame(now.id, frame)
    try {
      setSession(await api.videoRange({ index: now.id, work_frame: frame }))
    } catch (e) {
      setError(e.message)
    }
  }

  const clipPlayingRef = useRef(false)
  clipPlayingRef.current = clipPlaying
  /** Pause whatever plays: before an edit that has no frame of its own, and before the clip's file may be moved. */
  const stopPlaying = async () => {
    if (clipPlayingRef.current) await pauseOriginal()
    if (previewCompareRef.current?.playing) await previewCompareRef.current.togglePlay()
  }

  const flushPending = async () => {
    const p = pendingRef.current || previewDraftRef.current // read first: a drag may drop it while waiting
    await holdFlushRef.current?.()
    if (!p) return null
    if (p.saved) { // a clip's keyframe as it is stored: nothing to write
      setPending(null)
      pendingRef.current = null
      return null
    }
    const next = await api.setFocal(focalBody(p))
    setPending(null)
    pendingRef.current = null
    previewDraftRef.current = null
    setSession(next)
    return next
  }

  /** A picture's own length, by set and name: it is saved a moment later, when its place may be another's. */
  const saveHold = async (folder, name, frames) => {
    const { input_folder: here, images } = sessionRef.current
    const index = here === folder ? images.findIndex((im) => im.filename === name) : -1
    if (index < 0) return
    try {
      setSession(await api.setFraming(frames == null ? { index, clear_hold: true } : { index, hold_frames: frames }))
    } catch (err) {
      setError(err.message)
      throw err
    }
  }

  /** Done, Esc: save the edit in progress, then leave. If that fails, stay; a second time leaves without it. */
  const leave = async ({ save = true } = {}) => {
    if (leaving.current) return
    leaving.current = true
    keyQueue.current = [] // typed for the set being left, not for the next one
    try {
      if (save) {
        const edit = pendingRef.current || previewDraftRef.current
        try {
          await Promise.race([flushPending(), noAnswer()])
        } catch (err) {
          if (notSaved.current !== edit) {
            notSaved.current = edit
            setError(`Your last change could not be saved (${err.message}). Leave again to go without it.`)
            return
          }
        }
      }
      notSaved.current = undefined
      setPending(null)
      pendingRef.current = null
      previewDraftRef.current = null
      await onFinished()
    } finally {
      leaving.current = false
    }
  }

  const switchTab = async (nextTab) => {
    if (nextTab === tab) return
    try {
      if (pendingRef.current || previewDraftRef.current) await flushPending()
      if (tab === 'arrange' && nextTab !== 'arrange') {
        const left = await api.arrangeLeave({ commit: true })
        setSession(left)
      }
      setTab(nextTab)
    } catch (err) {
      setError(err.message)
    }
  }

  const applyTarget = async (w, h) => {
    try {
      await flushPending()
      apply(await api.setTarget({ target_width: Number(w), target_height: Number(h) }))
    } catch (err) {
      setError(err.message)
    }
  }

  const runAutoArrange = async (mode, extra = {}) => {
    const busyMsg = {
      color: 'Sorting by color…',
      depth: extra.near_to_far === false ? 'Sorting depth far→near…' : 'Sorting depth near→far…',
      lead: 'Matching lead image…',
      faces: 'Sorting by faces…',
    }[mode] || 'Arranging…'
    setArrangeBusy(true)
    setArrangeStatus(busyMsg)
    setArrangeProgress({ done: 0, total: session.total || 1, filename: '' })
    setError('')
    // Drain progress events slowly so the float stays readable.
    const PROGRESS_DWELL_MS = 110
    let progressChain = Promise.resolve()
    let finished = false // the new order is in: show it at once, whatever progress is left to tell
    const enqueueProgress = (fn) => {
      progressChain = progressChain.then(async () => {
        if (finished) return
        fn()
        await new Promise((r) => window.setTimeout(r, PROGRESS_DWELL_MS))
      })
    }
    try {
      const res = await api.arrangeAuto({ mode, ...extra })
      const next = await readSse(res, (ev) => {
        if (ev.phase === 'start' || ev.phase === 'progress') {
          const done = ev.done ?? 0
          const total = ev.total || session.total || 1
          const filename = ev.filename || ''
          enqueueProgress(() => {
            setArrangeProgress({ done, total, filename })
            if (filename && !String(filename).endsWith('…')) {
              setArrangeStatus(`${busyMsg.replace(/…$/, '')} · ${done}/${total}`)
            } else if (filename) {
              setArrangeStatus(String(filename))
            }
          })
        }
        if (ev.phase === 'error' || ev.error) {
          setError(ev.error || 'AutoArrange failed')
        }
      })
      finished = true
      if (!next || next.phase === 'error' || next.error) {
        throw new Error(next?.error || 'AutoArrange failed')
      }
      apply(ordering() ? await api.sessionOrdered() : next) // a drag meanwhile: which came last?
      const slot = next.auto_result?.slot
      const labels = next.auto_result?.labels
      const labelHint = Array.isArray(labels) && labels.length
        ? ` · ${labels.slice(0, 3).map((l) => (Array.isArray(l) ? l[0] : l)).join(', ')}${labels.length > 3 ? '…' : ''}`
        : ''
      setArrangeStatus(slot ? `Saved to slot ${slot}${labelHint}` : `Done${labelHint}`)
      setArrangeProgress(null)
      window.setTimeout(() => setArrangeStatus((s) => (s.startsWith('Saved') || s.startsWith('Done') ? '' : s)), 2800)
    } catch (err) {
      setError(err.message)
      finished = true
      setArrangeStatus('')
      setArrangeProgress(null)
    } finally {
      setArrangeBusy(false)
    }
  }

  const homeFocal = async () => {
    await stopPlaying()
    const im = session.images[session.current_idx]
    if (!im) return
    const pt = {
      x: im.width / 2,
      y: im.height / 2,
      autoCenter: true,
      cropScale: DEFAULT_CROP_SCALE,
      index: im.id,
    }
    setPending(pt)
  }

  /** Fill ↔ Place for the current item. Saved at once; focal, scale and keyframes stay. */
  const setItemFraming = async (framing) => {
    const im = session.images[session.current_idx]
    if (!im || normalizeFraming(im.framing) === framing) return
    await flushPending()
    apply(await api.setFraming({ index: session.current_idx, framing }))
    if (framing !== 'place') setTrimMode(false)
  }

  const setDefaultFraming = async (framing) => {
    if (normalizeFraming(session.default_framing) === framing) return
    await flushPending()
    apply(await api.sessionDefaults({ default_framing: framing }))
  }

  /** Trim box in source px ([x, y, w, h]); null clears it. */
  const saveTrim = async (trim) => {
    await flushPending()
    apply(await api.setFraming({ index: session.current_idx, ...(trim ? { trim } : { clear_trim: true }) }))
  }

  const restoreDiscarded = async (name) => {
    await flushPending()
    apply(await api.restoreDiscarded(name))
  }

  const onMaskFile = (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    const url = URL.createObjectURL(file)
    const image = new Image()
    image.onload = () => {
      setMaskImage(image)
      setShowMask(true)
    }
    image.onerror = () => setError('Could not load mask image')
    image.src = url
    e.target.value = ''
  }

  const recallSlot = async (slot) => {
    try {
      apply(await api.arrangeRecall({ slot: String(slot) }))
    } catch (err) {
      setError(err.message)
    }
  }

  const reverseArrange = async () => {
    setError('')
    try {
      apply(await api.arrangeReverse())
    } catch (err) {
      setError(err.message)
    }
  }

  const openClearSlot = (slot) => {
    const target = String(slot || session.arrangement_active || 'original')
    if (target === 'original' || target === '0') return
    if (!session.arrangements?.[target]) return
    setClearSlotTarget(target)
    setClearSlotOpen(true)
  }

  const confirmClearSlot = async () => {
    const slot = clearSlotTarget || session.arrangement_active || 'original'
    if (slot === 'original' || slot === '0') {
      setClearSlotOpen(false)
      return
    }
    setClearingSlot(true)
    setError('')
    try {
      apply(await api.arrangeClear({ slot }))
      setClearSlotOpen(false)
      setClearSlotTarget(null)
    } catch (err) {
      setError(err.message)
    } finally {
      setClearingSlot(false)
    }
  }

  const activeArrangeSlot = session.arrangement_active || 'original'
  const activeArrangeMethod = session.arrangement_methods?.[activeArrangeSlot] || null
  const activeArrangeModified = Boolean(session.arrangement_modified?.[activeArrangeSlot])

  const goTo = async (index, { wrap = false } = {}) => {
    if (index === session.current_idx) return
    await flushPending()
    apply(await api.navigate({ index, wrap }))
  }

  const step = async (direction) => {
    const wrap = tab === 'preview' && previewWrap
    if (!wrap) {
      const atStart = session.current_idx <= 0 && direction < 0
      const atEnd = session.current_idx >= session.total - 1 && direction > 0
      if (atStart || atEnd) return
    }
    await flushPending()
    apply(await api.navigate({ direction, wrap }))
  }

  const confirmPt = async (pt) => {
    const img = session.images[session.current_idx]
    const kfFrame = pt.keyframeFrame != null
      ? pt.keyframeFrame
      : (img?.media_kind === 'video' ? (img.work_frame ?? undefined) : undefined)
    await api.setFocal({
      x: pt.x,
      y: pt.y,
      auto_center: Boolean(pt.autoCenter),
      ...scaleAndPlace(pt, img),
      index: session.current_idx,
      keyframe_frame: kfFrame,
    })
    apply(await api.confirm())
    return null
  }

  /** Persist focal to the current video keyframe without advancing. */
  const saveKeyframeFocal = async (pt) => {
    const img = session.images[session.current_idx]
    if (!img || img.media_kind !== 'video') return null
    const kfFrame = pt.keyframeFrame != null ? pt.keyframeFrame : (img.work_frame ?? 0)
    const next = await api.setFocal({
      x: pt.x,
      y: pt.y,
      auto_center: Boolean(pt.autoCenter),
      ...scaleAndPlace(pt, img),
      index: session.current_idx,
      keyframe_frame: kfFrame,
    })
    setSession(next)
    setPending({
      x: pt.x,
      y: pt.y,
      cropScale: clampScaleFor(img, pt.cropScale ?? DEFAULT_CROP_SCALE),
      autoCenter: Boolean(pt.autoCenter),
      index: img.id,
      keyframeFrame: kfFrame,
      saved: true,
    })
    return next
  }

  const commitPreview = async (pt) => {
    const img = session.images[session.current_idx]
    const kfFrame = pt.keyframeFrame != null
      ? pt.keyframeFrame
      : (img?.media_kind === 'video' ? (img.work_frame ?? undefined) : undefined)
    const next = await api.setFocal({
      x: pt.x,
      y: pt.y,
      auto_center: Boolean(pt.autoCenter),
      ...scaleAndPlace(pt, img),
      flip_h: Boolean(pt.flipH),
      flip_v: Boolean(pt.flipV),
      index: session.current_idx,
      keyframe_frame: kfFrame,
    })
    setSession(next)
    setPending(null)
  }

  const discardCurrent = async () => {
    if (discarding.current) return
    discarding.current = true
    try {
      await stopPlaying()
      await holdFlushRef.current?.().catch(() => {}) // it goes by position: not after another picture took this one's
      const next = await drop(() => api.discard(session.current_idx))
      if (next.empty) await leave({ save: false })
      else apply(next)
    } finally {
      discarding.current = false
    }
  }

  /** Stills from the current clip (POST /video/stills, progress over SSE); the toast offers Undo. */
  const runStills = async (sections, keepClip, clipTiming = false) => {
    if (stillsRun) return
    const clip = session.images[session.current_idx]
    setStillsUndo(null)
    setStillsRun({ done: 0, total: 0 })
    try {
      await stopPlaying()
      await flushPending()
      const res = await api.videoStills({ index: session.current_idx, sections, keep_clip: keepClip, clip_timing: clipTiming })
      const last = await readSse(res, (ev) => {
        if (ev.phase === 'stills') setStillsRun({ done: ev.done, total: ev.total })
      })
      if (!last || last.phase !== 'complete') {
        if (last?.error !== 'Cancelled') setError(last?.error || 'Stills were not made')
        return
      }
      apply(last.session)
      const n = last.stills.length
      setStillsUndo({
        token: last.token,
        text: `${n} still${n === 1 ? '' : 's'} made${keepClip ? '' : `; ${clip?.filename} set aside`}`,
      })
    } catch (err) {
      setError(err.message)
    } finally {
      setStillsRun(null)
    }
  }

  const undoStills = async () => {
    const u = stillsUndo
    setStillsUndo(null)
    if (!u) return
    try {
      await flushPending()
      apply(await api.videoStillsUndo(u.token))
    } catch (err) {
      setError(err.message)
    }
  }

  const duplicateCurrent = async () => {
    try {
      await flushPending()
      apply(await api.duplicate())
    } catch (err) {
      setError(err.message)
    }
  }

  const onKey = useCallback(async (e) => {
    if (exportOpen || playerOpen) return
    if (clearSlotOpen) {
      if (e.key === 'Escape') {
        e.preventDefault()
        if (!clearingSlot) setClearSlotOpen(false)
      }
      return
    }
    if (resetOpen) {
      if (e.key === 'Escape') {
        e.preventDefault()
        if (!resetting) setResetOpen(false)
      }
      return
    }
    if (e.target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) return
    const k = e.key
    if (!hotkeyAllowed(tab, k)) return
    try {
      if (k === 'Enter') {
        if (tab === 'preview') {
          e.preventDefault()
          const api = previewCompareRef.current
          if (!session.images[session.current_idx]?.focal) api?.nudgeNeedFocal?.()
          else await api?.commit?.()
          return
        }
        e.preventDefault()
        if (clipPlayingRef.current) {
          await stopPlaying() // first see the frame it is for
          return
        }
        const img = session.images[session.current_idx]
        await confirmPt(focalFromImage(img, pending))
      } else if (k === ' ') {
        e.preventDefault()
        if (tab === 'preview') {
          await previewCompareRef.current?.togglePlay?.()
          return
        }
        await step(1)
      } else if (k === 'ArrowRight') {
        e.preventDefault()
        await step(1)
      } else if (k === 'ArrowLeft') {
        e.preventDefault()
        await step(-1)
      } else if (k === 'x' || k === 'X') await discardCurrent()
      else if (k === 'd' || k === 'D') {
        e.preventDefault()
        await duplicateCurrent()
      } else if (k === 'Delete' || k === 'Backspace') {
        if (tab === 'arrange') {
          e.preventDefault()
          const active = session.arrangement_active || 'original'
          if (active !== 'original' && active !== '0' && session.arrangements?.[active]) {
            setClearSlotTarget(active)
            setClearSlotOpen(true)
          }
          return
        }
        apply(await drop(() => api.clearFocal(session.current_idx)))
      } else if (k === 'p' || k === 'P') await switchTab(tab === 'preview' ? 'original' : 'preview')
      else if (k === 'o' || k === 'O') {
        const mode = session.alignment_mode === 'portrait' ? 'landscape' : 'portrait'
        await flushPending()
        apply(await api.setMode(mode))
      } else if (k === 'a' || k === 'A') await switchTab(tab === 'arrange' ? 'original' : 'arrange')
      else if (k === 'h' || k === 'H') {
        e.preventDefault()
        await homeFocal()
      } else if (k === 't' || k === 'T') {
        e.preventDefault()
        if (tab === 'arrange') setTagsOpen(true)
        else tagInputRef.current?.focus()
      } else if (k === 'f' || k === 'F') {
        e.preventDefault()
        await setItemFraming(isPlace(session.images[session.current_idx]) ? 'fill' : 'place')
      } else if (k === 'n' || k === 'N') {
        e.preventDefault()
        if (tab === 'original' || tab === 'preview') cycleNeighbors(tab)
      } else if (k === 'k' || k === 'K') {
        e.preventDefault()
        if (isPlace(session.images[session.current_idx])) setTrimMode((v) => !v)
      } else if (k === 'r' || k === 'R') setResetOpen(true)
      else if (k === 'g' || k === 'G') {
        e.preventDefault()
        setShowGrid((v) => !v)
      } else if (k === 'i' || k === 'I') {
        e.preventDefault()
        if (maskImage) setShowMask((v) => !v)
      }       else if (k === 'e' || k === 'E') await openExport()
      else if (k === 'c' || k === 'C') {
        e.preventDefault()
        if (tab === 'preview') {
          const api = previewCompareRef.current
          if (!session.images[session.current_idx]?.focal) api?.nudgeNeedFocal?.()
          else api?.toggle?.()
        }
      } else if (/^[0-6]$/.test(k)) {
        e.preventDefault()
        await recallSlot(k === '0' ? 'original' : k)
      } else if (k === 'Escape') await leave()
    } catch (err) {
      keyQueue.current = [] // the keys typed after it were meant for a picture never reached
      setError(err.message)
    }
  }, [session, pending, tab, exportOpen, playerOpen, resetOpen, resetting, clearSlotOpen, clearingSlot, onFinished, setShowGrid, maskImage, previewWrap])

  // One key at a time: a key pressed while the last one is still saving waits, and then acts on
  // the picture shown by then (Enter Enter saved the same picture twice and skipped one). When the
  // engine is stuck, keys pressed after KEY_WAIT_MS are dropped (X pressed again out of impatience
  // is not meant for the next picture), and after NO_ANSWER_MS the keyboard stops waiting for it.
  const onKeyRef = useRef(onKey)
  onKeyRef.current = onKey
  const keyQueue = useRef([])
  const keyBusy = useRef(false)
  const [keysDone, setKeysDone] = useState(0)
  const keyRun = useRef({ since: 0 })
  const runKey = useCallback((e) => {
    const run = { since: performance.now() }
    keyRun.current = run
    keyBusy.current = true
    const stuck = setTimeout(() => {
      keyRun.current = {}
      keyQueue.current = []
      keyBusy.current = false
      setError('The engine has not answered for 10 seconds.')
    }, NO_ANSWER_MS)
    onKeyRef.current(e).finally(() => {
      clearTimeout(stuck)
      if (keyRun.current === run) setKeysDone((n) => n + 1)
    })
  }, [])
  useEffect(() => { // runs once the page shows what the last key did
    const next = keyQueue.current.shift()
    if (next) runKey(next)
    else keyBusy.current = false
  }, [keysDone, runKey])
  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.metaKey || e.ctrlKey) return // the browser's and the system's own (Cmd+R, Ctrl+A…)
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target?.tagName)) { onKeyRef.current(e); return }
      if (!['original', 'preview', 'arrange'].some((t) => hotkeyAllowed(t, e.key))) return
      if (!keyBusy.current) { runKey(e); return }
      e.preventDefault()
      if (e.repeat || leaving.current || e.timeStamp - keyRun.current.since > KEY_WAIT_MS) return
      keyQueue.current.push(e)
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [runKey])

  async function confirmReset() {
    if (resetting) return
    setResetting(true)
    setError('')
    try {
      apply(await drop(() => api.reset()))
      setResetOpen(false)
    } catch (err) {
      setError(err.message)
    } finally {
      setResetting(false)
    }
  }

  const img = session.images[session.current_idx]
  const exportSummary = (() => {
    const c = { JPEG: 0, PNG: 0, MP4: 0, 'HAP Alpha .mov': 0 }
    for (const im of session.images) {
      if (!im.focal) continue
      const place = isPlace(im)
      if (im.media_kind === 'video') c[place ? 'HAP Alpha .mov' : 'MP4'] += 1
      else c[place ? 'PNG' : 'JPEG'] += 1
    }
    return Object.entries(c).filter(([, n]) => n).map(([k, n]) => `${n} ${k}`).join(' · ')
  })()
  const inPlaceExport = exportMode === 'in_place'
  const inPlacePlan = (() => {
    if (!exportOpen || !inPlaceExport) return null
    const names = inPlaceNames(session.images, isPlace)
    const aligned = session.images.filter((im) => im.focal).length
    return {
      names,
      aligned,
      kept: session.images.length - aligned,
      discarded: (session.discarded || []).length,
    }
  })()
  const prev = session.images[session.current_idx - 1]
  const nextImg = session.images[session.current_idx + 1]
  const focalPct = session.total ? (100 * session.completed_count) / session.total : 0

  function dragSplit(side, dx) {
    // side: 'left' = the previous pane's bar (left or top), 'right' = the next pane's.
    const ws = workspaceRef.current
    const size = (paneDir === 'stacked' ? ws?.clientHeight : ws?.clientWidth) || 1
    const dPct = (dx / size) * 100
    const [l, , r] = dragOrigin.current
    const clampPane = (v, other) => {
      let p = Math.min(PANE_MAX, Math.max(0, v))
      p = Math.min(p, 100 - PANE_MIN_STAGE - other)
      return p < 3 ? 0 : p // dragged to the edge: the pane closes
    }
    const next = side === 'left'
      ? [clampPane(l + dPct, r), 0, r]
      : [l, 0, clampPane(r - dPct, l)]
    next[1] = 100 - next[0] - next[2]
    setPanes((p) => ({ ...p, [paneDir]: next }))
  }

  async function onDragStart(event) {
    const id = event.active.id
    setArrangeDragging(id)
    setArrangeSelected((prev) => {
      if (prev.has(id)) return prev
      arrangeAnchorRef.current = id
      return new Set([id])
    })
  }

  async function onDragEnd(event) {
    const { active, over } = event
    setArrangeDragging(null)
    if (!over || active.id === over.id) return
    const names = session.images.map((im) => im.filename)
    const selected = arrangeSelected.has(active.id)
      ? arrangeSelected
      : new Set([active.id])
    const nextNames = reorderMulti(names, selected, active.id, over.id)
    if (nextNames.every((n, i) => n === names[i])) return
    const nameToOldIndex = Object.fromEntries(names.map((n, i) => [n, i]))
    const currentName = session.images[session.current_idx]?.filename
    const optimistic = nextNames.map((n) => session.images[nameToOldIndex[n]]).map((im, i) => ({ ...im, id: i }))
    const newCurrent = Math.max(0, optimistic.findIndex((im) => im.filename === currentName))
    show({ ...session, images: optimistic, current_idx: newCurrent })
    setArrangeSelected(new Set(selected))
    try {
      apply(await api.order(nextNames))
    } catch (err) {
      setError(err.message)
      if (!ordering()) apply(await api.session()) // the next drag's order holds every picture, this one's too
    }
  }

  async function onArrangeSelect(e, id, filename) {
    const names = session.images.map((im) => im.filename)
    const idx = names.indexOf(filename)
    if (e.metaKey || e.ctrlKey) {
      setArrangeSelected((prev) => {
        const next = new Set(prev)
        if (next.has(filename)) {
          if (next.size > 1) next.delete(filename)
        } else {
          next.add(filename)
        }
        return next
      })
      arrangeAnchorRef.current = filename
    } else if (e.shiftKey) {
      const anchor = arrangeAnchorRef.current || session.images[session.current_idx]?.filename
      const a = names.indexOf(anchor)
      const from = Math.min(a < 0 ? idx : a, idx)
      const to = Math.max(a < 0 ? idx : a, idx)
      setArrangeSelected(new Set(names.slice(from, to + 1)))
    } else {
      setArrangeSelected(new Set([filename]))
      arrangeAnchorRef.current = filename
    }
    try {
      await flushPending()
      apply(await api.navigate({ index: id }))
    } catch (err) {
      setError(err.message)
    }
  }

  async function runExport(orientation) {
    setExporting(true)
    setExportDone(false)
    setExportError('')
    setError('')
    setProgress({ done: 0, total: session.total, phase: 'start' })
    const failed = [] // items that could not be written: which ones, and why
    try {
      const res = await api.export({
        output_folder: session.output_folder,
        orientation,
        cleanup: true,
        mode: exportMode,
      })
      const last = await readSse(res, (ev) => {
        setProgress(ev)
        if (ev.phase === 'item_error') {
          failed.push(ev.error.includes(ev.filename) ? ev.error : `${ev.filename}: ${ev.error}`)
          setExportError(`${failed.length} not exported. ${failed.slice(0, 5).join(' · ')}${failed.length > 5 ? ' · …' : ''}`)
        } else if (ev.phase === 'error' || ev.error) {
          setExportError(ev.error || 'Export failed')
        }
      })
      if (!last || last.phase === 'error' || last.error) {
        throw new Error(last?.error || exportError || 'Export failed')
      }
      setProgress(last)
      if (last.session) apply(last.session) // turned for this export; in place: the files were renamed
      setExportDone(true)
    } catch (e) {
      setExportError(e.message)
      setError(e.message)
    } finally {
      setExporting(false)
    }
  }

  // The engine's "portrait" means the set's size turned: with a tall size (4:5) that is the landscape one.
  const tall = session.target_height > session.target_width
  const shapeOf = (mode) => ((mode === 'portrait') !== tall ? 'portrait' : 'landscape')
  const exportButtons = ['landscape', 'portrait'].map((mode) => ({ mode, shape: shapeOf(mode), label: shapeOf(mode) === 'portrait' ? 'Portrait' : 'Landscape' }))

  const paneTracks = `minmax(0, ${cols[0]}fr) 6px minmax(0, ${cols[1]}fr) 6px minmax(0, ${cols[2]}fr)`
  const originalGrid = neighbors.original === 'off'
    ? { gridTemplateColumns: 'minmax(0, 1fr)', gridTemplateRows: 'minmax(0, 1fr)' }
    : neighbors.original === 'stacked'
      ? { gridTemplateColumns: 'minmax(0, 1fr)', gridTemplateRows: paneTracks }
      : { gridTemplateColumns: paneTracks, gridTemplateRows: 'minmax(0, 1fr)' }

  function finishAfterExport() {
    setExportOpen(false)
    setExportDone(false)
    setProgress(null)
    setExportError('')
    leave()
  }

  return (
    <div className="screen">
      <header className="header-bar">
        <div className="header-meta">
          <div className="header-meta-text">
            <h2 title={img?.filename}>{img?.filename}</h2>
            <div className="status">
              {session.current_idx + 1}/{session.total} · {shapeOf(session.alignment_mode)}
              {' · '}{session.target_width}×{session.target_height}
              {session.export_mode === 'in_place' && (
                <span
                  className="in-place-badge"
                  title={`Work in place: export replaces the files in ${session.input_folder}, numbered 0000_name… in this order. Originals go to the ${TRASH}.`}
                >
                  <IconInPlace /> In place
                </span>
              )}
              {session.write_refused && (
                <span className="in-place-badge" title={`${session.write_refused}. Your changes here are not saved.`}>
                  Read-only
                </span>
              )}
            </div>
          </div>
          <div className="focal-progress" title={`${session.completed_count} of ${session.total} have a focal point`}>
            <div className="focal-progress-bar"><div style={{ width: `${focalPct}%` }} /></div>
            <span>{session.completed_count}/{session.total}</span>
          </div>
        </div>
        <div className="tabs" role="tablist" aria-label="View">
          <button role="tab" aria-selected={tab === 'original'} title="Original: place the focal point (P toggles Preview)" onClick={() => switchTab('original')}>Original</button>
          <button role="tab" aria-selected={tab === 'preview'} title="Preview: the aligned crop (P)" onClick={() => switchTab('preview')}>Preview</button>
          <button role="tab" aria-selected={tab === 'arrange'} title="Arrange: export order (A)" onClick={() => switchTab('arrange')}>Arrange</button>
        </div>
        <div className="header-actions">
          <IconBtn
            icon={<IconHelp />}
            title="Help"
            label="Help"
            data-tour="help"
            onClick={() => onOpenHelp?.('README.md')}
          />
          <IconBtn
            icon={theme === 'dark' ? <IconSun /> : <IconMoon />}
            title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            label={theme === 'dark' ? 'Light mode' : 'Dark mode'}
            onClick={() => onToggleTheme?.()}
          />
          <span className="toolbar-sep" aria-hidden="true" />
          <IconBtn
            icon={<IconExport />}
            title="Export aligned media (E)"
            label="Export"
            data-tour="export"
            disabled={exporting}
            onClick={() => { openExport(); setExportDone(false); setProgress(null); setExportError('') }}
          />
          <IconBtn
            icon={<IconDone />}
            title={batchMode ? 'Done — next folder (Esc)' : 'Done — back to opener (Esc)'}
            label="Done"
            data-tour="done"
            onClick={() => leave()}
          />
        </div>
      </header>

      <div className="action-bar">
        <div className="action-bar-group">
        <SizePanel
          width={session.target_width}
          height={session.target_height}
          onApply={applyTarget}
        />
        {tab !== 'arrange' && img && (
          <FramingPanel
            img={img}
            defaultFraming={session.default_framing}
            onItem={(f) => setItemFraming(f).catch((err) => setError(err.message))}
            onDefault={(f) => setDefaultFraming(f).catch((err) => setError(err.message))}
          />
        )}
        {(tab === 'original' || tab === 'preview') && (
          <NeighborsPanel tab={tab} value={neighbors[tab]} onChange={(v) => setNeighbors(tab, v)} />
        )}
        <OverlayPanel
          showGrid={showGrid}
          setShowGrid={setShowGrid}
          maskImage={maskImage}
          showMask={showMask}
          setShowMask={setShowMask}
          maskInvert={maskInvert}
          setMaskInvert={setMaskInvert}
          maskHalfOpacity={maskHalfOpacity}
          setMaskHalfOpacity={setMaskHalfOpacity}
          maskFit={maskFit}
          setMaskFit={setMaskFit}
          onPickMask={() => maskFileRef.current?.click()}
        />
        <input
          ref={maskFileRef}
          type="file"
          accept="image/*"
          hidden
          onChange={onMaskFile}
        />
        <ImageFacts img={img} pending={pending} />
        </div>
        <div className="action-bar-center">
          {tab !== 'arrange' && (
            <NavDots session={session} onGo={async (idx) => { try { await goTo(idx) } catch (err) { setError(err.message) } }} />
          )}
        </div>
        <div className="action-bar-group end">
        {tab === 'original' && (
          <IconBtn
            className={trimMode ? '' : 'secondary'}
            icon={<IconTrim />}
            title={!isPlace(img)
              ? 'Trim needs Place framing (F)'
              : trimMode
                ? 'Trim on: drag a box on the photo; double-click clears it (K)'
                : img?.trim ? 'Trim: edit the box (K)' : 'Trim the picture to a box (K)'}
            label="Trim"
            pressed={trimMode}
            disabled={!isPlace(img)}
            onClick={() => setTrimMode((v) => !v)}
          />
        )}
        {tab === 'original' && (
          <IconBtn
            className="secondary"
            icon={<IconDuplicate />}
            title="Duplicate current media after this one (D)"
            label="Duplicate"
            onClick={() => duplicateCurrent().catch((err) => setError(err.message))}
          />
        )}
        {tab === 'original' && img?.media_kind === 'video' && (
          <IconBtn
            className="secondary"
            icon={<IconStillsReplace />}
            title="Replace with stills: the whole trim with the last choice (every 12 frames the first time), in the clip’s place; the clip is set aside"
            label="Replace with stills"
            disabled={!!stillsRun}
            onClick={() => runStills([wholeTrim(img, 'in_place')], false)}
          />
        )}
        {tab === 'original' && img?.media_kind === 'video' && (
          <StillsPanel
            img={img}
            order={session.images.map((im) => im.filename)}
            busy={!!stillsRun}
            useDismissableOpen={useDismissableOpen}
            onMake={(sections, keep, clipTiming) => runStills(sections, keep, clipTiming)}
          />
        )}
        {tab === 'arrange' && (
          <div className="arrange-action-cluster">
            {(arrangeBusy || arrangeStatus) && (
              <div className={`arrange-progress-float${arrangeBusy ? ' busy' : ' done'}`} role="status">
                <div className="arrange-progress-label">
                  {arrangeBusy ? (arrangeStatus || 'Working…') : arrangeStatus}
                </div>
                {arrangeBusy && arrangeProgress && (
                  <div className="arrange-progress-track">
                    <div
                      className="arrange-progress-bar"
                      style={{
                        width: `${Math.min(100, (100 * (arrangeProgress.done || 0)) / Math.max(1, arrangeProgress.total || 1))}%`,
                      }}
                    />
                  </div>
                )}
                {arrangeBusy && arrangeProgress && (
                  <div className="arrange-progress-meta muted">
                    {arrangeProgress.done}/{arrangeProgress.total}
                    {arrangeProgress.filename && !String(arrangeProgress.filename).endsWith('…')
                      ? ` · ${arrangeProgress.filename}`
                      : arrangeProgress.filename
                        ? ` · ${arrangeProgress.filename}`
                        : ''}
                  </div>
                )}
              </div>
            )}
            <IconBtn
              icon={<IconArrangeColor />}
              title={activeArrangeMethod === 'color'
                ? (activeArrangeModified ? 'Color — current slot (modified)' : 'Color — current slot')
                : 'Color'}
              label="Color"
              className={activeArrangeMethod === 'color' ? '' : 'secondary'}
              selected={activeArrangeMethod === 'color'}
              disabled={arrangeBusy}
              onClick={() => runAutoArrange('color')}
            />
            <IconBtn
              icon={<IconArrangeDepth />}
              title={activeArrangeMethod === 'depth'
                ? (activeArrangeModified ? 'Depth — current slot (modified)' : 'Depth — current slot')
                : 'Depth'}
              label="Depth"
              className={activeArrangeMethod === 'depth' ? '' : 'secondary'}
              selected={activeArrangeMethod === 'depth'}
              disabled={arrangeBusy}
              onClick={() => runAutoArrange('depth', { near_to_far: true })}
            />
            <IconBtn
              icon={<IconArrangeLead />}
              title={activeArrangeMethod === 'lead'
                ? (activeArrangeModified ? 'Lead — current slot (modified)' : 'Lead — current slot')
                : 'Lead'}
              label="Lead"
              className={activeArrangeMethod === 'lead' ? '' : 'secondary'}
              selected={activeArrangeMethod === 'lead'}
              disabled={arrangeBusy}
              onClick={() => runAutoArrange('lead', { lead_index: session.current_idx, axis: 'x' })}
              onMouseEnter={() => setLeadHover(true)}
              onMouseLeave={() => setLeadHover(false)}
              onFocus={() => setLeadHover(true)}
              onBlur={() => setLeadHover(false)}
            />
            <IconBtn
              icon={<IconArrangeFaces />}
              title={activeArrangeMethod === 'faces'
                ? (activeArrangeModified ? 'Faces — current slot (modified)' : 'Faces — current slot')
                : 'Faces'}
              label="Faces"
              className={activeArrangeMethod === 'faces' ? '' : 'secondary'}
              selected={activeArrangeMethod === 'faces'}
              disabled={arrangeBusy}
              onClick={() => runAutoArrange('faces')}
            />
            <div className="image-facts discarded-panel" ref={discardedMenuRef}>
              <button
                type="button"
                className="facts-toggle"
                onClick={() => setDiscardedOpen((v) => !v)}
                aria-expanded={discardedOpen}
                disabled={!session.discarded?.length}
                title={session.discarded?.length
                  ? `Discarded (${session.discarded.length}): bring items back`
                  : 'Nothing discarded'}
                aria-label={`Discarded items: ${session.discarded?.length || 0}`}
              >
                <IconTrash />
                <span>{session.discarded?.length || 0}</span>
                <span className="facts-caret" aria-hidden="true">{discardedOpen ? '▴' : '▾'}</span>
              </button>
              {discardedOpen && session.discarded?.length > 0 && (
                <div ref={keepInView} className="facts-panel discarded-facts-panel">
                  <div className="panel-section-label">Discarded</div>
                  <ul className="discarded-list">
                    {session.discarded.map((name) => (
                      <li key={name}>
                        <span className="mono" title={name}>{name}</span>
                        <IconBtn
                          icon={<IconRestore />}
                          title={`Bring back ${name} (added at the end)`}
                          label={`Restore ${name}`}
                          onClick={() => restoreDiscarded(name).catch((err) => setError(err.message))}
                        />
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
            <ArrangeTagsPanel
              tagState={tagState}
              files={arrangeTagFiles}
              open={tagsOpen}
              setOpen={setTagsOpen}
              rootRef={tagsMenuRef}
            />
            <div className="image-facts arrange-menu" ref={arrangeMenuRef}>
              <button
                type="button"
                className="facts-toggle"
                onClick={() => setArrangeMenuOpen((v) => !v)}
                aria-expanded={arrangeMenuOpen}
                title="AutoArrange info"
              >
                <span className="facts-role">Info</span>
                <span className="facts-caret" aria-hidden="true">{arrangeMenuOpen ? '▴' : '▾'}</span>
              </button>
              {arrangeMenuOpen && (
                <div ref={keepInView} className="facts-panel arrange-menu-panel">
                  <div className="arrange-menu-info" role="note">
                    <p><strong>Color</strong> — groups by HSV buckets (white / gray / black / hue).</p>
                    <p><strong>Depth</strong> — Depth-Anything near→far; use Reverse for far→near.</p>
                    <p><strong>Lead</strong> — ORB feature match against the selected thumbnail.</p>
                    <p><strong>Faces</strong> — left→right by detected face centers (YuNet).</p>
                    <p><strong>Slots 0–6</strong> — store and recall arrangements; an order made by hand is stored at once.</p>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
        {tab === 'preview' && (
          <KeyframesPanel img={img} apiRef={previewCompareRef} />
        )}
        </div>
      </div>

      <main className="main-area">
      {tab === 'original' && (
        <div className="original-workspace-wrap">
          <div
            className={`workspace neighbors-${neighbors.original}`}
            ref={workspaceRef}
            style={originalGrid}
          >
            {neighbors.original !== 'off' && (cols[0] > 0
              ? <SidePane img={prev} label="Previous" onOpen={() => goTo(session.current_idx - 1)} />
              : <div className="side-closed" />)}
            {neighbors.original !== 'off' && (
              <SplitHandle
                axis={paneDir === 'stacked' ? 'y' : 'x'}
                onBegin={() => { dragOrigin.current = colsRef.current }}
                onDrag={(d) => dragSplit('left', d)}
                onReset={() => setPanes((p) => ({ ...p, [paneDir]: DEFAULT_PANES[paneDir] }))}
              />
            )}
            <FocalStage
              session={session}
              pending={pending}
              setPending={setPending}
              onConfirm={confirmPt}
              onSaveKeyframe={(pt) => saveKeyframeFocal(pt).catch((err) => setError(err.message))}
              trimMode={trimMode}
              onTrim={(box) => saveTrim(box).catch((err) => setError(err.message))}
              onDiscard={() => discardCurrent().catch((err) => setError(err.message))}
              showGrid={showGrid}
              maskImage={maskImage}
              showMask={showMask}
              maskInvert={maskInvert}
              maskHalfOpacity={maskHalfOpacity}
              maskFit={maskFit}
              playing={clipPlaying && img?.media_kind === 'video'}
              playFrom={img?.work_frame}
              onPlayFrame={onClipFrame}
              onStop={pauseOriginal}
            />
            {neighbors.original !== 'off' && (
              <SplitHandle
                axis={paneDir === 'stacked' ? 'y' : 'x'}
                onBegin={() => { dragOrigin.current = colsRef.current }}
                onDrag={(d) => dragSplit('right', d)}
                onReset={() => setPanes((p) => ({ ...p, [paneDir]: DEFAULT_PANES[paneDir] }))}
              />
            )}
            {neighbors.original !== 'off' && (cols[2] > 0
              ? <SidePane img={nextImg} label="Next" onOpen={() => goTo(session.current_idx + 1)} />
              : <div className="side-closed" />)}
          </div>
          {img?.media_kind === 'video' && (
            <VideoScrubber
              img={img}
              pending={pending}
              onSelectKeyframe={(kf) => {
                setPending({
                  x: Number(kf.focal_x),
                  y: Number(kf.focal_y),
                  cropScale: clampScaleFor(img, kf.crop_scale ?? DEFAULT_CROP_SCALE),
                  autoCenter: false,
                  index: img.id,
                  keyframeFrame: Number(kf.frame),
                  saved: true,
                })
              }}
              onSession={(next) => setSession(next)}
              onLeaveFrame={() => {
                setClipPlaying(false)
                return flushPending().catch((err) => setError(err.message))
              }}
              onLocalWork={(wf) => showClipFrame(img.id, wf)}
              playing={clipPlaying}
              playFrame={clipFrame}
              onPlay={() => (clipPlaying ? pauseOriginal() : playInOriginal())}
              onError={(msg) => setError(msg)}
            />
          )}
          <TagStrip tagState={tagState} filename={img?.filename} inputRef={tagInputRef} />
        </div>
      )}

      {tab === 'preview' && img && (
        <PreviewStage
          key={`${session.input_folder}/${img.filename}`} // a draft belongs to one picture, not to a position
          session={session}
          onCommit={commitPreview}
          onSession={(next) => setSession(next)}
          onError={(msg) => setError(msg)}
          showGrid={showGrid}
          draftFlushRef={previewDraftRef}
          holdFlushRef={holdFlushRef}
          onHold={(name, frames) => saveHold(session.input_folder, name, frames)}
          maskImage={maskImage}
          showMask={showMask}
          maskInvert={maskInvert}
          maskHalfOpacity={maskHalfOpacity}
          maskFit={maskFit}
          wrapNav={previewWrap}
          setWrapNav={setPreviewWrap}
          compareApiRef={previewCompareRef}
          neighborLayout={neighbors.preview}
          neighborShare={neighbors.preview === 'off' ? 1 : previewShare[neighbors.preview]}
          setNeighborShare={(v) => setPreviewShare((s) => ({ ...s, [neighbors.preview]: v }))}
          onGo={(idx) => goTo(idx).catch((err) => setError(err.message))}
        />
      )}

      {tab === 'arrange' && (
        <div className="workspace arrange">
          <div className="arrange-toolbar">
            <div className="arrange-toolbar-row">
              <div className="arrange-toolbar-left">
                <IconBtn
                  icon={<IconViewOriginal />}
                  title="Show original thumbnails"
                  label="Original view"
                  selected={arrangeView === 'original'}
                  onClick={() => setArrangeView('original')}
                />
                <IconBtn
                  icon={<IconViewAligned />}
                  title="Show aligned thumbnails"
                  label="Aligned view"
                  selected={arrangeView === 'aligned'}
                  onClick={() => setArrangeView('aligned')}
                />
                <IconBtn
                  icon={<IconSwap />}
                  title={session.arrangement_reversed ? 'Order is reversed — click to restore' : 'Reverse current order in place (updates active slot)'}
                  label="Reverse order"
                  className={session.arrangement_reversed ? '' : 'secondary'}
                  selected={Boolean(session.arrangement_reversed)}
                  disabled={arrangeBusy || session.total < 2}
                  onClick={() => reverseArrange().catch((err) => setError(err.message))}
                />
              </div>
              <div className="arrange-toolbar-center arrange-menu-slots">
                {ARRANGEMENT_SLOTS.map((slot) => {
                  const filled = slot === 'original' || Boolean(session.arrangements?.[slot])
                  const active = (session.arrangement_active || 'original') === slot
                  const method = session.arrangement_methods?.[slot]
                  const modified = Boolean(session.arrangement_modified?.[slot])
                  const methodName = arrangeMethodLabel(method)
                  const label = slot === 'original' ? 'OG (Original)' : `Slot ${slot}`
                  const title = [
                    label,
                    methodName || null,
                    modified ? 'Modified' : null,
                  ].filter(Boolean).join(' · ')
                  return (
                    <button
                      key={slot}
                      type="button"
                      className={`arrange-slot-btn${active ? ' is-active' : ' secondary'}${modified ? ' is-modified' : ''}`}
                      disabled={!filled}
                      title={title}
                      aria-label={title}
                      onClick={() => recallSlot(slot)}
                    >
                      <span className="arrange-slot-num">{slot === 'original' ? 'OG' : slot}</span>
                      {method ? (
                        <span className="arrange-slot-method" aria-hidden="true">
                          {arrangeMethodIcon(method)}
                        </span>
                      ) : null}
                      {modified ? (
                        <span className="arrange-slot-asterisk" aria-hidden="true">*</span>
                      ) : null}
                    </button>
                  )
                })}
              </div>
              <div className="arrange-toolbar-right">
                <IconBtn
                  icon={<IconPlaySequence />}
                  title="Play the sequence: flip through the aligned pictures in this order"
                  label="Play the sequence"
                  disabled={session.total < 1}
                  onClick={() => setPlayerOpen(true)}
                />
                {montage?.available && (
                  <IconBtn
                    icon={<IconOpenMontage />}
                    title="Open in Montage: make a cut of this order to music"
                    label="Open in Montage"
                    disabled={montageBusy || session.total < 1}
                    onClick={openInMontage}
                  />
                )}
                <span className="toolbar-sep" aria-hidden="true" />
                <IconBtn
                  icon={<IconZoomOut />}
                  title={`Smaller thumbnails (now ${Math.round(arrangeZoom * 100)}%)`}
                  label="Zoom out"
                  onClick={() => nudgeArrangeZoom(-0.1)}
                />
                <IconBtn
                  icon={<IconZoomIn />}
                  title={`Larger thumbnails (now ${Math.round(arrangeZoom * 100)}%)`}
                  label="Zoom in"
                  onClick={() => nudgeArrangeZoom(0.1)}
                />
              </div>
            </div>
          </div>
          <DndContext
            sensors={sensors}
            collisionDetection={closestCenter}
            onDragStart={onDragStart}
            onDragEnd={onDragEnd}
            onDragCancel={() => setArrangeDragging(null)}
          >
            <SortableContext items={ids} strategy={rectSortingStrategy}>
              <div className={`grid${leadHover ? ' lead-hover' : ''}`} style={{ '--arrange-zoom': arrangeZoom }}>
                {session.images.map((im) => (
                  <SortableThumb
                    key={im.filename}
                    id={im.filename}
                    img={im}
                    view={arrangeView}
                    orientation={session.alignment_mode}
                    targetW={session.target_width}
                    targetH={session.target_height}
                    selected={arrangeSelected.has(im.filename)}
                    current={im.id === session.current_idx}
                    multiCount={arrangeDragging === im.filename ? arrangeSelected.size : 0}
                    onSelect={onArrangeSelect}
                    onOpen={async (id) => {
                      try {
                        await flushPending()
                        apply(await api.navigate({ index: id }))
                        setTab('original')
                      } catch (err) {
                        setError(err.message)
                      }
                    }}
                    onDiscard={async (id) => {
                      try {
                        await flushPending()
                        const next = await api.discard(id)
                        if (next.empty) await leave({ save: false })
                        else apply(next)
                      } catch (err) {
                        setError(err.message)
                      }
                    }}
                  />
                ))}
              </div>
            </SortableContext>
          </DndContext>
        </div>
      )}

      </main>

      {error && (
        <div className="toast" role="alert">
          <span className="toast-text">{error}</span>
          <IconBtn icon={<IconClose />} title="Dismiss" label="Dismiss" onClick={() => setError('')} />
        </div>
      )}

      <footer className="bottombar">
      <div className="hotkeys">
        <Hotkey kbd="← →" label="Navigate" onClick={() => step(1)} />
        {tab === 'original' && (
          <>
            <Hotkey kbd="Enter" label="Save" onClick={async () => { try { await confirmPt(focalFromImage(img, pending)) } catch (err) { setError(err.message) } }} />
            <Hotkey kbd="Space" label="Skip" onClick={() => step(1)} />
            <Hotkey kbd="D" label="Duplicate" onClick={() => duplicateCurrent().catch((err) => setError(err.message))} />
            <Hotkey kbd="T" label="Tag" title="Add tags to this file (T)" onClick={() => tagInputRef.current?.focus()} />
            <Hotkey kbd="F" label={isPlace(img) ? 'Fill' : 'Place'} title="Switch framing: Fill ↔ Place (F)" onClick={() => setItemFraming(isPlace(img) ? 'fill' : 'place').catch((err) => setError(err.message))} />
            <Hotkey kbd="N" label="Neighbours" title={`Neighbours: ${NEIGHBOR_LABELS[neighbors[tab]] || ''} → ${NEIGHBOR_LABELS[NEIGHBOR_LAYOUTS[(NEIGHBOR_LAYOUTS.indexOf(neighbors[tab]) + 1) % 3]] || ''} (N)`} onClick={() => cycleNeighbors(tab)} />
            {isPlace(img) && (
              <Hotkey kbd="K" label="Trim" title="Trim tool (K)" onClick={() => setTrimMode((v) => !v)} />
            )}
          </>
        )}
        <Hotkey kbd="X" label="Discard" title="Discard (X, or Shift+middle-click)" danger onClick={() => discardCurrent().catch((err) => setError(err.message))} />
        {tab === 'original' && (
          <Hotkey
            kbd="Del"
            label={img?.media_kind === 'video' ? 'Clear KFs' : 'Clear'}
            danger
            onClick={async () => { try { apply(await drop(() => api.clearFocal(session.current_idx))) } catch (err) { setError(err.message) } }}
          />
        )}
        <Hotkey kbd="P" label="Preview" onClick={() => switchTab(tab === 'preview' ? 'original' : 'preview')} />
        <Hotkey kbd="O" label="Orient" onClick={async () => { try { await flushPending(); apply(await api.setMode(session.alignment_mode === 'portrait' ? 'landscape' : 'portrait')) } catch (err) { setError(err.message) } }} />
        <Hotkey kbd="A" label="Arrange" onClick={() => switchTab(tab === 'arrange' ? 'original' : 'arrange')} />
        {tab === 'original' && (
          <>
            <Hotkey kbd="H" label="Home" onClick={() => homeFocal().catch((err) => setError(err.message))} />
            <Hotkey kbd="G" label="Grid" onClick={() => setShowGrid((v) => !v)} />
            <Hotkey
              kbd="I"
              label="Mask"
              onClick={() => { if (maskImage) setShowMask((v) => !v) }}
            />
          </>
        )}
        {tab === 'preview' && (
          <>
            <Hotkey
              kbd="Enter"
              label="Commit"
              disabled={!previewCommitReady && Boolean(img?.focal)}
              onClick={() => {
                if (!img?.focal) previewCompareRef.current?.nudgeNeedFocal?.()
                else previewCompareRef.current?.commit?.()
              }}
            />
            {img?.media_kind === 'video' && (
              <Hotkey
                kbd="Space"
                label="Play/Pause"
                onClick={() => previewCompareRef.current?.togglePlay?.()}
              />
            )}
            <Hotkey
              kbd="C"
              label="Compare"
              disabled={!previewCompareReady && Boolean(img?.focal)}
              onClick={() => {
                if (!img?.focal) previewCompareRef.current?.nudgeNeedFocal?.()
                else previewCompareRef.current?.toggle?.()
              }}
            />
            <Hotkey
              kbd="<"
              label="Prev overlay"
              onClick={() => previewCompareRef.current?.stepNeighbor?.(-0.1)}
            />
            <Hotkey
              kbd=">"
              label="Next overlay"
              onClick={() => previewCompareRef.current?.stepNeighbor?.(0.1)}
            />
            <Hotkey kbd="F" label={isPlace(img) ? 'Fill' : 'Place'} title="Switch framing: Fill ↔ Place (F)" onClick={() => setItemFraming(isPlace(img) ? 'fill' : 'place').catch((err) => setError(err.message))} />
            <Hotkey kbd="N" label="Neighbours" title={`Neighbours: ${NEIGHBOR_LABELS[neighbors[tab]] || ''} → ${NEIGHBOR_LABELS[NEIGHBOR_LAYOUTS[(NEIGHBOR_LAYOUTS.indexOf(neighbors[tab]) + 1) % 3]] || ''} (N)`} onClick={() => cycleNeighbors(tab)} />
          </>
        )}
        {tab === 'arrange' && (
          <Hotkey kbd="T" label="Tags" title="Tags of the selection (T)" onClick={() => setTagsOpen(true)} />
        )}
        {tab === 'arrange' && (
          <Hotkey
            kbd="⌫"
            label="Clear slot"
            danger
            disabled={(session.arrangement_active || 'original') === 'original'}
            onClick={() => openClearSlot(session.arrangement_active)}
          />
        )}
        <Hotkey kbd="R" label="Reset" danger onClick={() => setResetOpen(true)} />
        <Hotkey kbd="E" label="Export" onClick={openExport} />
        <Hotkey kbd="Esc" label={batchMode ? 'Next folder' : 'Opener'} onClick={() => leave()} />
      </div>
      </footer>

      {clearSlotOpen && (
        <div className="export-overlay" onClick={() => !clearingSlot && (setClearSlotOpen(false), setClearSlotTarget(null))}>
          <div className="export-card card" onClick={(e) => e.stopPropagation()}>
            <h2>Clear arrangement slot?</h2>
            <p className="muted">
              Removes slot {clearSlotTarget || session.arrangement_active || ''} and restores the Original order.
              This cannot be undone.
            </p>
            <div className="row" style={{ marginTop: 16 }}>
              <button className="danger" disabled={clearingSlot} onClick={confirmClearSlot}>
                {clearingSlot ? 'Clearing…' : 'Clear slot'}
              </button>
              <button
                className="secondary"
                disabled={clearingSlot}
                onClick={() => { setClearSlotOpen(false); setClearSlotTarget(null) }}
              >
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}

      {playerOpen && (
        <SequencePlayer
          images={session.images}
          start={session.current_idx}
          target={targetForMode(session)}
          urlFor={(im) => sequenceUrl(im, session.alignment_mode, session.target_width, session.target_height)}
          onClose={closePlayer}
          onOpenMontage={montage?.available ? openInMontage : null}
        />
      )}
      {montageNote && <div className="toast info" role="status">{montageNote}</div>}
      {stillsRun && (
        <div className="toast info stills-progress" role="status">
          <span className="toast-text">Making stills{stillsRun.total ? ` · ${stillsRun.done}/${stillsRun.total}` : '…'}</span>
          <span className="arrange-progress-track stills-track">
            <span className="arrange-progress-bar" style={{ width: `${stillsRun.total ? (100 * stillsRun.done) / stillsRun.total : 5}%` }} />
          </span>
          <button type="button" className="secondary" title="Stop; nothing is added" onClick={() => api.videoStillsCancel().catch(() => {})}>Cancel</button>
        </div>
      )}
      {stillsUndo && !stillsRun && (
        <div className="toast info" role="status">
          <span className="toast-text">{stillsUndo.text}</span>
          <button type="button" className="secondary" title="Remove these stills and bring the clip back as it was" onClick={undoStills}>Undo</button>
          <IconBtn icon={<IconClose />} title="Dismiss" label="Dismiss" onClick={() => setStillsUndo(null)} />
        </div>
      )}
      {resetOpen && (
        <div className="export-overlay" onClick={() => !resetting && setResetOpen(false)}>
          <div className="export-card card" onClick={(e) => e.stopPropagation()}>
            <h2>Reset all focals?</h2>
            <p className="muted">
              Clears every focal point and crop scale in this session ({session.completed_count} set).
              Preview cache is removed. This cannot be undone.
            </p>
            <div className="row" style={{ marginTop: 16 }}>
              <button className="danger" disabled={resetting} onClick={confirmReset}>
                {resetting ? 'Resetting…' : 'Reset all'}
              </button>
              <button className="secondary" disabled={resetting} onClick={() => setResetOpen(false)}>Cancel</button>
            </div>
          </div>
        </div>
      )}

      {exportOpen && (
        <div className="export-overlay" onClick={() => !exporting && !exportDone && setExportOpen(false)}>
          <div className="export-card card" onClick={(e) => e.stopPropagation()}>
            <h2>
              {exportDone
                ? (inPlaceExport ? 'Folder updated in place' : 'Export complete')
                : exporting ? 'Exporting…' : 'Export aligned images'}
            </h2>
            {!exportDone && (
              <ExportModeSwitch mode={exportMode} onChange={setExportMode} disabled={exporting} label="Export as" />
            )}
            {!exportDone && !inPlaceExport && (
              <p className="muted export-dest">
                New files in <span className="mono">{session.output_folder}</span>. Your originals are not changed.
                <br />{session.completed_count}/{session.total} have a focal point and are exported.
              </p>
            )}
            {!exportDone && inPlacePlan && (
              <div className="in-place-warning" role="note">
                <p>
                  <strong>This replaces the files in</strong>{' '}
                  <span className="mono">{session.input_folder}</span>
                </p>
                <ul>
                  <li>{inPlacePlan.aligned} aligned picture{inPlacePlan.aligned === 1 ? '' : 's'} replace their originals</li>
                  {inPlacePlan.kept > 0 && (
                    <li>{inPlacePlan.kept} without a focal point keep their pixels and are only renamed</li>
                  )}
                  <li>
                    All {session.total} are renamed in this order:{' '}
                    <span className="mono">{inPlacePlan.names.slice(0, 2).join(', ')}{inPlacePlan.names.length > 2 ? ', …' : ''}</span>
                  </li>
                  <li>
                    {inPlacePlan.aligned} original{inPlacePlan.aligned === 1 ? '' : 's'}
                    {inPlacePlan.discarded ? ` and ${inPlacePlan.discarded} discarded file${inPlacePlan.discarded === 1 ? '' : 's'}` : ''}
                    {' '}go to the {TRASH}
                  </li>
                </ul>
              </div>
            )}
            {!exportDone && session.ffmpeg_available === false && session.images.some((im) => im.media_kind === 'video') && (
              <div className="in-place-warning" role="note">
                <p>
                  <strong>ffmpeg is missing, so clips are not exported.</strong> It is free and does not come with the app.{' '}
                  <button type="button" className="secondary" onClick={() => { setExportOpen(false); onOpenHelp('troubleshooting.md') }}>How to get it</button>
                </p>
              </div>
            )}
            {!exportDone && exportSummary && (
              <p className="muted export-summary">{exportSummary}</p>
            )}
            {!exportDone && (
              <div className="row" style={{ marginTop: 16 }}>
                {exportButtons.map(({ mode, shape, label }) => (
                  <button
                    key={mode}
                    disabled={exporting}
                    className={mode === 'portrait' ? 'secondary' : inPlaceExport ? 'danger' : ''}
                    title={inPlaceExport ? `Replace the files in their folder (${shape})` : `Export ${shape}`}
                    onClick={() => runExport(mode)}
                  >
                    {inPlaceExport ? `Replace · ${label}` : label}
                  </button>
                ))}
              </div>
            )}
            {(exporting || progress) && (
              <div style={{ marginTop: 16 }}>
                <div className="progress">
                  <div style={{ width: `${(100 * (progress?.done || 0)) / (progress?.total || session.total || 1)}%` }} />
                </div>
                <p className="muted" style={{ marginTop: 8 }}>
                  {exportDone
                    ? (progress?.mode === 'in_place'
                      ? `${progress.exported} replaced · ${progress.kept} renamed only · ${progress.trashed} moved to the ${TRASH}`
                      : `${progress?.exported ?? progress?.done ?? 0} of ${progress?.total ?? session.total} written`)
                    : exporting
                      ? `${progress?.done || 0}/${progress?.total || session.total}${progress?.filename ? ` · ${progress.filename}` : ''}`
                      : null}
                </p>
                {exportDone && progress?.output_folder && (
                  <p className="ok" style={{ marginTop: 8 }}>
                    {progress.mode === 'in_place' ? 'Numbered in ' : 'Saved to '}{progress.output_folder}
                  </p>
                )}
                {exportDone && progress?.errors?.length > 0 && (
                  <p className="error" style={{ marginTop: 8 }} title={progress.errors.map((e) => `${e.filename}: ${e.error}`).join('\n')}>
                    {progress.errors.length} kept as before: {progress.errors[0].filename}: {progress.errors[0].error}
                  </p>
                )}
              </div>
            )}
            {exportError && <p className="error" style={{ marginTop: 12 }}>{exportError}</p>}
            {exportDone && (
              <div className="row" style={{ marginTop: 16 }}>
                <button onClick={finishAfterExport}>{batchMode ? 'Next folder' : 'Back to opener'}</button>
                <button className="secondary" onClick={() => { setExportOpen(false); setExportDone(false); setProgress(null) }}>Stay</button>
                {montage?.available && (
                  <button
                    className="secondary"
                    title="Open in Montage: make a cut of this export to music"
                    aria-label="Open in Montage"
                    disabled={montageBusy}
                    onClick={openInMontage}
                  >
                    <IconOpenMontage /> Open in Montage
                  </button>
                )}
              </div>
            )}
            {!exportDone && !exporting && (
              <div className="row" style={{ marginTop: 12 }}>
                <button className="secondary" onClick={() => setExportOpen(false)}>Cancel</button>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
