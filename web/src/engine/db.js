// Phone storage (IndexedDB): sets, items (focal data), original files, thumbnails.
// The phone check showed IndexedDB keeps large blobs fine on iOS, and persistent storage
// is granted once the app runs from the Home Screen.

const DB_NAME = 'fpa-phone'
const VERSION = 1
let dbPromise = null

function open() {
  if (dbPromise) return dbPromise
  dbPromise = new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, VERSION)
    req.onupgradeneeded = () => {
      const db = req.result
      if (!db.objectStoreNames.contains('sets')) db.createObjectStore('sets', { keyPath: 'id' })
      if (!db.objectStoreNames.contains('items')) {
        db.createObjectStore('items', { keyPath: 'id' }).createIndex('set_id', 'set_id')
      }
      if (!db.objectStoreNames.contains('files')) db.createObjectStore('files')
      if (!db.objectStoreNames.contains('thumbs')) db.createObjectStore('thumbs')
    }
    req.onsuccess = () => {
      req.result.onclose = () => { dbPromise = null }
      resolve(req.result)
    }
    req.onerror = () => { dbPromise = null; reject(req.error) }
  })
  return dbPromise
}

/** One transaction. iOS can drop the connection while the app is in the background: then once more on a new one. */
async function tx(stores, mode, fn) {
  const db = await open()
  try {
    return await run(db, stores, mode, fn)
  } catch (e) {
    if (e?.name !== 'InvalidStateError' && e?.name !== 'UnknownError') throw e
    dbPromise = null
    return run(await open(), stores, mode, fn)
  }
}

function run(db, stores, mode, fn) {
  return new Promise((resolve, reject) => {
    const t = db.transaction(stores, mode)
    let result
    Promise.resolve(fn(...[].concat(stores).map((s) => t.objectStore(s))))
      .then((r) => { result = r })
      .catch((e) => { try { t.abort() } catch { /* already done */ } reject(e) })
    t.oncomplete = () => resolve(result)
    t.onerror = () => reject(t.error)
    t.onabort = () => reject(t.error || new Error('Storage write was cancelled'))
  })
}

const req = (r) => new Promise((resolve, reject) => { r.onsuccess = () => resolve(r.result); r.onerror = () => reject(r.error) })

export const newId = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`)

export const listSets = () => tx('sets', 'readonly', (s) => req(s.getAll()))
export const getSet = (id) => tx('sets', 'readonly', (s) => req(s.get(id)))
export const putSet = (set) => tx('sets', 'readwrite', (s) => req(s.put(set)))
/** Every item of a set, also the ones taken out of it whose file is still to be deleted (`gone`: when). */
export const listAllItems = (setId) => tx('items', 'readonly', (s) => req(s.index('set_id').getAll(setId)))
export const listItems = async (setId) => (await listAllItems(setId)).filter((it) => !it.gone)
/** A set (or null) and changed items, in one transaction: when the app is closed, both are kept or neither. */
export const putChanges = (set, items) => tx(['sets', 'items'], 'readwrite', (s, i) => {
  const all = [set ? req(s.put(set)) : null, ...items.map((it) => req(i.put(it)))]
  s.transaction.commit?.() // now, not after the answers: a page being closed never gets those
  return Promise.all(all)
})
/** Why a write failed, in words for a message. */
export const whyNotSaved = (e) => (e?.name === 'QuotaExceededError' ? 'there is no space left on this phone' : e?.message || String(e))
/** Where an item's bytes are: its own id, or the item it shares them with (a weave's picks). */
export const fileKey = (item) => (typeof item === 'string' ? item : item.file_id || item.id)
/** The original bytes of an item (or of an id). */
export const getFile = (item) => tx('files', 'readonly', (s) => req(s.get(fileKey(item))))
export const getThumb = (id) => tx('thumbs', 'readonly', (s) => req(s.get(id)))
/** A new thumbnail for an item. One removed while it was being made gets none: nothing would ever delete it. */
export const putThumb = (id, blob) => tx(['items', 'thumbs'], 'readwrite', async (items, thumbs) => {
  if (await req(items.getKey(id)) !== undefined) await req(thumbs.put(blob, id))
})

/** Add one item with its original file and thumbnail in one transaction. */
export const addItem = (item, file, thumb) => tx(['items', 'files', 'thumbs'], 'readwrite', (items, files, thumbs) => Promise.all([
  req(items.put(item)), req(files.put(file, item.id)), req(thumbs.put(thumb, item.id)),
]))

/** An item that shares another item's bytes (file_id): no file of its own. */
export const addItemRef = (item, thumb) => tx(['items', 'thumbs'], 'readwrite', (items, thumbs) => Promise.all([
  req(items.put(item)), thumb ? req(thumbs.put(thumb, item.id)) : null,
]))

/** Delete items with their thumbnails; a file goes only when no other item still uses it. */
export const deleteItems = (ids) => tx(['items', 'files', 'thumbs'], 'readwrite', async (items, files, thumbs) => {
  const gone = new Set(ids)
  const all = await req(items.getAll())
  const used = new Set(all.filter((it) => !gone.has(it.id)).map(fileKey))
  const keys = new Set(all.filter((it) => gone.has(it.id)).map(fileKey))
  for (const id of ids) keys.add(id) // an item already gone may have left its file
  return Promise.all([
    ...ids.flatMap((id) => [req(items.delete(id)), req(thumbs.delete(id))]),
    ...[...keys].filter((k) => !used.has(k)).map((k) => req(files.delete(k))),
  ])
})

export async function deleteSet(id) {
  const items = await listAllItems(id)
  await deleteItems(items.map((it) => it.id))
  await tx('sets', 'readwrite', (s) => req(s.delete(id)))
}

/** Ask the browser to keep this app's data (granted on iOS once it runs from the Home Screen). */
export async function persistStorage() {
  try {
    if (!navigator.storage?.persist) return false
    return (await navigator.storage.persisted()) || (await navigator.storage.persist())
  } catch {
    return false
  }
}
