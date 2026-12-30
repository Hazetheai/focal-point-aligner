import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { marked } from 'marked'
import { invoke } from '@tauri-apps/api/core'
import { api, isTauriApp, pickFolder } from './api.js'
import { HELP_LEVELS, useHelpLevel } from './helpLevel.js'

const GUIDE_PAGES = [
  { id: 'README.md', label: 'Welcome' },
  { id: 'screens.md', label: 'The screens' },
  { id: 'workflow.md', label: 'Step by step' },
  { id: 'framing.md', label: 'Fill or Place' },
  { id: 'import-batch.md', label: 'Folders & downloads' },
  { id: 'video-keyframes.md', label: 'Videos' },
  { id: 'phone.md', label: 'On the phone' },
  { id: 'keyboard.md', label: 'Keyboard shortcuts' },
  { id: 'troubleshooting.md', label: 'Something not working?' },
]

const DEVELOPER_PAGES = [
  { id: 'developer.md', label: 'For developers' },
  { id: 'getting-started.md', label: 'Install & build' },
  { id: 'about', label: 'About' },
]

const ABOUT_MD = `# About Focal Point Aligner

**Focal Point Aligner** lines up photos and videos around a focal point and exports them at one shared size.

React + FastAPI, with an optional Tauri desktop shell. The desktop app needs its project checkout and \`./venv\` (or \`FPA_ROOT\` / \`FPA_PYTHON\`).
`

const STATUS_MARK = { ok: '✓', warn: '!', error: '✕' }
const FLAG_LABEL = { update: 'Update', incompatible: 'Incompatible' }

/** Check setup → Montage: where Montage is (pref montage_home). Saves through POST /prefs. */
function MontageHomeControl({ info, onChanged }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const save = async (value) => {
    setBusy(true)
    setError('')
    try {
      await api.savePrefs({ montage_home: value })
      onChanged()
    } catch (e) {
      setError(e.message || String(e))
    } finally {
      setBusy(false)
    }
  }
  const choose = async () => {
    try {
      const path = await pickFolder("Choose Montage's folder (the one with bridge/webui.py)")
      if (path) await save(path)
    } catch (e) {
      setError(e.message || String(e))
    }
  }
  const current = info?.home || ''
  const source = info?.env != null ? 'Set by FPA_MONTAGE_ROOT'
    : !current ? 'Turned off'
      : info?.pref ? 'Chosen here' : 'Default folder'
  return (
    <div className="setup-action">
      <span className="setup-action-path muted" title={current || 'Turned off'}>{source}</span>
      <button
        type="button"
        className="secondary"
        disabled={busy}
        title="Choose the folder Montage is in (the one with bridge/webui.py)"
        aria-label="Choose Montage folder"
        onClick={choose}
      >
        Choose…
      </button>
      <button
        type="button"
        className="secondary"
        disabled={busy || !info?.default || current === info.default}
        title={`Look for Montage in ${info?.default || '~/Dev/montage'}`}
        aria-label="Use the default Montage folder"
        onClick={() => save(info.default)}
      >
        Default
      </button>
      <button
        type="button"
        className="secondary"
        disabled={busy || !current}
        title="Do not look for Montage (hides Open in Montage and its tag suggestions)"
        aria-label="Turn off Montage"
        onClick={() => save('')}
      >
        Turn off
      </button>
      {info?.env != null && (
        <span className="setup-fix muted">FPA_MONTAGE_ROOT wins for this run; the folder chosen here is used when it is not set.</span>
      )}
      {error && <span className="setup-fix error">{error}</span>}
    </div>
  )
}

/** Check setup → Tools' registry: what other tools changed since this one was checked with them. */
function RegistryFlags({ flags }) {
  if (!flags?.length) return null
  return (
    <ul className="setup-flags">
      {flags.map((f, i) => (
        <li key={`${f.tool}-${i}`} className={f.level}>
          <span className={`chip ${f.level}`}>{FLAG_LABEL[f.level] || f.level}</span>
          <span>{f.text}</span>
        </li>
      ))}
    </ul>
  )
}

/** Help → Something not working?: runs GET /diagnostics and lists what the app needs. */
function SetupCheck() {
  const [state, setState] = useState({ loading: true, data: null, error: '' })
  const [copied, setCopied] = useState(false)

  const run = useCallback(() => {
    setState((s) => ({ ...s, loading: true, error: '' }))
    api.diagnostics()
      .then((data) => setState({ loading: false, data, error: '' }))
      .catch((e) => setState({
        loading: false,
        data: null,
        error: `The app's engine did not answer (${e.message || e}). Close the app completely and open it again.`,
      }))
  }, [])

  useEffect(() => { run() }, [run])

  const { data } = state
  const summary = !data ? '' : data.status === 'ok'
    ? 'Everything the app needs is in place.'
    : data.status === 'warn'
      ? 'The app works; some extras are missing (see below).'
      : 'Something the app needs is missing. The fix is listed below.'

  return (
    <section className="setup-check" aria-label="Check setup">
      <div className="setup-check-head">
        <h3>Check setup</h3>
        {data?.version && <span className="muted mono">v{data.version}</span>}
        <span className="grow" />
        <button type="button" className="secondary" disabled={state.loading} onClick={run}>
          {state.loading ? 'Checking…' : 'Check again'}
        </button>
        <button
          type="button"
          className="secondary"
          disabled={!data}
          title="Copy the result as text, to send to whoever helps you"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(data.report)
              setCopied(true)
              setTimeout(() => setCopied(false), 1500)
            } catch { /* ignore */ }
          }}
        >
          {copied ? 'Copied' : 'Copy result'}
        </button>
      </div>
      {state.error && <p className="error">{state.error}</p>}
      {data && (
        <>
          <p className={`setup-summary ${data.status}`}>{summary}</p>
          <ul className="setup-list">
            {data.checks.map((c) => (
              <li key={c.id} className={c.status}>
                <span className="setup-mark" aria-label={c.status}>{STATUS_MARK[c.status]}</span>
                <span className="setup-label">{c.label}</span>
                <span className="setup-detail muted" title={c.detail}>{c.detail}</span>
                {c.fix && <span className="setup-fix">{c.fix}</span>}
                {c.id === 'montage_home' && <MontageHomeControl info={data.montage} onChanged={run} />}
                {c.id === 'registry' && <RegistryFlags flags={data.registry?.flags} />}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

function normalizePage(page) {
  if (!page || page === 'about' || page === 'About') return 'about'
  if (page === 'index' || page === 'readme' || page === 'README') return 'README.md'
  return page.endsWith('.md') ? page : `${page}.md`
}

async function loadDocMarkdown(page) {
  const key = normalizePage(page)
  if (key === 'about') return ABOUT_MD

  if (isTauriApp()) {
    try {
      return await invoke('read_user_doc', { name: key })
    } catch {
      /* fall through to fetch */
    }
  }

  const url = `/docs/user/${key === 'README.md' ? 'README.md' : key}`
  const res = await fetch(url)
  if (!res.ok) throw new Error(`Could not load ${key}`)
  return res.text()
}

/**
 * Rewrite relative .md links in rendered HTML to stay inside the viewer, and point relative
 * images (img/…) at the docs copy bundled with the web UI (browser and desktop alike).
 */
/** Heading text -> anchor id ("Work in place" -> "work-in-place"), as GitHub makes them. */
function slugify(text) {
  return String(text).replace(/<[^>]+>/g, '').toLowerCase().trim()
    .replace(/&[a-z]+;/g, '').replace(/[^a-z0-9 -]/g, '').replace(/\s+/g, '-')
}

function rewriteDocLinks(html) {
  return html
    // Headings get ids (prefixed, so they never clash with the app's) for #links.
    .replace(/<h([234])>([\s\S]*?)<\/h\1>/g, (_m, n, inner) => `<h${n} id="help-${slugify(inner)}">${inner}</h${n}>`)
    .replace(/href="([^"]+\.md)(?:#([^"]*))?"/g, (_m, href, frag) => {
      const file = href.split('/').pop()
      return `href="#" data-doc="${file}"${frag ? ` data-anchor="${frag}"` : ''}`
    })
    .replace(/href="#([^"]+)"/g, (_m, frag) => `href="#" data-anchor="${frag}"`)
    // A web page opens in the browser, never in the app's own window (onBodyClick).
    .replace(/<a href="(https?:[^"]+)"/g, '<a href="$1" target="_blank" rel="noreferrer"')
    .replace(/<img src="(?![a-z]+:|\/)([^"]+)"/g, (_m, src) => (
      `<img loading="lazy" title="Click to enlarge" src="/docs/user/${src}"`
    ))
}

/** Scroll a Help heading to the top. Pictures above it load lazily and would push it down,
 *  so load them now and scroll again as each arrives. */
function scrollToHeading(root, frag) {
  const el = root?.querySelector(`#help-${CSS.escape(frag)}`)
  if (!el) return
  el.scrollIntoView({ block: 'start' })
  for (const img of root.querySelectorAll('img')) {
    if (img.complete || !(img.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING)) continue
    img.loading = 'eager'
    img.addEventListener('load', () => el.scrollIntoView({ block: 'start' }), { once: true })
  }
}

/** Split rendered markdown after its first <h1> (or nothing when there is none). */
function splitTitle(html) {
  const end = html.indexOf('</h1>')
  return end < 0 ? ['', html] : [html.slice(0, end + 5), html.slice(end + 5)]
}

export default function Help({ open, page = 'README.md', onClose, onNavigate, onStartTour }) {
  const [markdown, setMarkdown] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [zoom, setZoom] = useState(null)
  const contentRef = useRef(null)
  const anchorRef = useRef(null) // heading to scroll to once the next page has rendered
  const active = normalizePage(page)
  const [level, setLevel] = useHelpLevel()
  const developer = DEVELOPER_PAGES.some((p) => p.id === active)
  const pages = developer ? DEVELOPER_PAGES : GUIDE_PAGES

  useEffect(() => {
    if (!open) return undefined
    function onKey(ev) {
      // No key reaches the app behind Help (arrows would change pictures, X would discard…).
      // Default actions stay, so arrows / Page Down scroll and Tab moves focus here.
      ev.stopPropagation()
      if (ev.key === 'Escape') {
        ev.preventDefault()
        if (zoom) setZoom(null)
        else onClose?.()
      }
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [open, onClose, zoom])

  useEffect(() => setZoom(null), [active, open])

  useEffect(() => {
    if (!open) return
    let cancelled = false
    setLoading(true)
    setError('')
    loadDocMarkdown(active)
      .then((text) => {
        if (!cancelled) setMarkdown(text)
      })
      .catch((e) => {
        if (!cancelled) {
          setMarkdown('')
          setError(e.message || String(e))
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => { cancelled = true }
  }, [open, active])

  const html = useMemo(() => {
    if (!markdown) return ''
    return rewriteDocLinks(marked.parse(markdown, { async: false }))
  }, [markdown])

  useEffect(() => {
    const frag = anchorRef.current
    if (!frag || loading || !html) return
    anchorRef.current = null
    scrollToHeading(contentRef.current, frag)
  }, [html, loading])

  if (!open) return null

  function onBodyClick(ev) {
    const img = ev.target.closest('.help-markdown img')
    if (img) {
      setZoom({ src: img.getAttribute('src'), alt: img.getAttribute('alt') || '' })
      return
    }
    const web = ev.target.closest('a[target="_blank"]')
    if (web && isTauriApp()) {
      ev.preventDefault()
      invoke('plugin:shell|open', { path: web.href }).catch(() => {})
      return
    }
    const a = ev.target.closest('a[data-doc], a[data-anchor]')
    if (!a) return
    ev.preventDefault()
    const next = a.getAttribute('data-doc')
    const frag = a.getAttribute('data-anchor')
    if (next && normalizePage(next) !== active) {
      anchorRef.current = frag
      onNavigate?.(next)
    } else if (frag) {
      scrollToHeading(contentRef.current, frag)
    }
  }

  return (
    <div className="help-modal" role="dialog" aria-modal="true" aria-label="Help">
      <div className="help-card">
        <div className="help-header">
          <h2>Help</h2>
          <div className="help-level" role="group" aria-label="Help level">
            <span className="help-level-label">Help level</span>
            {HELP_LEVELS.map((l) => (
              <button
                key={l.id}
                type="button"
                className={level === l.id ? '' : 'secondary'}
                aria-pressed={level === l.id}
                title={l.title}
                onClick={() => setLevel(l.id)}
              >
                {l.label}
              </button>
            ))}
          </div>
          <span className="grow" />
          {onStartTour && (
            <button type="button" onClick={onStartTour} title="A short walk around this screen">
              Take the tour
            </button>
          )}
          <button type="button" className="secondary" onClick={onClose}>Close</button>
        </div>
        <div className="help-body">
          <nav className="help-toc" aria-label="Topics">
            <div className="help-sections" role="tablist" aria-label="Guide or developer notes">
              <button
                type="button"
                role="tab"
                aria-selected={!developer}
                className={developer ? 'secondary' : ''}
                onClick={() => onNavigate?.('README.md')}
              >
                Guide
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={developer}
                className={developer ? '' : 'secondary'}
                title="Installing, building and technical details"
                onClick={() => onNavigate?.('developer.md')}
              >
                Developer
              </button>
            </div>
            {pages.map((p) => (
              <button
                key={p.id}
                type="button"
                className={active === p.id ? 'help-toc-active' : 'secondary'}
                onClick={() => onNavigate?.(p.id)}
              >
                {p.label}
              </button>
            ))}
          </nav>
          <div className="help-content" ref={contentRef} onClick={onBodyClick}>
            {loading && <p className="muted">Loading…</p>}
            {error && <p className="error">{error}</p>}
            {!loading && !error && (active === 'troubleshooting.md' ? (
              // Page title first, then the setup check, then the rest of the page.
              <>
                <div className="help-markdown" dangerouslySetInnerHTML={{ __html: splitTitle(html)[0] }} />
                <SetupCheck />
                <div className="help-markdown" dangerouslySetInnerHTML={{ __html: splitTitle(html)[1] }} />
              </>
            ) : (
              <div className="help-markdown" dangerouslySetInnerHTML={{ __html: html }} />
            ))}
          </div>
        </div>
      </div>
      {zoom && (
        <button
          type="button"
          className="help-zoom"
          title="Close the picture (Esc)"
          aria-label="Close the picture"
          onClick={() => setZoom(null)}
        >
          <img src={zoom.src} alt={zoom.alt} />
        </button>
      )}
    </div>
  )
}
