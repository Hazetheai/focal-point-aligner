import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useHelpLevel } from './helpLevel.js'
import { HELP_TEXT } from './helpText.js'

const LOW_DELAY_MS = 2500
const GAP = 8

/**
 * App-wide tooltips for the help level. Medium leaves the browser's own `title` tooltips alone.
 * High and Low lift `title` off the hovered control (so the browser shows nothing) and draw
 * their own: High at once with an explanation, Low with just the name after a few seconds.
 */
export default function HelpTips() {
  const [level] = useHelpLevel()
  const [tip, setTip] = useState(null)
  const boxRef = useRef(null)
  const [pos, setPos] = useState(null)

  useEffect(() => {
    if (level === 'medium') return undefined
    let current = null
    let timer = null

    const restore = () => {
      clearTimeout(timer)
      if (current) {
        const saved = current.dataset.fpaTitle
        if (saved != null && !current.hasAttribute('title')) current.setAttribute('title', saved)
        delete current.dataset.fpaTitle
        current = null
      }
      setTip(null)
    }

    const show = (el) => {
      if (!el.isConnected) return
      const title = el.dataset.fpaTitle || ''
      const label = el.getAttribute('aria-label') || ''
      const text = level === 'high'
        ? (el.dataset.help || HELP_TEXT[label] || HELP_TEXT[title]
          || HELP_TEXT[label.replace(/\s*[:(].*$/, '')] || '')
        : ''
      setTip({ title, text, rect: el.getBoundingClientRect() })
    }

    const take = (el) => {
      if (!el || el === current) return
      if (el.closest('.help-tip, .tour-layer')) return
      restore()
      const title = el.getAttribute('title')
      if (!title) return
      current = el
      el.dataset.fpaTitle = title
      el.removeAttribute('title')
      if (level === 'high') show(el)
      else timer = setTimeout(() => show(el), LOW_DELAY_MS)
    }

    const onOver = (e) => take(e.target.closest?.('[title]'))
    const onOut = (e) => {
      if (current && !(e.relatedTarget && current.contains(e.relatedTarget))) restore()
    }
    const onFocusIn = (e) => {
      if (level === 'high' && e.target.matches?.(':focus-visible')) take(e.target.closest?.('[title]'))
    }
    const onFocusOut = () => restore()
    const hide = () => { clearTimeout(timer); setTip(null) }

    document.addEventListener('pointerover', onOver)
    document.addEventListener('pointerout', onOut)
    document.addEventListener('focusin', onFocusIn)
    document.addEventListener('focusout', onFocusOut)
    document.addEventListener('pointerdown', hide, true)
    document.addEventListener('keydown', hide, true)
    window.addEventListener('scroll', hide, true)
    window.addEventListener('blur', restore)
    return () => {
      restore()
      document.removeEventListener('pointerover', onOver)
      document.removeEventListener('pointerout', onOut)
      document.removeEventListener('focusin', onFocusIn)
      document.removeEventListener('focusout', onFocusOut)
      document.removeEventListener('pointerdown', hide, true)
      document.removeEventListener('keydown', hide, true)
      window.removeEventListener('scroll', hide, true)
      window.removeEventListener('blur', restore)
    }
  }, [level])

  useLayoutEffect(() => {
    const box = boxRef.current
    if (!tip || !box) {
      setPos(null)
      return
    }
    const { rect } = tip
    const w = box.offsetWidth
    const h = box.offsetHeight
    const vw = window.innerWidth
    const vh = window.innerHeight
    let top = rect.bottom + GAP
    if (top + h > vh - GAP) top = Math.max(GAP, rect.top - GAP - h)
    const left = Math.min(Math.max(GAP, rect.left + rect.width / 2 - w / 2), vw - w - GAP)
    setPos({ left, top })
  }, [tip])

  if (!tip) return null
  return (
    <div
      ref={boxRef}
      className={`help-tip${tip.text ? ' rich' : ''}`}
      role="tooltip"
      style={pos ? { left: pos.left, top: pos.top } : { left: -9999, top: -9999 }}
    >
      <div className="help-tip-title">{tip.title}</div>
      {tip.text && <div className="help-tip-text">{tip.text}</div>}
    </div>
  )
}
