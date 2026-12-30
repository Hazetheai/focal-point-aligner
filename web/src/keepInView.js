// Popovers open under their button. This moves an open one so that all of it can be seen: inside the
// window, and inside whatever it sits in that cuts off its contents. Use as `ref={keepInView}`.

const GAP = 8 // px to the edge
const LEAST = 120 // px of height worth scrolling in

/** Where a box [start, end] may be, for one direction: how far to move it into [from, to]. */
export function shiftInto(start, end, from, to) {
  if (end > to) start -= end - to // the end first, so a box that is too large shows its beginning
  return Math.max(from, start)
}

function place(el) {
  const scrolled = el.scrollTop
  el.style.translate = ''
  el.style.maxHeight = ''
  el.style.overflowY = ''
  let [left, top, right, bottom] = [GAP, GAP, window.innerWidth - GAP, window.innerHeight - GAP]
  for (let e = el.parentElement; e && e !== document.body; e = e.parentElement) {
    const { overflowX, overflowY } = getComputedStyle(e)
    if (overflowX === 'visible' && overflowY === 'visible') continue
    const c = e.getBoundingClientRect()
    left = Math.max(left, c.left)
    top = Math.max(top, c.top)
    right = Math.min(right, c.right)
    bottom = Math.min(bottom, c.bottom)
  }
  let r = el.getBoundingClientRect()
  if (r.bottom > bottom) {
    // Under the button as much as fits, unless that is next to nothing: then it moves up.
    el.style.maxHeight = `${Math.floor(Math.max(Math.min(LEAST, bottom - top), bottom - r.top))}px`
    el.style.overflowY = 'auto'
    r = el.getBoundingClientRect()
  }
  el.scrollTop = scrolled
  const dx = Math.round(shiftInto(r.left, r.right, left, right) - r.left)
  const dy = Math.round(shiftInto(r.top, r.bottom, top, bottom) - r.top)
  if (dx || dy) el.style.translate = `${dx}px ${dy}px`
}

export function keepInView(el) {
  if (!el) return undefined
  const again = () => place(el)
  again()
  const sizes = new ResizeObserver(again) // its contents change, and so does the window
  sizes.observe(el)
  window.addEventListener('resize', again)
  return () => {
    sizes.disconnect()
    window.removeEventListener('resize', again)
  }
}
