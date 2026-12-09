// Touch gestures on one element with pointer events: tap, double tap, one-finger drag,
// two-finger pinch (ratio + the point between the fingers). Handlers read through a ref,
// so they always see the latest state.

import { useEffect, useLayoutEffect, useRef, useState } from 'react'

export function useGestures(ref, handlers) {
  const h = useRef(handlers)
  useLayoutEffect(() => { h.current = handlers })

  useEffect(() => {
    const el = ref.current
    if (!el) return undefined
    const pts = new Map()
    let start = null // single finger: {x, y, t}
    let moved = false
    let multi = false // a second finger joined: no tap for this gesture
    let pinch = null
    let lastTap = null

    const rel = (x, y) => {
      const r = el.getBoundingClientRect()
      return { x: x - r.left, y: y - r.top, w: r.width, h: r.height }
    }
    const pinchInfo = () => {
      const [a, b] = [...pts.values()]
      return { d: Math.hypot(a.x - b.x, a.y - b.y) || 1, c: rel((a.x + b.x) / 2, (a.y + b.y) / 2) }
    }

    const down = (e) => {
      try { el.setPointerCapture(e.pointerId) } catch { /* not active */ }
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY })
      if (pts.size === 1) {
        start = { x: e.clientX, y: e.clientY, t: performance.now() }
        moved = false
        multi = false
        h.current.onStart?.(rel(e.clientX, e.clientY))
      } else if (pts.size === 2) {
        multi = true
        pinch = pinchInfo()
        h.current.onPinchStart?.(pinch.c)
      }
    }
    const move = (e) => {
      const p = pts.get(e.pointerId)
      if (!p) return
      const dx = e.clientX - p.x
      const dy = e.clientY - p.y
      p.x = e.clientX
      p.y = e.clientY
      if (pts.size === 1 && !multi) {
        if (!moved && Math.hypot(e.clientX - start.x, e.clientY - start.y) > 8) {
          moved = true
          h.current.onDragStart?.(rel(start.x, start.y))
        }
        if (moved) h.current.onDrag?.(dx, dy, rel(e.clientX, e.clientY))
      } else if (pts.size === 2 && pinch) {
        const now = pinchInfo()
        h.current.onPinch?.(now.d / pinch.d, now.c)
      }
    }
    const up = (e) => {
      if (!pts.has(e.pointerId)) return
      pts.delete(e.pointerId)
      if (pts.size === 1) pinch = null // one finger left: it does not drag
      if (pts.size) return
      const p = { x: e.clientX, y: e.clientY }
      if (e.type === 'pointerup' && !moved && !multi && start && performance.now() - start.t < 500) {
        const at = rel(p.x, p.y)
        const t = performance.now()
        if (lastTap && t - lastTap.t < 320 && Math.hypot(p.x - lastTap.x, p.y - lastTap.y) < 30 && h.current.onDoubleTap) {
          lastTap = null
          h.current.onDoubleTap(at)
        } else {
          lastTap = { ...p, t }
          h.current.onTap?.(at)
        }
      }
      h.current.onEnd?.()
      start = null
    }
    const stopGesture = (e) => e.preventDefault()
    el.addEventListener('pointerdown', down)
    el.addEventListener('pointermove', move)
    el.addEventListener('pointerup', up)
    el.addEventListener('pointercancel', up)
    el.addEventListener('gesturestart', stopGesture)
    el.addEventListener('gesturechange', stopGesture)
    return () => {
      el.removeEventListener('pointerdown', down)
      el.removeEventListener('pointermove', move)
      el.removeEventListener('pointerup', up)
      el.removeEventListener('pointercancel', up)
      el.removeEventListener('gesturestart', stopGesture)
      el.removeEventListener('gesturechange', stopGesture)
    }
  }, [ref])
}

/** Element size (CSS px), kept current. */
export function useElementSize(ref) {
  const [size, setSize] = useState({ w: 0, h: 0 })
  useEffect(() => {
    const el = ref.current
    if (!el) return undefined
    const ro = new ResizeObserver(([entry]) => {
      const r = entry.contentRect
      setSize((s) => (s.w === r.width && s.h === r.height ? s : { w: r.width, h: r.height }))
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [ref, setSize])
  return size
}

