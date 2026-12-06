import { useEffect, useMemo, useRef, useState } from 'react'
import { api, pickFile, pickFolder, readSse } from './api.js'
import { SIZE_RATIOS, matchRatio, sizeLabel } from './presets.js'
import {
  IconDownload,
  IconFile,
  IconFixExt,
  IconFolder,
  IconHelp,
  IconMerge,
  IconMoon,
  IconMove,
  IconRefresh,
  IconSun,
} from './icons.jsx'

function SizePresets({ width, height, onChange }) {
  const ratioId = matchRatio(width, height)
  const activeRatio = SIZE_RATIOS.find((r) => r.id === ratioId) || SIZE_RATIOS[0]
  const matchedSize = activeRatio.sizes.find(([w, h]) => w === Number(width) && h === Number(height))

  return (
    <div className="size-presets">
      <div className="row wrap">
        {SIZE_RATIOS.map((r) => (
          <button
            key={r.id}
            type="button"
            className={ratioId === r.id ? '' : 'secondary'}
            onClick={() => {
              const [w, h] = r.sizes[Math.min(1, r.sizes.length - 1)]
              onChange(w, h)
            }}
          >
            {r.label}
          </button>
        ))}
      </div>
      <div className="row wrap" style={{ marginTop: 8 }}>
        {(SIZE_RATIOS.find((r) => r.id === ratioId) || activeRatio).sizes.map(([w, h]) => (
          <button
            key={`${w}x${h}`}
            type="button"
            className={matchedSize && w === Number(width) && h === Number(height) ? '' : 'secondary'}
            onClick={() => onChange(w, h)}
          >
            {sizeLabel([w, h])}
          </button>
        ))}
      </div>
    </div>
  )
}

export default function Opener({ onStart, onBatchSession, theme = 'dark', onToggleTheme, onOpenHelp }) {
  const [mode, setMode] = useState('single')
  const [input, setInput] = useState('')
  const [output, setOutput] = useState('')
  const [width, setWidth] = useState(2560)
  const [height, setHeight] = useState(1440)
  const [batchRoot, setBatchRoot] = useState('')
  const [queue, setQueue] = useState([])
  const [selected, setSelected] = useState([])
  const [mergeName, setMergeName] = useState('merged')
  const [deleteSources, setDeleteSources] = useState(false)
  const [useAligned, setUseAligned] = useState(true)
  const [error, setError] = useState('')
  const [info, setInfo] = useState('')
  const [busy, setBusy] = useState(false)
  const [importDest, setImportDest] = useState('')
  const [importName, setImportName] = useState('imported')
  const [importPrefix, setImportPrefix] = useState('image_urls--')
  const [importSuffix, setImportSuffix] = useState('')
  const [importFolderTemplate, setImportFolderTemplate] = useState('{name}')
  const [importUrls, setImportUrls] = useState('')
  const [importFile, setImportFile] = useState('')
  const [importFolder, setImportFolder] = useState('')
  const [importProgress, setImportProgress] = useState(null)
  const [importLog, setImportLog] = useState([])
  const [fixPlan, setFixPlan] = useState(null)
  const dropRef = useRef(null)
  const loadedRoot = useRef('')

  const urlCount = useMemo(
    () => importUrls.split(/\n/).map((l) => l.trim()).filter((l) => /^https?:\/\//i.test(l)).length,
    [importUrls],
  )

  const importNamePattern = useMemo(
    () => `${importPrefix}{name}${importSuffix}`,
    [importPrefix, importSuffix],
  )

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

  const FOLDER_TOKENS = [
    { token: '{name}', tip: 'Name captured from the list filename' },
    { token: '{n}', tip: '1-based index among lists (1, 2, 3…)' },
    { token: '{nn}', tip: 'Zero-padded index (01, 02, 03…)' },
    { token: '{stem}', tip: 'Full list filename without .txt' },
  ]

  function insertFolderToken(token) {
    setImportFolderTemplate((cur) => `${cur || ''}${token}`)
  }

  useEffect(() => {
    api.prefs().then((p) => {
      setInput(p.last_input_dir || '')
      setOutput(p.last_output_dir || '')
      setWidth(p.target_width || 2560)
      setHeight(p.target_height || 1440)
      const nextMode = p.mode || 'single'
      setMode(nextMode === 'import' ? 'import' : nextMode)
      const root = p.last_batch_root_dir || ''
      setBatchRoot(root)
      setImportDest(root || '')
      const pat = (p.import_name_pattern || 'image_urls--{name}').trim() || 'image_urls--{name}'
      const token = '{name}'
      const idx = pat.indexOf(token)
      if (idx >= 0) {
        setImportPrefix(pat.slice(0, idx))
        setImportSuffix(pat.slice(idx + token.length))
      } else {
        setImportPrefix(pat)
        setImportSuffix('')
      }
      setImportFolderTemplate(
        (p.import_folder_template || '{name}').trim() || '{name}',
      )
      if (nextMode === 'batch' && root) loadBatch(root)
    }).catch(() => {})
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function browse(setter, title, { after } = {}) {
    setError('')
    try {
      const path = await pickFolder(title)
      if (!path) return
      setter(path)
      if (after) after(path)
    } catch (e) {
      setError(e.message || 'Folder picker failed')
    }
  }

  function onPickInput(path) {
    setInput(path)
    setOutput((cur) => {
      if (cur) return cur
      const parts = path.replace(/\/$/, '').split('/')
      const name = parts.pop() || 'images'
      const parent = parts.join('/') || '/'
      return `${parent}/${name}_aligned`
    })
  }

  function applySize(w, h) {
    setWidth(w)
    setHeight(h)
    api.savePrefs({ target_width: w, target_height: h }).catch(() => {})
  }

  async function startSingle() {
    setError('')
    setInfo('')
    setBusy(true)
    try {
      const session = await api.openSession({
        input_folder: input,
        output_folder: output || undefined,
        target_width: Number(width),
        target_height: Number(height),
      })
      await api.savePrefs({ mode: 'single' })
      onStart(session, { mode: 'single' })
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function loadBatch(root = batchRoot) {
    if (!root) {
      setError('Choose a batch root folder first')
      return
    }
    setError('')
    setInfo('')
    setBusy(true)
    try {
      const data = await api.openBatch(root)
      const next = data.queue || []
      setQueue(next)
      setSelected([])
      loadedRoot.current = root
      if (!next.length) setInfo('No image-bearing folders found in this root')
    } catch (e) {
      setError(e.message)
      setQueue([])
    } finally {
      setBusy(false)
    }
  }

  async function startBatch() {
    setError('')
    setInfo('')
    setBusy(true)
    try {
      await api.savePrefs({
        mode: 'batch',
        target_width: Number(width),
        target_height: Number(height),
      })
      if (!queue.length) await loadBatch()
      const nxt = await api.batchNext()
      if (nxt.done) {
        setError('No pending folders in this batch')
        return
      }
      onBatchSession(nxt.session, nxt.folder)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function doMerge() {
    if (selected.length < 1) return
    const sources = selected
    const parent = sources[0].replace(/\/[^/]+$/, '')
    const dest = `${parent}/${mergeName.trim() || 'merged'}`
    setBusy(true)
    setError('')
    setInfo('')
    try {
      const report = await api.merge({
        sources,
        dest,
        use_aligned: useAligned,
        delete_sources: deleteSources,
      })
      setInfo(`Merged ${report.merged_count} files → ${report.dest}`)
      await loadBatch()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function doMove() {
    setBusy(true)
    setError('')
    setInfo('')
    try {
      const report = await api.moveAligned(batchRoot)
      const n = Array.isArray(report.moved) ? report.moved.length : 0
      setInfo(n ? `Moved ${n} aligned folder(s) → ${report.dest}` : 'No aligned output folders found to move')
      await loadBatch()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function runImport() {
    setError('')
    setInfo('')
    setImportProgress(null)
    setImportLog([])
    if (!importDest) {
      setError('Choose a download destination folder')
      return
    }
    const body = {
      dest: importDest,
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
      setError('Paste URLs, pick a .txt file, or pick a folder of .txt files')
      return
    }
    setBusy(true)
    setImportProgress({ phase: 'start', message: 'Starting download…', done: 0, total: 0 })
    try {
      await api.savePrefs({
        import_name_pattern: importNamePattern,
        import_folder_template: importFolderTemplate.trim() || '{name}',
      }).catch(() => {})
      const res = await api.importDownload(body)
      const report = await readSse(res, (ev) => {
        if (ev.phase === 'start') {
          setImportProgress({ phase: 'start', message: `Downloading → ${ev.dest}`, done: 0, total: 0 })
          setImportLog((log) => [...log, `Start → ${ev.dest}`].slice(-12))
        } else if (ev.phase === 'download') {
          setImportProgress({
            phase: 'download',
            folder: ev.folder,
            done: ev.done,
            total: ev.total,
            label: ev.label,
            message: `${ev.folder}: ${ev.done}/${ev.total}`,
          })
          if (ev.label) {
            setImportLog((log) => {
              const line = ev.label.startsWith('failed:')
                ? `Failed ${ev.folder}: ${ev.label.slice(7)}`
                : `${ev.folder}/${ev.label} (${ev.done}/${ev.total})`
              if (log[log.length - 1] === line) return log
              return [...log, line].slice(-12)
            })
          }
        }
      })
      if (!report || report.phase === 'error' || report.error) {
        throw new Error(report?.error || 'Import failed')
      }
      setImportProgress({
        phase: 'complete',
        message: `Done · ${report.total_downloaded}/${report.total_urls}`,
        done: report.total_downloaded,
        total: report.total_urls,
      })
      setInfo(
        `Downloaded ${report.total_downloaded}/${report.total_urls}`
        + (report.total_failed ? ` (${report.total_failed} failed)` : '')
        + ` → ${report.root}`,
      )
      setBatchRoot(report.root)
      setMode('batch')
      await api.savePrefs({ mode: 'batch', last_batch_root_dir: report.root })
      await loadBatch(report.root)
    } catch (e) {
      setError(e.message)
      setImportProgress(null)
    } finally {
      setBusy(false)
    }
  }

  function toggleSelected(path) {
    setSelected((cur) => cur.includes(path) ? cur.filter((x) => x !== path) : [...cur, path])
  }

  function onDrop(ev) {
    ev.preventDefault()
    const f = ev.dataTransfer.files?.[0]
    if (f?.path) {
      const dir = f.path.replace(/\/[^/]+$/, '')
      if (mode === 'batch') {
        setBatchRoot(dir)
        loadBatch(dir)
      } else if (mode === 'import') {
        setImportDest(dir)
      } else {
        onPickInput(dir)
      }
    }
  }

  async function previewFixExtensions(folder, tree) {
    if (!folder) return
    setError('')
    setInfo('')
    setBusy(true)
    try {
      const report = await api.fixExtensions({ folder, tree, dry_run: true })
      const items = tree
        ? (report.folders || []).flatMap((f) => (f.renamed || []).map((r) => ({ ...r, folder: f.folder })))
        : (report.renamed || []).map((r) => ({ ...r, folder: report.folder }))
      // A folder whose montage.json cannot be read is skipped (its tags would be orphaned).
      const problems = tree
        ? (report.folders || []).filter((f) => f.error).map((f) => f.error)
        : (report.error ? [report.error] : [])
      if (problems.length) setError(problems.join(' · '))
      if (!items.length) {
        if (!problems.length) setInfo('Every image extension already matches its contents')
        return
      }
      setFixPlan({ folder, tree, items })
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function applyFixExtensions() {
    if (!fixPlan) return
    setBusy(true)
    setError('')
    try {
      const report = await api.fixExtensions({ folder: fixPlan.folder, tree: fixPlan.tree })
      const n = fixPlan.tree ? report.renamed : (report.renamed || []).length
      setInfo(`Renamed ${n} file(s) to match their contents; focal points and tags kept`)
      const sidecarErrors = fixPlan.tree
        ? (report.folders || []).map((f) => f.sidecar_error || f.error).filter(Boolean)
        : [report.sidecar_error || report.error].filter(Boolean)
      if (sidecarErrors.length) setError(sidecarErrors.join(' · '))
      setFixPlan(null)
      if (fixPlan.tree) await loadBatch()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  const folderName = (path) => String(path || '').replace(/\/$/, '').split('/').pop()

  return (
    <div className="screen opener" ref={dropRef} onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
      <header className="topbar opener-header">
        <div className="opener-title">
          <h1>Focal Point Aligner</h1>
          <span className="muted">Click a focal point per photo or clip; export aligned frames.</span>
        </div>
        <div className="tabs" role="tablist" aria-label="Mode">
          <button role="tab" aria-selected={mode === 'single'} title="Align one folder" onClick={() => setMode('single')}>Single</button>
          <button role="tab" aria-selected={mode === 'batch'} title="Align each subfolder of a root, one after another" onClick={() => setMode('batch')}>Batch</button>
          <button role="tab" aria-selected={mode === 'import'} title="Download URL lists into folders, then Batch" onClick={() => setMode('import')}>Import</button>
        </div>
        <div className="opener-header-actions">
          <button type="button" className="secondary icon-btn" title="Help" aria-label="Help" onClick={() => onOpenHelp?.('README.md')}>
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
          <section className="panel">
            <div className="panel-head">Target size</div>
            <div className="panel-body">
              <div className="field-row">
                <span className="rl">Width × height</span>
                <div className="rc">
                  <input type="number" aria-label="Width" title="Width (px)" value={width} onChange={(e) => setWidth(e.target.value)} />
                  <span className="unit">×</span>
                  <input type="number" aria-label="Height" title="Height (px)" value={height} onChange={(e) => setHeight(e.target.value)} />
                  <span className="unit">px</span>
                </div>
              </div>
              <div className="field-row">
                <span className="rl">Presets</span>
                <div className="rc"><SizePresets width={width} height={height} onChange={applySize} /></div>
              </div>
            </div>
          </section>

          {mode === 'single' && (
            <section className="panel">
              <div className="panel-head">Folders</div>
              <div className="panel-body">
                <div className="field-row">
                  <span className="rl">Input</span>
                  <div className="rc">
                    <input placeholder="Folder of photos and clips" aria-label="Input folder" value={input} onChange={(e) => setInput(e.target.value)} />
                    <button className="secondary icon-btn" type="button" title="Choose input folder" aria-label="Choose input folder" onClick={() => browse(onPickInput, 'Select input folder')}>
                      <IconFolder />
                    </button>
                  </div>
                </div>
                <div className="field-row">
                  <span className="rl">Output</span>
                  <div className="rc">
                    <input placeholder="Optional; defaults to <input>_aligned" aria-label="Output folder" value={output} onChange={(e) => setOutput(e.target.value)} />
                    <button className="secondary icon-btn" type="button" title="Choose output folder" aria-label="Choose output folder" onClick={() => browse(setOutput, 'Select output folder')}>
                      <IconFolder />
                    </button>
                  </div>
                </div>
                <div className="btnrow">
                  <button
                    className="secondary"
                    type="button"
                    disabled={busy || !input}
                    title="Rename images whose extension does not match their contents (e.g. JPEG saved as .webp). Focal points are kept."
                    onClick={() => previewFixExtensions(input, false)}
                  >
                    <IconFixExt /> Fix extensions
                  </button>
                  <span className="grow" />
                  <button disabled={busy || !input} onClick={startSingle} title="Open this folder in the Aligner">Start</button>
                </div>
              </div>
            </section>
          )}

          {mode === 'batch' && (
            <section className="panel">
              <div className="panel-head">
                <span className="grow">Batch root</span>
                <span>{queue.length ? `${queue.filter((q) => !q.done).length} pending · ${queue.length} folders` : ''}</span>
              </div>
              <div className="panel-body">
                <div className="field-row">
                  <span className="rl">Root</span>
                  <div className="rc">
                    <input placeholder="Folder whose subfolders hold media" aria-label="Batch root folder" value={batchRoot} onChange={(e) => setBatchRoot(e.target.value)} />
                    <button
                      className="secondary icon-btn"
                      type="button"
                      title="Choose batch root folder"
                      aria-label="Choose batch root folder"
                      onClick={() => browse(setBatchRoot, 'Select batch root folder', { after: (path) => loadBatch(path) })}
                    >
                      <IconFolder />
                    </button>
                    <button className="secondary icon-btn" type="button" title="Refresh folder list" aria-label="Refresh folder list" disabled={busy || !batchRoot} onClick={() => loadBatch()}>
                      <IconRefresh />
                    </button>
                  </div>
                </div>
                <ul className="queue">
                  {queue.length === 0 && <li className="queue-empty">No folders loaded</li>}
                  {queue.map((item) => (
                    <li key={item.path}>
                      <label title={item.path}>
                        <input
                          type="checkbox"
                          checked={selected.includes(item.path)}
                          onChange={() => toggleSelected(item.path)}
                        />
                        {item.name}
                      </label>
                      <span className={`queue-state${item.done ? ' done' : ''}`}>{item.done ? 'done' : 'pending'}</span>
                    </li>
                  ))}
                </ul>
                <div className="field-row">
                  <span className="rl">Merge into</span>
                  <div className="rc">
                    <input value={mergeName} onChange={(e) => setMergeName(e.target.value)} placeholder="Merged folder name" aria-label="Merged folder name" />
                    <label className="muted" title="Merge the *_aligned exports instead of the sources"><input type="checkbox" checked={useAligned} onChange={(e) => setUseAligned(e.target.checked)} /> Use aligned</label>
                    <label className="muted" title="Delete the source folders after a successful merge"><input type="checkbox" checked={deleteSources} onChange={(e) => setDeleteSources(e.target.checked)} /> Delete sources</label>
                  </div>
                </div>
                <div className="btnrow">
                  <button className="secondary" type="button" disabled={busy || selected.length < 1} onClick={doMerge} title="Merge the ticked folders (files are prefixed with their folder name)">
                    <IconMerge /> Merge selected
                  </button>
                  <button className="secondary" type="button" disabled={busy || !batchRoot} onClick={doMove} title="Move every <name>_aligned folder into <root>_aligned">
                    <IconMove /> Move aligned
                  </button>
                  <button
                    className="secondary"
                    type="button"
                    disabled={busy || !batchRoot}
                    title="Rename images whose extension does not match their contents, in every subfolder. Focal points are kept."
                    onClick={() => previewFixExtensions(batchRoot, true)}
                  >
                    <IconFixExt /> Fix extensions
                  </button>
                  <span className="grow" />
                  <button disabled={busy || !batchRoot} onClick={startBatch} title="Open the next pending folder">Start batch</button>
                </div>
              </div>
            </section>
          )}

          {mode === 'import' && (
            <section className="panel">
              <div className="panel-head">Import URL lists</div>
              <div className="panel-body">
                <p className="panel-note">Paste URLs, pick a URL list <code>.txt</code>, or a folder of lists. Each list becomes a folder named from the pattern below; then Batch opens. Files get the extension their contents call for.</p>
                <div className="field-row">
                  <span className="rl">Destination</span>
                  <div className="rc">
                    <input placeholder="Download destination" aria-label="Download destination" value={importDest} onChange={(e) => setImportDest(e.target.value)} />
                    <button className="secondary icon-btn" type="button" title="Choose download destination" aria-label="Choose download destination" onClick={() => browse(setImportDest, 'Select download destination')}>
                      <IconFolder />
                    </button>
                  </div>
                </div>
                <div className="field-row import-pattern-row" title="Prefix/suffix around {name} in .txt list filenames">
                  <span className="rl">List naming</span>
                  <div className="rc">
                    <span className="import-pattern-fields">
                      <input
                        value={importPrefix}
                        onChange={(e) => setImportPrefix(e.target.value)}
                        placeholder="image_urls--"
                        aria-label="Filename prefix before folder name"
                      />
                      <span className="import-pattern-var" title="Captured as the download folder name">{'{name}'}</span>
                      <input
                        value={importSuffix}
                        onChange={(e) => setImportSuffix(e.target.value)}
                        placeholder=""
                        aria-label="Filename suffix after folder name"
                        style={{ minWidth: 72, width: 72 }}
                      />
                      <span className="unit">.txt</span>
                    </span>
                    <span className="muted import-pattern-example">{importNameExample}</span>
                  </div>
                </div>
                <div className="field-row import-pattern-row">
                  <span className="rl">Folder name</span>
                  <div className="rc">
                    <input
                      className="import-folder-template"
                      value={importFolderTemplate}
                      onChange={(e) => setImportFolderTemplate(e.target.value)}
                      placeholder="{name}"
                      aria-label="Download folder name template"
                      style={{ flex: '0 1 200px' }}
                    />
                    <span className="import-token-chips" role="group" aria-label="Insert folder tokens">
                      {FOLDER_TOKENS.map(({ token, tip }) => (
                        <button
                          key={token}
                          type="button"
                          className="secondary import-token-chip"
                          title={`Insert ${token}: ${tip}`}
                          aria-label={`Insert ${token}: ${tip}`}
                          onClick={() => insertFolderToken(token)}
                        >
                          {token}
                        </button>
                      ))}
                    </span>
                  </div>
                </div>
                <div className="field-row">
                  <span className="rl">Pasted URLs</span>
                  <div className="rc">
                    <input value={importName} onChange={(e) => setImportName(e.target.value)} placeholder="Folder name for pasted URLs" aria-label="Folder name for pasted URLs" />
                    <span className="unit">{urlCount} URL(s)</span>
                  </div>
                </div>
                <textarea
                  className="import-urls"
                  rows={6}
                  aria-label="URLs to download, one per line"
                  placeholder={"https://example.com/a.jpg\nhttps://example.com/b.jpg"}
                  value={importUrls}
                  onChange={(e) => setImportUrls(e.target.value)}
                />
                <div className="field-row">
                  <span className="rl">URL list</span>
                  <div className="rc">
                    <input placeholder="Or a .txt URL list" aria-label="URL list file" value={importFile} onChange={(e) => setImportFile(e.target.value)} />
                    <button
                      className="secondary icon-btn"
                      type="button"
                      title="Choose a .txt URL list"
                      aria-label="Choose a .txt URL list"
                      onClick={async () => {
                        try {
                          const path = await pickFile('Select URL list', ['txt', 'text'])
                          if (path) setImportFile(path)
                        } catch (e) {
                          setError(e.message)
                        }
                      }}
                    >
                      <IconFile />
                    </button>
                  </div>
                </div>
                <div className="field-row">
                  <span className="rl">List folder</span>
                  <div className="rc">
                    <input placeholder="Or a folder of .txt lists" aria-label="Folder of URL lists" value={importFolder} onChange={(e) => setImportFolder(e.target.value)} />
                    <button className="secondary icon-btn" type="button" title="Choose a folder of URL lists" aria-label="Choose a folder of URL lists" onClick={() => browse(setImportFolder, 'Select folder of URL lists')}>
                      <IconFolder />
                    </button>
                  </div>
                </div>
                <div className="btnrow">
                  <span className="grow" />
                  <button disabled={busy || !importDest} onClick={runImport} title="Download, then open the folders as a batch">
                    <IconDownload /> {busy ? 'Downloading…' : 'Download → Batch'}
                  </button>
                </div>
                <div className="import-progress" aria-live="polite">
                  <div className="row" style={{ justifyContent: 'space-between' }}>
                    <span>{importProgress?.message || 'Downloads appear here'}</span>
                    {importProgress?.total > 0 && (
                      <span className="unit">{importProgress.done}/{importProgress.total}</span>
                    )}
                  </div>
                  <div className="progress">
                    <div
                      style={{
                        width: `${importProgress?.total
                          ? (100 * (importProgress.done || 0)) / importProgress.total
                          : importProgress ? (busy ? 12 : 100) : 0}%`,
                      }}
                    />
                  </div>
                  <ul className="import-log">
                    {importLog.map((line, i) => (
                      <li key={`${i}-${line}`}>{line}</li>
                    ))}
                  </ul>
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
            : <span>{busy ? 'Working…' : 'Ready. Drop a folder anywhere to use it.'}</span>}
      </footer>

      {fixPlan && (
        <div className="export-overlay" onClick={() => !busy && setFixPlan(null)}>
          <div className="export-card" onClick={(e) => e.stopPropagation()}>
            <h2>Rename {fixPlan.items.length} file(s)?</h2>
            <p className="muted">
              These extensions do not match the file contents. Each file is renamed and its entry in
              {' '}<code>focal_points.json</code> (and Montage's <code>montage.json</code>) moves with it, so
              {' '}focal points and tags are kept.
            </p>
            <ul className="queue" style={{ marginTop: 'var(--space-3)' }}>
              {fixPlan.items.map((r) => (
                <li key={`${r.folder}/${r.from}`} title={`${r.folder}/${r.from}`}>
                  <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {fixPlan.tree ? `${folderName(r.folder)}/` : ''}{r.from} → {r.to.slice(r.to.lastIndexOf('.'))}
                  </span>
                  <span className="queue-state">{r.format}</span>
                </li>
              ))}
            </ul>
            <div className="btnrow" style={{ justifyContent: 'flex-end' }}>
              <button className="secondary" disabled={busy} onClick={() => setFixPlan(null)}>Cancel</button>
              <button disabled={busy} onClick={applyFixExtensions}>Rename {fixPlan.items.length}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
