import { useEffect, useMemo, useRef, useState } from 'react'
import { keepInView } from './keepInView.js'
import { api, isTauriApp, pickFile, pickFolder, pickFolders, readSse } from './api.js'
import {
  IconChevron,
  IconClose,
  IconDownload,
  IconFile,
  IconFixExt,
  IconFolder,
  IconFolderPlus,
  IconHelp,
  IconHistory,
  IconInPlace,
  IconLink,
  IconMerge,
  IconMoon,
  IconOpenSet,
  IconPhoneImport,
  IconPlayNext,
  IconRefresh,
  IconSun,
  IconTools,
} from './icons.jsx'
import ExportModeSwitch from './ExportMode.jsx'
import PhoneAdd from './PhoneAdd.jsx'
import { plural, runsText } from './phoneAdd.js'
import { TRASH } from './platform.js'
import VideoToolsNote from './VideoToolsNote.jsx'

const STATUS_LABEL = { new: 'New', in_progress: 'In progress', exported: 'Exported' }
const STATUS_LABEL_IN_PLACE = { ...STATUS_LABEL, exported: 'Archived' }

const FOLDER_TOKENS = [
  { token: '{name}', tip: 'Name captured from the list filename' },
  { token: '{n}', tip: '1-based index among lists (1, 2, 3…)' },
  { token: '{nn}', tip: 'Zero-padded index (01, 02, 03…)' },
  { token: '{stem}', tip: 'Full list filename without .txt' },
]

/** The separator a path uses: a backslash for a Windows path (C:\… or \\server\…), else "/". */
function pathSep(path) {
  return /^(?:[A-Za-z]:\\|\\\\)/.test(String(path || '')) ? '\\' : '/'
}

function shortPath(path, max = 56) {
  const raw = String(path || '')
  const sep = pathSep(raw)
  // ~ for the home folder: /Users/<name> on the Mac, C:\Users\<name> on Windows.
  const home = raw.match(/^(?:\/Users\/[^/]+|[A-Za-z]:\\Users\\[^\\]+)/)
  const p = home ? `~${raw.slice(home[0].length)}` : raw
  if (p.length <= max) return p
  // Keep the end (the part that tells folders apart): …/parent/name
  const parts = p.split(/[\\/]/).filter(Boolean)
  let tail = parts.pop() || ''
  while (parts.length && tail.length + parts[parts.length - 1].length + 3 < max) {
    tail = `${parts.pop()}${sep}${tail}`
  }
  return `…${sep}${tail}`
}

function folderName(path) {
  return String(path || '').replace(/[\\/]$/, '').split(/[\\/]/).pop()
}

const isZip = (path) => /\.zip(\.\d{3})?$/i.test(String(path || '')) // .zip.001…: a large set in parts
const firstPart = (path) => String(path).replace(/(\.zip)\.\d{3}$/i, '$1.001')

/** Status line for sets imported from the phone app (POST /workdir/import-archive replies). */
function phoneImportMessage(results) {
  if (results.length !== 1) {
    return `Added ${plural(results.length, 'set')} from the phone: ${results.map((r) => r.name).join(', ')}`
  }
  const r = results[0]
  const kept = [r.focal_points && 'focal points', r.tags && 'tags'].filter(Boolean)
  const skipped = r.skipped || []
  return `Added ${r.name} from the phone: ${plural(r.media || 0, 'file')}${runsText(r)}`
    + (kept.length ? ` with ${kept.join(' and ')}` : '')
    + (skipped.length ? ` · skipped ${skipped.slice(0, 3).join(', ')}${skipped.length > 3 ? ` and ${skipped.length - 3} more` : ''}` : '')
}

/** Popover menu anchored to its trigger (absolute, out of flow). Closes on outside click / Esc. */
function Menu({ label, title, icon, children, align = 'right', disabled }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const onDown = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false) }
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])
  return (
    <div className="menu-anchor" ref={ref}>
      <button
        type="button"
        className="secondary"
        title={title}
        aria-label={title}
        aria-haspopup="menu"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => setOpen((v) => !v)}
      >
        {icon}{label && <span>{label}</span>}<IconChevron />
      </button>
      {open && (
        <div ref={keepInView} className={`menu ${align}`} role="menu" onClick={() => setOpen(false)}>
          {children}
        </div>
      )}
    </div>
  )
}

export default function Opener({ onStart, onBatchSession, theme = 'dark', onToggleTheme, onOpenHelp, onStartTour }) {
  const [workdir, setWorkdir] = useState('')
  const [mode, setMode] = useState('copy') // 'copy' | 'in_place' (per working directory)
  const [sets, setSets] = useState([])
  const [recent, setRecent] = useState([])
  const [splitSubfolders, setSplitSubfolders] = useState(false)
  const [error, setError] = useState('')
  const [info, setInfo] = useState('')
  const [busy, setBusy] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const [dialog, setDialog] = useState(null) // 'import' | 'phone' | 'merge' | 'fix'
  const [fixPlan, setFixPlan] = useState(null)
  const [mergePick, setMergePick] = useState([])
  const [mergeName, setMergeName] = useState('merged')
  const [useAligned, setUseAligned] = useState(true)
  // Import
  const [importName, setImportName] = useState('imported')
  const [importPrefix, setImportPrefix] = useState('image_urls--')
  const [importSuffix, setImportSuffix] = useState('')
  const [importFolderTemplate, setImportFolderTemplate] = useState('{name}')
  const [importUrls, setImportUrls] = useState('')
  const [importFile, setImportFile] = useState('')
  const [importFolder, setImportFolder] = useState('')
  const [importProgress, setImportProgress] = useState(null)
  const [importLog, setImportLog] = useState([])
  const [dragOver, setDragOver] = useState(false)

  const pending = sets.filter((s) => s.status !== 'exported' && s.available && s.media_count > 0)
  const internalCount = sets.filter((s) => !s.external).length
  const inPlace = mode === 'in_place'
  const statusLabel = inPlace ? STATUS_LABEL_IN_PLACE : STATUS_LABEL
  // In place may rename any set's files; otherwise only sets inside the working directory.
  const fixableCount = inPlace ? sets.length : internalCount

  const urlCount = useMemo(
    () => importUrls.split(/\n/).map((l) => l.trim()).filter((l) => /^https?:\/\//i.test(l)).length,
    [importUrls],
  )
  const importNamePattern = `${importPrefix}{name}${importSuffix}`
  const importNameExample = useMemo(() => {
    const sample = 'cats'
    const fileStem = importNamePattern.replace('{name}', sample)
    const folder = importFolderTemplate
      .replace('{name}', sample)
      .replace('{nn}', '01')
      .replace('{n}', '1')
      .replace('{stem}', fileStem)
    return `${fileStem}.txt → ${folder}/`
  }, [importNamePattern, importFolderTemplate])

  function applyPayload(data) {
    setWorkdir(data.workdir || '')
    setMode(data.mode === 'in_place' ? 'in_place' : 'copy')
    setSets(data.sets || [])
  }

  async function run(fn) {
    setError('')
    setInfo('')
    setBusy(true)
    try {
      return await fn()
    } catch (e) {
      setError(e.message || String(e))
      return null
    } finally {
      setBusy(false)
    }
  }

  // Restore: the server's open working directory, else the last one used.
  useEffect(() => {
    let cancelled = false
    ;(async () => {
      try {
        // The app's window can open before its engine answers: wait for it instead of showing
        // the empty start screen. That comes after 30 s, and the wait goes on behind it.
        for (let i = 0; !cancelled; i += 1) {
          if (i === 60) setLoaded(true)
          try { await api.health(); break } catch (e) {
            if (e.otherEngine) { if (!cancelled) setError(e.message); return }
            await new Promise((r) => setTimeout(r, 500))
          }
        }
        const prefs = await api.prefs()
        if (cancelled) return
        setRecent(prefs.recent_workdirs || [])
        if (prefs.import_name_pattern?.includes('{name}')) {
          const [pre, suf] = prefs.import_name_pattern.split('{name}')
          setImportPrefix(pre)
          setImportSuffix(suf || '')
        }
        if (prefs.import_folder_template) setImportFolderTemplate(prefs.import_folder_template)
        const current = await api.workdir()
        if (cancelled) return
        if (current.workdir) applyPayload(current)
        else if (prefs.workdir) {
          const data = await api.workdirOpen(prefs.workdir).catch((e) => { if (!cancelled) setError(e.message) })
          if (!cancelled && data) applyPayload(data)
        }
      } catch {
        /* API not up yet: the empty state offers a picker */
      } finally {
        if (!cancelled) setLoaded(true)
      }
    })()
    return () => { cancelled = true }
  }, [])

  // Tauri: drop folders anywhere on the window to add them; a dropped .zip is a set from the phone.
  const dropRef = useRef(null)
  useEffect(() => {
    if (!isTauriApp()) return undefined
    let unlisten = null
    let cancelled = false
    import('@tauri-apps/api/webview')
      .then(({ getCurrentWebview }) => getCurrentWebview().onDragDropEvent((ev) => {
        const t = ev.payload?.type
        if (t === 'enter' || t === 'over') setDragOver(true)
        else if (t === 'leave') setDragOver(false)
        else if (t === 'drop') {
          setDragOver(false)
          if (ev.payload.paths?.length) dropRef.current?.(ev.payload.paths)
        }
      }))
      .then((fn) => { if (cancelled) fn(); else unlisten = fn })
      .catch(() => {})
    return () => {
      cancelled = true
      if (typeof unlisten === 'function') unlisten()
    }
  }, [])

  async function openWorkdir(path) {
    if (!path) return
    const data = await run(() => api.workdirOpen(path))
    if (data) {
      applyPayload(data)
      setRecent((cur) => [data.workdir, ...cur.filter((p) => p !== data.workdir)].slice(0, 8))
    }
  }

  async function chooseWorkdir() {
    try {
      const path = await pickFolder('Choose a working directory (outputs and focal data go here)')
      if (path) await openWorkdir(path)
    } catch (e) {
      setError(e.message)
    }
  }

  async function addFolders(paths) {
    if (!workdir) {
      setError('Choose a working directory first')
      return
    }
    let list = paths
    if (!list) {
      try {
        list = await pickFolders(inPlace ? 'Add folders (export will replace their files)' : 'Add folders (they are only read, never changed)')
      } catch (e) {
        setError(e.message)
        return
      }
    }
    if (!list?.length) return
    const data = await run(() => api.workdirAdd(list, splitSubfolders))
    if (data) {
      applyPayload(data)
      const n = data.added?.length || 0
      setInfo(n ? `Added ${n} set${n === 1 ? '' : 's'}: ${data.added.join(', ')}` : 'Those folders are already in the list')
      if (data.skipped?.length) setError(`${n ? `Added ${data.added.join(', ')}. ` : ''}${data.skipped.join('. ')}`)
    }
  }

  // Sets sent from the phone app ("Send to Mac"): a zip with the photos, focal points, order and tags,
  // dropped on the window or chosen in the Add from phone dialog.
  async function addFromPhone(paths) {
    if (!workdir) {
      setError('Choose a working directory first')
      return
    }
    let list = paths
    if (!list) {
      try {
        const path = await pickFile('Choose a set sent from the phone (.zip)', ['zip', '001'], 'Zip archive')
        list = path ? [path] : []
      } catch (e) {
        setError(e.message)
        return
      }
    }
    if (!list.length) return
    setDialog(null)
    await run(async () => {
      const done = []
      const failed = []
      let payload = null
      for (const path of list) {
        try {
          payload = await api.workdirImportArchive(path)
          done.push(payload)
        } catch (e) {
          failed.push(`${folderName(path)}: ${e.message || e}`)
        }
      }
      applyPayload(payload || await api.workdir())
      if (failed.length) {
        throw new Error((done.length ? `${phoneImportMessage(done)} · ` : '') + `Could not import ${failed.join(' · ')}`)
      }
      setInfo(phoneImportMessage(done))
    })
  }

  async function addDropped(paths) {
    const zips = [...new Set(paths.filter(isZip).map(firstPart))]
    const folders = paths.filter((p) => !isZip(p))
    if (zips.length) await addFromPhone(zips)
    if (folders.length) await addFolders(folders)
  }
  useEffect(() => { dropRef.current = addDropped })

  async function removeSet(name) {
    const data = await run(() => api.workdirRemove(name))
    if (data) {
      applyPayload(data)
      setInfo(`Removed ${name} from the list. Its files, exports and focal data are kept.`)
    }
  }

  async function openSet(name) {
    const data = await run(() => api.workdirOpenSet(name))
    if (data?.session) onStart(data.session, name)
  }

  async function workThrough() {
    const data = await run(() => api.workdirNext(true))
    if (!data) return
    if (data.done || !data.session) {
      setInfo('Every set is exported')
      return
    }
    onBatchSession(data.session, data.set)
  }

  async function refresh() {
    const data = await run(() => api.workdir())
    if (data) applyPayload(data)
  }

  // ---------- Tools ----------

  /** Sets left as they are, and why (a tag file that cannot be read, ...). */
  const fixRefused = (report) => (report.folders || []).filter((f) => f.error).map((f) => `${f.set}: ${f.error}`).join(' · ')

  async function previewFix() {
    const data = await run(() => api.workdirFixExtensions(true))
    if (!data) return
    const items = (data.report.folders || []).flatMap((f) => (f.renamed || []).map((r) => ({ ...r, set: f.set })))
    const refused = fixRefused(data.report)
    if (refused) setError(refused)
    if (!items.length) {
      if (!refused) setInfo(`Every image extension already matches its contents${inPlace ? '' : ' in the sets inside the working directory'}`)
      return
    }
    setFixPlan(items)
    setDialog('fix')
  }

  async function applyFix() {
    const data = await run(() => api.workdirFixExtensions(false))
    if (!data) return
    applyPayload(data)
    const done = `Renamed ${data.report.renamed} file(s) to match their contents; focal points kept`
    const refused = fixRefused(data.report)
    if (refused) setError(`${data.report.renamed ? `${done}. ` : ''}${refused}`)
    else setInfo(done)
    setDialog(null)
    setFixPlan(null)
  }

  async function changeMode(next) {
    const data = await run(() => api.workdirMode(next))
    if (!data) return
    applyPayload(data)
    setInfo(next === 'in_place'
      ? 'Work in place: export now replaces the files in each set\'s own folder'
      : 'Separate copies: exports go to <set>_aligned; your folders are not changed')
  }

  function openMerge() {
    setMergePick([])
    setDialog('merge')
  }

  async function doMerge() {
    const data = await run(() => api.workdirMerge(mergePick, mergeName.trim(), useAligned && !inPlace))
    if (!data) return
    applyPayload(data)
    const r = data.report
    const done = `Merged ${r.merged_count} file(s) into ${folderName(r.dest)}`
    if (r.warnings?.length) setError(`${done}. ${r.warnings.slice(0, 5).join(' · ')}${r.warnings.length > 5 ? ' · …' : ''}`)
    else setInfo(done)
    setDialog(null)
  }

  // ---------- Import ----------

  async function runImport() {
    setImportProgress(null)
    setImportLog([])
    const body = {
      dest: workdir,
      force: false,
      name_pattern: importNamePattern,
      folder_template: importFolderTemplate.trim() || '{name}',
    }
    if (importUrls.trim()) {
      body.name = importName.trim() || 'imported'
      body.urls = importUrls.split(/\n/).map((l) => l.trim()).filter((l) => /^https?:\/\//i.test(l))
      if (!body.urls.length) {
        setError('Paste at least one http(s) URL')
        return
      }
    } else if (importFile) {
      body.url_file = importFile
    } else if (importFolder) {
      body.url_folder = importFolder
    } else {
      setError('Paste URLs, pick a .txt list, or pick a folder of .txt lists')
      return
    }
    await run(async () => {
      setImportProgress({ message: 'Starting download…', done: 0, total: 0 })
      await api.savePrefs({
        import_name_pattern: importNamePattern,
        import_folder_template: body.folder_template,
      }).catch(() => {})
      const res = await api.importDownload(body)
      const report = await readSse(res, (ev) => {
        if (ev.phase === 'download') {
          setImportProgress({ done: ev.done, total: ev.total, message: `${ev.folder}: ${ev.done}/${ev.total}` })
          if (ev.label) {
            setImportLog((log) => {
              const line = ev.label.startsWith('failed:')
                ? `Failed ${ev.folder}: ${ev.label.slice(7)}`
                : `${ev.folder}/${ev.label}`
              return log[log.length - 1] === line ? log : [...log, line].slice(-12)
            })
          }
        }
      })
      if (!report || report.phase === 'error' || report.error) {
        throw new Error(report?.error || 'Import failed')
      }
      setImportProgress({ message: 'Done', done: report.total_downloaded, total: report.total_urls })
      const data = await api.workdir()
      applyPayload(data)
      setDialog(null)
      setInfo(`Downloaded ${report.total_downloaded}/${report.total_urls}`
        + (report.total_failed ? ` (${report.total_failed} failed)` : '')
        + ' into the working directory')
    })
  }

  async function pickImportFile() {
    try {
      const path = await pickFile('Select URL list', ['txt', 'text'])
      if (path) setImportFile(path)
    } catch (e) {
      setError(e.message)
    }
  }

  async function pickImportFolder() {
    try {
      const path = await pickFolder('Select folder of URL lists')
      if (path) setImportFolder(path)
    } catch (e) {
      setError(e.message)
    }
  }

  // ---------- Render ----------

  const recentOthers = recent.filter((p) => p !== workdir)

  return (
    <div className={`screen opener${dragOver ? ' drag-over' : ''}`}>
      <header className="topbar opener-header">
        <div className="opener-title">
          <h1>Focal Point Aligner</h1>
        </div>
        <div className="workdir-bar">
          {workdir && (
            <span className="workdir-path" title={`Working directory: ${workdir}`}>
              <span className="facts-role">Working dir</span>
              <span className="mono">{shortPath(workdir)}</span>
            </span>
          )}
          <button
            type="button"
            className="secondary icon-btn"
            data-tour="workdir"
            title="Choose working directory"
            aria-label="Choose working directory"
            onClick={chooseWorkdir}
          >
            <IconFolder />
          </button>
          <Menu title="Recent working directories" icon={<IconHistory />} disabled={!recentOthers.length}>
            {recentOthers.map((p) => (
              <button key={p} type="button" role="menuitem" title={p} onClick={() => openWorkdir(p)}>
                <span className="mono">{shortPath(p)}</span>
              </button>
            ))}
          </Menu>
        </div>
        <div className="opener-header-actions">
          <button type="button" className="secondary icon-btn" data-tour="help" title="Help" aria-label="Help" onClick={() => onOpenHelp?.('README.md')}>
            <IconHelp />
          </button>
          <button
            type="button"
            className="secondary icon-btn"
            title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            onClick={() => onToggleTheme?.()}
          >
            {theme === 'dark' ? <IconSun /> : <IconMoon />}
          </button>
        </div>
      </header>

      <main className="opener-body">
        <div className="opener-column">
          {!workdir ? (
            loaded && (
              <section className="panel opener-empty">
                <div className="panel-body">
                  <h2>Choose a working directory</h2>
                  <p className="panel-note">
                    Aligned exports and focal points for every set are saved there. Then add folders of
                    photos and clips from anywhere; they are only read, never changed.
                  </p>
                  <div className="btnrow">
                    <button type="button" onClick={chooseWorkdir}>
                      <IconFolder /> Choose working directory
                    </button>
                    {onStartTour && (
                      <button type="button" className="secondary" onClick={onStartTour} title="A short walk around this screen">
                        New here? Take the tour
                      </button>
                    )}
                  </div>
                  {recent.length > 0 && (
                    <>
                      <div className="panel-section-label">Recent</div>
                      <ul className="queue recent-list">
                        {recent.map((p) => (
                          <li key={p}>
                            <button type="button" className="link-row" title={p} onClick={() => openWorkdir(p)}>
                              <IconHistory /> <span className="mono">{shortPath(p)}</span>
                            </button>
                          </li>
                        ))}
                      </ul>
                    </>
                  )}
                </div>
              </section>
            )
          ) : (
            <section className="panel">
              <div className="panel-head">
                <span className="grow">Sets</span>
                <span className="mono">{sets.length ? `${pending.length} to do · ${sets.length} sets` : ''}</span>
              </div>
              <div className="panel-body">
                <div className={`mode-row${inPlace ? ' in-place' : ''}`} data-tour="export-mode">
                  <ExportModeSwitch mode={mode} onChange={changeMode} disabled={busy} />
                  <p className="mode-note">
                    {inPlace ? (
                      <>
                        <strong>Export replaces your files.</strong> Each set's folder gets the aligned pictures,
                        renamed <span className="mono">0000_name</span>, <span className="mono">0001_name</span>… in
                        your order. Originals and discarded files go to the {TRASH}.
                      </>
                    ) : (
                      <>
                        <strong>Your pictures are never changed.</strong> Aligned exports are saved as new files in{' '}
                        <span className="mono">&lt;set&gt;_aligned</span> inside the working directory.
                      </>
                    )}
                  </p>
                </div>
                <div className="btnrow sets-actions">
                  <button type="button" className="secondary" disabled={busy} data-tour="add-folders" onClick={() => addFolders()} title={inPlace ? 'Add folders from anywhere as sets. Export will replace their files (work in place).' : 'Add folders from anywhere as sets. They are only read, never changed.'}>
                    <IconFolderPlus /> Add folders
                  </button>
                  <label className="muted" title="Add each subfolder of a chosen folder as its own set, even when the folder has loose files too">
                    <input type="checkbox" checked={splitSubfolders} onChange={(e) => setSplitSubfolders(e.target.checked)} /> Subfolders as sets
                  </label>
                  <button type="button" className="secondary" disabled={busy} data-tour="add-urls" onClick={() => setDialog('import')} title="Download images from URL lists into the working directory as new sets">
                    <IconDownload /> Add from URLs
                  </button>
                  <button type="button" className="secondary" disabled={busy} onClick={() => setDialog('phone')} title="Add from phone" aria-label="Add from phone">
                    <IconPhoneImport /> Add from phone…
                  </button>
                  <span className="grow" />
                  <Menu label="Tools" title="Folder tools" icon={<IconTools />} disabled={busy}>
                    <button type="button" role="menuitem" disabled={sets.length < 1} onClick={openMerge} title="Copy sets into one new set in the working directory">
                      <IconMerge /> Merge sets…
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      disabled={!fixableCount}
                      onClick={previewFix}
                      title={fixableCount
                        ? `Rename images whose extension does not match their contents${inPlace ? ', in every set' : ''}. Focal points are kept.`
                        : 'Only for sets inside the working directory. Added folders are never renamed (unless you work in place).'}
                    >
                      <IconFixExt /> Fix extensions…
                    </button>
                  </Menu>
                </div>

                <ul className="sets" aria-label="Sets" data-tour="sets">
                  {sets.length > 0 && (
                    <li className="set-head" aria-hidden="true">
                      <span>Set</span><span>Source</span><span className="r">Media</span><span className="r">Focal</span><span>Status</span><span />
                    </li>
                  )}
                  {sets.length === 0 && (
                    <li className="queue-empty">
                      No sets yet. Add folders of photos or clips{isTauriApp() ? ' (or drop them here)' : ''}, download from URLs, or add a set sent from the phone.
                    </li>
                  )}
                  {sets.map((s) => {
                    const canOpen = s.available && s.media_count > 0
                    return (
                      <li key={s.name} className={`set-row${canOpen ? '' : ' unavailable'}`}>
                        <button
                          type="button"
                          className="set-open"
                          disabled={!canOpen || busy}
                          title={canOpen ? `Open ${s.name}` : (s.available ? 'No photos or clips in this folder' : `Folder is missing: ${s.source}`)}
                          onClick={() => openSet(s.name)}
                        >
                          <span className="set-name">{s.name}</span>
                          <span className="set-source" title={s.source}>
                            {s.external && <IconLink />}
                            <span className="mono">{s.external ? shortPath(s.source, 34) : 'in working directory'}</span>
                          </span>
                          <span className="set-count mono">{s.media_count}</span>
                          <span className="set-count mono">{s.focal_count}/{s.media_count}</span>
                          {s.available && s.source_changed ? (
                            <span
                              className="chip source-changed"
                              title={`The source folder's focal_points.json changed since it was copied, and this set has its own edits to ${s.source_changed.conflicts.slice(0, 3).join(', ')}${s.source_changed.conflicts.length > 3 ? ` and ${s.source_changed.conflicts.length - 3} more` : ''}. Opening the set takes the source's other changes and keeps your edits.`}
                            >
                              Source changed
                            </span>
                          ) : (
                            <span className={`chip ${s.available ? s.status : 'missing'}`}>
                              {s.available ? statusLabel[s.status] : 'Missing'}
                            </span>
                          )}
                          <IconOpenSet />
                        </button>
                        {s.external ? (
                          <button
                            type="button"
                            className="secondary icon-btn"
                            disabled={busy}
                            title={`Remove ${s.name} from the list (files, exports and focal data are kept)`}
                            aria-label={`Remove ${s.name} from the list (files, exports and focal data are kept)`}
                            onClick={() => removeSet(s.name)}
                          >
                            <IconClose />
                          </button>
                        ) : <span className="icon-btn-spacer" />}
                      </li>
                    )
                  })}
                </ul>

                <div className="btnrow">
                  {inPlace ? (
                    <span className="muted mono in-place-dest" title="Export replaces the files in each set's own folder">
                      <IconInPlace /> Exports replace the files in each set's folder
                    </span>
                  ) : (
                    <span className="muted mono" title="Exports go to <working dir>/<set>_aligned">Exports → {shortPath(workdir)}{pathSep(workdir)}&lt;set&gt;_aligned</span>
                  )}
                  <span className="grow" />
                  <button type="button" disabled={busy || !pending.length} data-tour="work-through" onClick={workThrough} title="Open each set that is not exported yet, one after another">
                    <IconPlayNext /> Work through {pending.length ? `(${pending.length})` : ''}
                  </button>
                </div>
              </div>
            </section>
          )}
        </div>
      </main>

      <footer className="statusbar" aria-live="polite">
        <span className={`status-dot${busy ? ' busy' : error ? ' error' : info ? ' ok' : ''}`} aria-hidden="true" />
        {error
          ? <span className="error" title={error}>{error}</span>
          : info
            ? <span className="ok" title={info}>{info}</span>
            : <span>{busy ? 'Working…' : workdir ? 'Ready' : 'Choose a working directory to start'}</span>}
        <span className="grow" />
        <VideoToolsNote onOpenHelp={onOpenHelp} />
        {workdir && (
          <button type="button" className="secondary icon-btn" title="Refresh the set list" aria-label="Refresh the set list" onClick={refresh}>
            <IconRefresh />
          </button>
        )}
      </footer>

      {dialog === 'import' && (
        <div className="export-overlay" onClick={() => !busy && setDialog(null)}>
          <div className="export-card wide" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Add from URLs">
            <h2>Add from URLs</h2>
            <p className="muted">Each list becomes a new set in the working directory. Files get the extension their contents call for.</p>
            <div className="field-row">
              <span className="rl">Pasted URLs</span>
              <div className="rc">
                <input value={importName} onChange={(e) => setImportName(e.target.value)} placeholder="Set name for pasted URLs" aria-label="Set name for pasted URLs" />
                <span className="unit">{urlCount} URL(s)</span>
              </div>
            </div>
            <textarea
              className="import-urls"
              rows={6}
              aria-label="URLs to download, one per line"
              placeholder={'https://example.com/a.jpg\nhttps://example.com/b.jpg'}
              value={importUrls}
              onChange={(e) => setImportUrls(e.target.value)}
            />
            <div className="field-row">
              <span className="rl">URL list</span>
              <div className="rc">
                <input placeholder="Or a .txt URL list" aria-label="URL list file" value={importFile} onChange={(e) => setImportFile(e.target.value)} />
                <button className="secondary icon-btn" type="button" title="Choose a .txt URL list" aria-label="Choose a .txt URL list" onClick={pickImportFile}>
                  <IconFile />
                </button>
              </div>
            </div>
            <div className="field-row">
              <span className="rl">List folder</span>
              <div className="rc">
                <input placeholder="Or a folder of .txt lists" aria-label="Folder of URL lists" value={importFolder} onChange={(e) => setImportFolder(e.target.value)} />
                <button className="secondary icon-btn" type="button" title="Choose a folder of URL lists" aria-label="Choose a folder of URL lists" onClick={pickImportFolder}>
                  <IconFolder />
                </button>
              </div>
            </div>
            <details className="naming">
              <summary title="Show the naming options: how list files are matched and how new set folders are named">
                <IconChevron className="naming-chevron" />
                <span className="naming-label">Folder naming</span>
                <span className="muted mono naming-example">{importNameExample}</span>
                <span className="naming-cue">Customize</span>
              </summary>
              <p className="muted naming-help">
                Each list file becomes a set. The part of its file name in place of <span className="mono">{'{name}'}</span> names the set folder.
                Use the buttons to add a number or the whole file name.
              </p>
              <div className="field-row import-pattern-row" title="Prefix/suffix around {name} in .txt list filenames">
                <span className="rl">List file</span>
                <div className="rc">
                  <span className="import-pattern-fields">
                    <input value={importPrefix} onChange={(e) => setImportPrefix(e.target.value)} placeholder="image_urls--" aria-label="Filename prefix before the set name" />
                    <span className="import-pattern-var" title="Captured as the set name">{'{name}'}</span>
                    <input value={importSuffix} onChange={(e) => setImportSuffix(e.target.value)} aria-label="Filename suffix after the set name" style={{ minWidth: 72, width: 72 }} />
                    <span className="unit">.txt</span>
                  </span>
                </div>
              </div>
              <div className="field-row import-pattern-row">
                <span className="rl">Set folder</span>
                <div className="rc">
                  <input className="import-folder-template" value={importFolderTemplate} onChange={(e) => setImportFolderTemplate(e.target.value)} placeholder="{name}" aria-label="Set folder name template" style={{ flex: '0 1 200px' }} />
                  <span className="import-token-chips" role="group" aria-label="Insert folder tokens">
                    {FOLDER_TOKENS.map(({ token, tip }) => (
                      <button key={token} type="button" className="secondary import-token-chip" title={`Insert ${token}: ${tip}`} aria-label={`Insert ${token}: ${tip}`} onClick={() => setImportFolderTemplate((cur) => `${cur || ''}${token}`)}>
                        {token}
                      </button>
                    ))}
                  </span>
                </div>
              </div>
              <p className="muted import-pattern-example">Example: {importNameExample}</p>
            </details>
            <div className="import-progress" aria-live="polite">
              <div className="row" style={{ justifyContent: 'space-between' }}>
                <span>{importProgress?.message || 'Downloads appear here'}</span>
                {importProgress?.total > 0 && <span className="unit">{importProgress.done}/{importProgress.total}</span>}
              </div>
              <div className="progress">
                <div style={{ width: `${importProgress?.total ? (100 * (importProgress.done || 0)) / importProgress.total : importProgress ? (busy ? 12 : 100) : 0}%` }} />
              </div>
              <ul className="import-log">
                {importLog.map((line, i) => <li key={`${i}-${line}`}>{line}</li>)}
              </ul>
            </div>
            <div className="btnrow" style={{ justifyContent: 'flex-end' }}>
              <button className="secondary" disabled={busy} onClick={() => setDialog(null)}>Cancel</button>
              <button disabled={busy} onClick={runImport}>
                <IconDownload /> {busy ? 'Downloading…' : 'Download'}
              </button>
            </div>
          </div>
        </div>
      )}

      {dialog === 'phone' && (
        <PhoneAdd
          shortPath={shortPath}
          onClose={() => setDialog(null)}
          onPickZip={() => addFromPhone()}
          onDone={({ payload, info: said, error: problem }) => {
            applyPayload(payload)
            setInfo(said || '')
            setError(problem || '')
            setDialog(null)
          }}
        />
      )}

      {dialog === 'merge' && (
        <div className="export-overlay" onClick={() => !busy && setDialog(null)}>
          <div className="export-card" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Merge sets">
            <h2>Merge sets</h2>
            <p className="muted">Copies the chosen sets into one new set in the working directory. Files are prefixed with their set name; nothing is deleted.</p>
            <ul className="queue" style={{ marginTop: 'var(--space-3)' }}>
              {sets.map((s) => (
                <li key={s.name}>
                  <label title={s.source}>
                    <input
                      type="checkbox"
                      checked={mergePick.includes(s.name)}
                      onChange={() => setMergePick((cur) => cur.includes(s.name) ? cur.filter((x) => x !== s.name) : [...cur, s.name])}
                    />
                    {s.name}
                  </label>
                  <span className={`chip ${s.status}`}>{statusLabel[s.status]}</span>
                </li>
              ))}
            </ul>
            <div className="field-row">
              <span className="rl">New set</span>
              <div className="rc">
                <input value={mergeName} onChange={(e) => setMergeName(e.target.value)} aria-label="Name of the merged set" />
              </div>
            </div>
            {!inPlace && (
              <label className="muted" title="Use each set's aligned exports when it has any, else its original files">
                <input type="checkbox" checked={useAligned} onChange={(e) => setUseAligned(e.target.checked)} /> Use aligned exports where available
              </label>
            )}
            <div className="btnrow" style={{ justifyContent: 'flex-end' }}>
              <button className="secondary" disabled={busy} onClick={() => setDialog(null)}>Cancel</button>
              <button disabled={busy || !mergePick.length || !mergeName.trim()} onClick={doMerge}>
                <IconMerge /> Merge {mergePick.length || ''}
              </button>
            </div>
          </div>
        </div>
      )}

      {dialog === 'fix' && fixPlan && (
        <div className="export-overlay" onClick={() => !busy && setDialog(null)}>
          <div className="export-card" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Fix extensions">
            <h2>Rename {fixPlan.length} file(s)?</h2>
            <p className="muted">
              These files have an extension that does not match their contents. Each is renamed and keeps its
              focal point. {inPlace
                ? 'You work in place, so folders added from elsewhere are renamed too.'
                : 'Folders added from elsewhere are never renamed.'}
            </p>
            <ul className="queue" style={{ marginTop: 'var(--space-3)' }}>
              {fixPlan.map((r) => (
                <li key={`${r.set}/${r.from}`} title={`${r.set}/${r.from}`}>
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {r.set}/{r.from} → {r.to.slice(r.to.lastIndexOf('.'))}
                  </span>
                  <span className="queue-state">{r.format}</span>
                </li>
              ))}
            </ul>
            <div className="btnrow" style={{ justifyContent: 'flex-end' }}>
              <button className="secondary" disabled={busy} onClick={() => setDialog(null)}>Cancel</button>
              <button disabled={busy} onClick={applyFix}>Rename {fixPlan.length}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
