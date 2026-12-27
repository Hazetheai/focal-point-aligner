// The phone app, driven in a browser on a small touch screen: node phone.mjs <scenario> <web url> <media folder>
import assert from 'node:assert/strict'
import { join } from 'node:path'
import { main, openBrowser, sleep } from './driver.mjs'

const [, , , WEB, MEDIA] = process.argv

// window.__full = true: every write to the app's storage fails, as on a phone with no space left.
const STORAGE = `(() => {
  const put = IDBObjectStore.prototype.put
  IDBObjectStore.prototype.put = function (...a) {
    if (window.__full) throw new DOMException('The quota has been exceeded.', 'QuotaExceededError')
    return put.apply(this, a)
  }
  const open = indexedDB.open.bind(indexedDB)
  indexedDB.open = (...a) => { const r = open(...a); r.addEventListener('success', () => { window.__db = r.result }); return r }
})()`

const byLabel = (label) => `[aria-label^="${label}"]`

async function setup() {
  const p = await openBrowser({ width: 390, height: 844, mobile: true })
  await p.cmd('Page.addScriptToEvaluateOnNewDocument', { source: STORAGE })
  await p.go(`${WEB}/phone.html`)
  await p.has('.bottombar input[type=file]')
  /** Pick files in the page's hidden file input. */
  const choose = async (...names) => {
    const { root } = await p.cmd('DOM.getDocument', {})
    const { nodeId } = await p.cmd('DOM.querySelector', { nodeId: root.nodeId, selector: 'input[type=file]' })
    await p.cmd('DOM.setFileInputFiles', { nodeId, files: names.map((n) => join(MEDIA, n)) })
  }
  const newSet = async (...names) => {
    await choose(...names)
    await p.has('.tabbar', 20000)
    await p.until('!document.querySelector(".progress-scrim")', 'the import')
    await sleep(500)
  }
  const tab = async (label) => { await p.clickText('.tabbar button', label); await sleep(300) }
  /** What the app keeps in storage: { sets, items }. */
  const stored = () => p.js(`(async () => {
    const all = (s) => new Promise((ok, no) => { const r = window.__db.transaction(s).objectStore(s).getAll(); r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error) })
    return { sets: await all('sets'), items: await all('items') }
  })()`)
  const order = async () => {
    const { sets, items } = await stored()
    return sets[0].order.map((id) => items.find((it) => it.id === id)?.name)
  }
  const reload = async () => { await p.go(`${WEB}/phone.html`); await p.has('.tabbar, .set-list'); await sleep(500) }
  const undo = async () => { await p.has('.toast-action'); await p.click('.toast-action'); await sleep(600) }
  return { p, choose, newSet, tab, stored, order, reload, undo }
}

const scenarios = {
  // ---- storage full
  async full_edit({ p, newSet, stored }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.js('window.__full = true')
    await p.mouse('.stage', [0.4, 0.45])
    await p.until(`/not saved|no space|storage/i.test(document.querySelector('.toast')?.textContent || '')`, 'a message that the change is not saved', 4000)
    await p.js('window.__full = false')
    await p.click(byLabel('Next photo'))
    await sleep(800)
    assert.ok((await stored()).items.find((it) => it.name === 'p1.jpg').focal_x, 'the focal point was never saved, also once there was space again')
  },
  async full_new_set({ p, choose }) {
    await p.js('window.__full = true')
    await choose('p1.jpg')
    await p.has('.toast', 5000)
    assert.ok(!await p.js('!!document.querySelector(".progress-scrim")'), 'the app stays behind the progress box')
  },
  async new_set_bad_file({ p, choose }) {
    await choose('p1.jpg', 'broken.jpg')
    await p.has('.tabbar', 8000)
    await p.until(`/could not be added/.test(document.querySelector('.toast')?.textContent || '')`, 'a message about the picture left out', 3000)
  },
  async new_set_only_bad_files({ p, choose, stored }) {
    await choose('broken.jpg')
    await p.until(`/could not be added/.test(document.querySelector('.toast')?.textContent || '')`, 'a message about the picture left out', 5000)
    await sleep(500)
    assert.equal((await stored()).sets.length, 0, 'an empty set was left behind')
  },
  async full_leave({ p, newSet }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.js('window.__full = true')
    await p.mouse('.stage', [0.4, 0.45])
    await p.click(byLabel('All sets'))
    await p.until(`/not saved/i.test(document.querySelector('.toast')?.textContent || '')`, 'a message that the change is not saved', 4000)
    assert.ok(await p.js('!!document.querySelector(".tabbar")'), 'the set closed with the change lost')
    await p.click(byLabel('All sets'))
    await p.has('.set-list', 3000)
  },
  async full_copy({ p, newSet }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.click(byLabel('All sets'))
    await p.has('.set-card')
    await p.click('.set-card > .btn')
    await p.js('window.__full = true')
    await p.click(byLabel('Copy the set'))
    await p.has('.toast', 5000)
    assert.ok(!await p.js('!!document.querySelector(".progress-scrim")'), 'the app stays behind the progress box')
  },
  async full_rename({ p, newSet }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.click(byLabel('All sets'))
    await p.has('.set-card')
    await p.click('.set-card > .btn')
    await p.js('window.__full = true')
    await p.click(byLabel('Archive: move it'))
    await p.has('.toast', 5000)
  },
  /** iOS can drop the storage connection while the app is in the background. */
  async storage_dropped({ p, newSet, stored }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.js('window.__db.close()')
    await p.mouse('.stage', [0.4, 0.45])
    await sleep(800)
    assert.ok((await stored()).items.find((it) => it.name === 'p1.jpg').focal_x, 'nothing was saved after the connection dropped')
  },

  // ---- closed in the middle, Undo
  async close_after_edit({ p, newSet, stored, reload }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.mouse('.stage', [0.4, 0.45])
    await reload()
    assert.ok((await stored()).items.find((it) => it.name === 'p1.jpg').focal_x)
  },
  async edit_remove_undo({ p, newSet, stored, undo }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.mouse('.stage', [0.4, 0.45])
    await p.click(byLabel('Remove this photo'))
    await sleep(700)
    await undo()
    assert.ok((await stored()).items.find((it) => it.name === 'p1.jpg').focal_x, 'the focal point set just before removing the photo was lost')
  },
  async remove_add_undo({ p, newSet, choose, tab, order, undo }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.click(byLabel('Remove this photo'))
    await choose('p3.jpg')
    // The import's own message replaces Undo, so change the order instead when it does.
    await sleep(100)
    if (await p.js('!!document.querySelector(".toast-action")')) await undo()
    await sleep(1500)
    assert.ok((await order()).includes('p3.jpg'))
  },
  async remove_sort_undo({ p, newSet, tab, order, undo, stored }) {
    await newSet('p1.jpg', 'p2.jpg', 'p3.jpg', 'p4.jpg')
    await p.click(byLabel('Remove this photo'))
    await tab('Arrange')
    await p.click(byLabel('Reverse the order'))
    await sleep(200)
    await undo()
    assert.deepEqual((await order()).filter((n) => n !== 'p1.jpg'), ['p4.jpg', 'p3.jpg', 'p2.jpg'], 'Undo also undid the new order')
    assert.ok((await order()).includes('p1.jpg'))
  },
  async remove_close({ p, newSet, reload, order }) {
    await newSet('p1.jpg', 'p2.jpg', 'p3.jpg')
    await p.click(byLabel('Remove this photo'))
    await sleep(700)
    await reload()
    await p.has('.tabbar')
    await sleep(600)
    assert.equal(await p.js('document.querySelectorAll(".film").length'), 2, 'the removed photo came back')
  },

  /** Closed while importing: the pictures are stored, the set does not list them yet. */
  async import_interrupted({ p, newSet, reload, tab, order }) {
    await newSet('p1.jpg', 'p2.jpg', 'p3.jpg', 'p4.jpg')
    await p.js(`new Promise((ok) => { const s = window.__db.transaction('sets', 'readwrite').objectStore('sets'); s.getAll().onsuccess = (e) => { const x = e.target.result[0]; s.put({ ...x, order: [], arrangements: { original: [] }, current_id: null }).onsuccess = () => ok(1) } })`)
    await reload()
    await p.click(byLabel('Next photo'))
    await sleep(700)
    assert.deepEqual(await order(), ['p1.jpg', 'p2.jpg', 'p3.jpg', 'p4.jpg'])
  },
  async stills_undo({ p, newSet, tab, order, undo, stored }) {
    await newSet('p1.jpg', 'c1.mp4', 'p2.jpg')
    await p.click(byLabel('Next photo'))
    await p.has(byLabel('More for this clip'))
    const make = async () => {
      await p.click(byLabel('More for this clip'))
      await p.clickText('button', 'Replace with stills')
      await p.has('.toast-action', 15000)
      await sleep(600)
      assert.ok(!(await order()).includes('c1.mp4'))
    }
    await make()
    await undo()
    assert.deepEqual(await order(), ['p1.jpg', 'c1.mp4', 'p2.jpg'])
    assert.equal((await stored()).items.length, 3)
    await p.has(byLabel('More for this clip'))
    await make()
    await tab('Arrange')
    await p.click(byLabel('Reverse the order'))
    await undo()
    assert.deepEqual((await order()).filter((n) => n !== 'c1.mp4'), ['p2.jpg', 'p1.jpg'], 'Undo also undid the new order')
    assert.equal((await order()).length, 3)
  },

  /** A set kept by the first version: fewer fields than now. */
  async old_set({ p, newSet, reload, tab, stored }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.js(`new Promise((ok) => { const s = window.__db.transaction('sets', 'readwrite').objectStore('sets'); s.getAll().onsuccess = (e) => { const { id, name, order } = e.target.result[0]; s.put({ id, name, order, target_width: 1920, target_height: 1080, arrangements: { original: order }, arrangement_active: 'original' }).onsuccess = () => ok(1) } })`)
    await reload()
    for (const t of ['Preview', 'Arrange']) await tab(t)
    await p.click(byLabel('Reverse the order'))
    await p.click(byLabel('Sort by colour'))
    await sleep(1200)
    await p.click(byLabel('Save, collage'))
    await p.has('.sheet')
    assert.equal(p.errors.length, 0, JSON.stringify(p.errors))
    assert.deepEqual(Object.keys((await stored()).sets[0].arrangements).sort(), ['1', '2', 'original'])
  },

  // ---- Weave, Save
  async weave_made({ p, newSet, tab, reload, stored }) {
    await newSet('c1.mp4', 'p1.jpg')
    await p.cmd('Emulation.setDeviceMetricsOverride', { width: 844, height: 390, deviceScaleFactor: 1, mobile: true })
    await tab('Arrange')
    await p.click(byLabel('Weave'))
    for (let i = 0; i < 2; i += 1) {
      await p.has(byLabel('Take the frame'), 8000)
      await sleep(500)
      await p.click(byLabel('Take the frame'))
    }
    await sleep(600)
    await p.go(`${WEB}/phone.html`)
    await p.until('document.querySelectorAll(".wv-rtile").length === 2', 'the picks after a reload', 8000)
    await sleep(500)
    await p.click(byLabel('Done'))
    await p.has('.tabbar', 15000)
    await sleep(600)
    await reload()
    const { sets, items } = await stored()
    const weave = sets.find((s) => s.weave)
    assert.equal(weave.order.length, 2)
    assert.ok(weave.order.every((id) => items.some((it) => it.id === id)))
    assert.equal(p.errors.length, 0, JSON.stringify(p.errors))
  },
  async save_and_send({ p, newSet }) {
    await newSet('p1.jpg', 'c1.mp4', 'p2.jpg')
    await p.js('navigator.canShare = () => true; window.__shared = []; navigator.share = async ({ files }) => { for (const f of files) window.__shared.push([f.name.split(".").pop(), f.size > 1000]) }; 0')
    await p.click(byLabel('Save, collage'))
    await p.has('.sheet')
    for (const [make, share] of [['Make 3 pictures', 'Share 1'], ['Make the video', 'Share the video'], ['Make the collage', 'Share the collage'], ['Pack the set', 'Send ']]) {
      const button = `[...document.querySelectorAll('.sheet button')].find((b) => b.textContent.trim().startsWith('${share}'))`
      await p.clickText('.sheet button', make)
      await p.until(`!!${button}`, share, 20000)
      await p.js(`${button}.click()`)
      await sleep(500)
    }
    assert.deepEqual(await p.js('window.__shared'), [['jpg', true], ['mp4', true], ['jpg', true], ['mp4', true], ['jpg', true], ['zip', true]])
  },

  // ---- a picture that cannot be read once
  async photo_fails_once({ p, newSet, reload }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.cmd('Page.addScriptToEvaluateOnNewDocument', { source: 'const cib = createImageBitmap; let bad = 2; window.createImageBitmap = (...a) => (bad-- > 0 ? Promise.reject(new Error("no memory")) : cib(...a))' })
    await reload()
    await p.click(byLabel('Next photo'))
    await sleep(400)
    await p.click(byLabel('Previous photo'))
    await sleep(800)
    const drawn = await p.js(`(() => { const c = document.querySelector('.stage canvas'); const d = c.getContext('2d').getImageData(c.width / 2, c.height / 2, 1, 1).data; return d[3] })()`)
    assert.equal(drawn, 255, 'the photo stays blank after one failed read')
  },
  async sort_fails({ p, newSet, tab }) {
    await newSet('p1.jpg', 'c1.mp4')
    await tab('Arrange')
    await p.js('window.createImageBitmap = () => Promise.reject(new Error("cannot decode")); 0')
    await p.click(byLabel('Sort by colour'))
    await sleep(1500)
    assert.ok(!await p.js('!!document.querySelector(".progress-scrim")'), 'the app stays behind the progress box')
  },
}

await main(scenarios, setup)
