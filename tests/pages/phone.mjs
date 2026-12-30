// The phone app, driven in a browser on a small touch screen. run.mjs calls setup() and one scenario at a time.
import assert from 'node:assert/strict'
import { join } from 'node:path'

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

export async function setup({ browser, config, url }) {
  const page = `${url}/phone.html`
  const p = await browser.page({ width: 390, height: 844, mobile: true, scripts: [STORAGE] })
  await p.go(page)
  await p.has('.bottombar input[type=file]')
  const others = []
  /** The same app in a second tab (same storage). */
  const secondTab = async () => {
    const q = await browser.page({ width: 390, height: 844, mobile: true, scripts: [STORAGE], context: p.context })
    others.push(q)
    await q.go(page)
    return q
  }
  /** Pick files in the page's hidden file input. */
  const choose = async (...names) => {
    const { root } = await p.cmd('DOM.getDocument', {})
    const { nodeId } = await p.cmd('DOM.querySelector', { nodeId: root.nodeId, selector: 'input[type=file]' })
    await p.cmd('DOM.setFileInputFiles', { nodeId, files: names.map((n) => join(config.media, n)) })
  }
  /** What the app keeps in storage: { sets, items, files: [key] }. */
  const stored = () => p.js(`(async () => {
    const all = (s, how) => new Promise((ok, no) => { const r = window.__db.transaction(s).objectStore(s)[how](); r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error) })
    return { sets: await all('sets', 'getAll'), items: await all('items', 'getAll'), files: await all('files', 'getAllKeys') }
  })()`)
  const item = async (name) => (await stored()).items.find((it) => it.name === name)
  const order = async () => {
    const { sets, items } = await stored()
    return sets[0].order.map((id) => items.find((it) => it.id === id)?.name)
  }
  /** Until the order in storage passes a test: changes are written a moment after they are made. */
  const orderIs = async (test, what) => {
    let last
    await p.until(async () => { last = await order(); return test(last) }, what).catch((e) => { throw new Error(`${e.message}; stored: ${last}`) })
  }
  const newSet = async (...names) => {
    await p.timers({ 6000: 60000, 8000: 60000 }) // Undo stays long enough for a slow computer
    await choose(...names)
    await p.has('.tabbar')
    await p.gone('.progress-scrim')
    await orderIs((o) => o.length === names.length, 'the new set in storage')
    await p.still('.stage')
  }
  const tab = async (label) => {
    await p.clickText('.tabbar button', label)
    await p.until(`document.querySelector('.tabbar button.on')?.textContent.includes(${JSON.stringify(label)})`, label)
    await p.still('.content')
  }
  const reload = async () => { await p.go(page); await p.has('.tabbar, .set-list') }
  /** Do something that changes the set, and wait until the change is in storage (written a moment later). */
  const written = async (change) => {
    const t = Date.now()
    await change()
    await p.until(async () => (await stored()).sets.some((s) => s.updated >= t), 'the change to be written')
  }
  const undo = () => written(async () => { await p.has('.toast-action'); await p.click('.toast-action') })
  const done = async () => { for (const q of others) await q.close() }
  return { p, page, secondTab, choose, newSet, tab, stored, item, order, orderIs, reload, undo, written, done }
}

export const scenarios = {
  // ---- storage full
  async full_edit({ p, newSet, item }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.js('window.__full = true')
    await p.mouse('.stage', [0.4, 0.45])
    await p.until(`/not saved|no space|storage/i.test(document.querySelector('.toast')?.textContent || '')`, 'a message that the change is not saved', 4000)
    await p.js('window.__full = false')
    await p.click(byLabel('Next photo'))
    await p.until(async () => (await item('p1.jpg')).focal_x, 'the focal point to be saved once there was space again')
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
    await p.idle()
    assert.equal((await stored()).sets.length, 0, 'an empty set was left behind')
  },
  /** iOS sends only `cancel` when one photo of a pick cannot be loaded (still in iCloud). */
  async pick_nothing_arrives({ p, newSet, tab }) {
    const cancel = () => p.js(`document.querySelector('input[type=file]').dispatchEvent(new Event('cancel', { bubbles: true })) && 0`)
    const told = () => p.until(`/Nothing added.*iCloud.*Files/.test(document.querySelector('.toast')?.textContent || '')`, 'what to do when no photo arrived', 3000)
    await cancel()
    await told()
    await p.mouse('.home', [0.5, 0.3]) // the note is quiet: the next tap takes it away
    await p.gone('.toast', 2000)
    await newSet('p1.jpg')
    await tab('Arrange')
    await cancel()
    await told()
  },
  /** Photos the phone did not hand over (empty, or not readable any more) and ones it cannot decode are named, each with what to do. */
  async pick_not_handed_over({ p, stored }) {
    await p.js(`(async () => {
      const real = Blob.prototype.arrayBuffer
      const gone = new File(['x'], 'gone.jpeg', { type: 'image/jpeg' })
      const slice = File.prototype.slice
      Blob.prototype.slice = function (...a) { const b = slice.apply(this, a); if (this.name === 'gone.jpeg') b.gone = true; return b }
      Blob.prototype.arrayBuffer = function () { return this.gone ? Promise.reject(new DOMException('The object can not be found here.', 'NotFoundError')) : real.call(this) }
      const photo = await (async () => { const c = new OffscreenCanvas(40, 30); c.getContext('2d').fillRect(0, 0, 40, 30); return c.convertToBlob({ type: 'image/jpeg' }) })()
      const dt = new DataTransfer()
      for (const f of [new File([photo], 'image.jpg', { type: 'image/jpeg' }), new File([], 'cloud.jpeg', { type: 'image/jpeg' }), gone,
        new File([photo], 'image.jpg', { type: 'image/jpeg' }), new File(['text'], 'odd.jpeg', { type: 'image/jpeg' }), new File([photo], 'bare', { type: '' })]) dt.items.add(f)
      const input = document.querySelector('input[type=file]')
      input.files = dt.files
      input.dispatchEvent(new Event('change', { bubbles: true }))
    })()`)
    await p.has('.tabbar')
    await p.has('.toast')
    const said = await p.text('.toast')
    assert.match(said, /^3 could not be added: cloud\.jpeg, gone\.jpeg\. The iPhone did not hand them over.*iCloud.*Files.*odd\.jpeg\. This phone cannot read it/)
    assert.deepEqual((await stored()).items.map((it) => it.name).sort(), ['bare.jpg', 'image.jpg', 'image_2.jpg'])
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
  /** Undo while there is no space: said, and written with the next change once there is. */
  async full_undo({ p, newSet, stored, item, orderIs, written }) {
    await newSet('p1.jpg', 'p2.jpg', 'p3.jpg')
    await written(() => p.click(byLabel('Remove this photo')))
    await p.js('window.__full = true')
    await p.click('.toast-action')
    await p.until(`/not saved/i.test(document.querySelector('.toast')?.textContent || '')`, 'a message that Undo is not saved')
    await p.js('window.__full = false')
    await p.click(byLabel('Next photo'))
    await orderIs((o) => o.length === 3 && o[0] === 'p1.jpg', 'the photo to come back in storage')
    assert.ok((await stored()).files.includes((await item('p1.jpg')).id))
  },
  /** iOS can drop the storage connection while the app is in the background. */
  async storage_dropped({ p, newSet, item }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.js('window.__db.close()')
    await p.mouse('.stage', [0.4, 0.45])
    await p.until(async () => (await item('p1.jpg'))?.focal_x, 'the focal point to be saved after the connection dropped', 5000)
  },

  // ---- closed in the middle, Undo
  async close_after_edit({ p, newSet, item, reload }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.mouse('.stage', [0.4, 0.45])
    await reload()
    await p.until(async () => (await item('p1.jpg')).focal_x, 'the focal point placed just before a reload', 5000)
  },
  async edit_remove_undo({ p, newSet, item, undo, written }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.mouse('.stage', [0.4, 0.45])
    await written(() => p.click(byLabel('Remove this photo')))
    await undo()
    await p.until(async () => (await item('p1.jpg'))?.focal_x, 'the focal point set just before removing the photo', 5000)
  },
  async remove_add_undo({ p, choose, newSet, orderIs }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.click(byLabel('Remove this photo'))
    await choose('p3.jpg')
    // The import's own message replaces Undo when it comes first.
    const undone = await p.js(`(() => { const b = document.querySelector('.toast-action'); b?.click(); return !!b })()`)
    await orderIs((o) => o.includes('p3.jpg') && o.includes('p1.jpg') === undone, 'the added photo in the order')
  },
  async remove_sort_undo({ p, newSet, tab, order, orderIs, undo }) {
    await newSet('p1.jpg', 'p2.jpg', 'p3.jpg', 'p4.jpg')
    await p.click(byLabel('Remove this photo'))
    await tab('Arrange')
    await p.click(byLabel('Reverse the order'))
    await undo() // what is written first can still be the reversed order
    await orderIs((o) => o.includes('p1.jpg'), 'the removed photo to come back')
    assert.deepEqual((await order()).filter((n) => n !== 'p1.jpg'), ['p4.jpg', 'p3.jpg', 'p2.jpg'], 'Undo also undid the new order')
  },
  async remove_close({ p, newSet, reload, written }) {
    await newSet('p1.jpg', 'p2.jpg', 'p3.jpg')
    await written(() => p.click(byLabel('Remove this photo')))
    await reload()
    await p.has('.tabbar')
    await p.has('.film')
    await p.idle()
    assert.equal(await p.js('document.querySelectorAll(".film").length'), 2, 'the removed photo came back')
  },

  /** A second tab opens the set while Undo is still offered here: it must not clear the photo away. */
  async remove_second_tab_undo({ p, secondTab, newSet, tab, stored, item, reload, undo, written }) {
    await newSet('p1.jpg', 'p2.jpg', 'p3.jpg')
    const id = (await item('p1.jpg')).id
    await written(() => p.click(byLabel('Remove this photo')))
    const q = await secondTab()
    await q.has('.set-open')
    await q.click('.set-open')
    await q.until('document.querySelectorAll(".film").length === 2', 'the set in the second tab, without the photo')
    await undo()
    assert.ok((await stored()).files.includes(id), 'the file of the photo brought back with Undo is gone')
    await written(() => q.click(byLabel('Next photo'))) // the second tab writes the set as it knows it
    await reload()
    await p.until('document.querySelectorAll(".film").length === 3', 'the photo brought back with Undo', 5000)
    assert.ok((await stored()).files.includes(id))
    assert.ok((await item('p1.jpg')))
  },
  /** A photo removed long ago (the app was closed before its file was deleted): opening the set clears it away. */
  async removed_cleared_later({ p, newSet, stored, item, reload, written }) {
    await newSet('p1.jpg', 'p2.jpg', 'p3.jpg')
    const id = (await item('p1.jpg')).id
    await written(() => p.click(byLabel('Remove this photo')))
    await p.js('sessionStorage.clear()')
    await p.cmd('Page.addScriptToEvaluateOnNewDocument', { source: 'const now = Date.now; Date.now = () => now() + 3600e3' })
    await reload()
    await p.has('.set-open')
    await p.click('.set-open')
    await p.has('.film')
    await p.until(async () => { const s = await stored(); return !s.files.includes(id) && s.items.length === 2 }, 'the file to be deleted', 5000)
  },
  /** Undo for one photo while another removed before it is gone for good. */
  async remove_two_undo_one({ p, newSet, stored, item, order, undo, written }) {
    await newSet('p1.jpg', 'p2.jpg', 'p3.jpg')
    const [one, two] = [(await item('p1.jpg')).id, (await item('p2.jpg')).id]
    await written(() => p.click(byLabel('Remove this photo')))
    await written(() => p.click(byLabel('Remove this photo')))
    await undo()
    assert.deepEqual(await order(), ['p2.jpg', 'p3.jpg'])
    await p.until(async () => !(await stored()).files.includes(one), "the first photo's file to go")
    assert.ok((await stored()).files.includes(two))
  },
  /** A copy shares the files: removing a photo from the set leaves it in the copy, and the other way round. */
  async copy_then_remove({ p, newSet, stored, item }) {
    await newSet('p1.jpg', 'p2.jpg')
    const id = (await item('p1.jpg')).id
    await p.click(byLabel('Remove this photo'))
    await p.click(byLabel('All sets')) // Undo is over: the file goes
    await p.has('.set-card')
    await p.until(async () => !(await stored()).files.includes(id), 'the removed photo to be deleted')
    await p.click('.set-card > .btn')
    await p.click(byLabel('Copy the set'))
    await p.until('document.querySelectorAll(".set-card").length === 2', 'the copy')
    assert.equal((await stored()).items.length, 2)
    await p.has('.set-open')
    await p.click('.set-open')
    await p.has('.film')
    await p.click(byLabel('Remove this photo'))
    await p.click(byLabel('All sets'))
    await p.until(async () => (await stored()).items.length === 1, 'the photo to leave one of the two sets')
    assert.equal((await stored()).files.length, 1, "the copy's file is gone")
  },

  /** Closed while importing: the pictures are stored, the set does not list them yet. */
  async import_interrupted({ p, newSet, order, orderIs, reload }) {
    await newSet('p1.jpg', 'p2.jpg', 'p3.jpg', 'p4.jpg')
    await p.js(`new Promise((ok) => { const s = window.__db.transaction('sets', 'readwrite').objectStore('sets'); s.getAll().onsuccess = (e) => { const x = e.target.result[0]; s.put({ ...x, order: [], arrangements: { original: [] }, current_id: null }).onsuccess = () => ok(1) } })`)
    await reload()
    await p.click(byLabel('Next photo'))
    await orderIs((o) => o.length === 4, 'the order to be written')
    assert.deepEqual(await order(), ['p1.jpg', 'p2.jpg', 'p3.jpg', 'p4.jpg'])
  },
  async stills_undo({ p, newSet, tab, stored, order, orderIs, undo }) {
    await newSet('p1.jpg', 'c1.mp4', 'p2.jpg')
    await p.click(byLabel('Next photo'))
    await p.has(byLabel('More for this clip'))
    const make = async () => {
      await p.click(byLabel('More for this clip'))
      await p.clickText('button', 'Replace with stills')
      await p.has('.toast-action')
      await orderIs((o) => !o.includes('c1.mp4'), 'the clip to leave')
    }
    await make()
    await undo()
    await orderIs((o) => o.includes('c1.mp4'), 'the clip to come back')
    assert.deepEqual(await order(), ['p1.jpg', 'c1.mp4', 'p2.jpg'])
    await p.until(async () => (await stored()).items.length === 3, 'the stills to go')
    await p.has(byLabel('More for this clip'))
    await make()
    await tab('Arrange')
    await p.click(byLabel('Reverse the order'))
    await undo()
    await orderIs((o) => o.includes('c1.mp4'), 'the clip to come back')
    assert.deepEqual((await order()).filter((n) => n !== 'c1.mp4'), ['p2.jpg', 'p1.jpg'], 'Undo also undid the new order')
    assert.equal((await order()).length, 3)
  },

  /** Only the person ends an Undo early: its end deletes the files. */
  async notes_leave_undo({ p, newSet, tab, stored, order, orderIs, undo, choose }) {
    const cancel = () => p.js("document.querySelector('input[type=file]').dispatchEvent(new Event('cancel')) && 0")
    const note = (words) => p.until(`[...document.querySelectorAll('.toast')].some((t) => t.textContent.includes(${JSON.stringify(words)}))`, words)
    await newSet('p1.jpg', 'c1.mp4', 'p2.jpg')
    const files = (await stored()).files.length
    // A picture removed: closing the picker, a finished import and a failed save all have something to say.
    await p.click(byLabel('Remove this photo'))
    await p.has('.toast-action')
    const where = await p.box('.toast-action')
    await cancel()
    await note('Nothing added')
    assert.ok(await p.js("!!document.querySelector('.toast-action')"), 'the note ended Undo')
    const now = await p.box('.toast-action') // (centred text: Windows' font widths round to another 1/128 px)
    assert.ok(Math.abs(now.x - where.x) < 0.5 && Math.abs(now.y - where.y) < 0.5, `Undo moved from ${where.x}, ${where.y} to ${now.x}, ${now.y}`)
    await choose('p3.jpg')
    await note('Added 1')
    assert.ok(await p.js(`(() => {
      const t = [...document.querySelectorAll('.toast')].find((e) => e.textContent.includes('Added 1')), b = t.getBoundingClientRect()
      return !document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2).closest('.toast')
    })()`), 'the note takes the taps meant for the controls under it')
    await p.js('window.__full = true; 0')
    await tab('Arrange')
    await p.click(byLabel('Reverse the order'))
    await note('Not saved')
    await p.js('window.__full = false; 0')
    await undo()
    await orderIs((o) => o.includes('p1.jpg'), 'the picture to come back')
    assert.ok((await stored()).files.length > files, 'the file of the picture was deleted')
    assert.equal(p.errors.length, 0, JSON.stringify(p.errors))
  },
  /** A clip removed for good while its thumbnail is still being made leaves none behind. */
  async late_thumb({ p, newSet, stored }) {
    await newSet('c1.mp4', 'p1.jpg', 'p2.jpg')
    const id = (await stored()).sets[0].order[0]
    const thumbs = () => p.js("new Promise((ok) => { const r = window.__db.transaction('thumbs').objectStore('thumbs').getAllKeys(); r.onsuccess = () => ok(r.result) })")
    await p.js(`(() => {
      const o = HTMLCanvasElement.prototype.toBlob
      window.__late = 0
      HTMLCanvasElement.prototype.toBlob = function (f, ...a) { return o.call(this, (b) => setTimeout(() => { f(b); window.__late++ }, 1500), ...a) }
      return 0
    })()`)
    await p.click(byLabel('One frame forward'))
    await new Promise((ok) => setTimeout(ok, 700)) // the thumbnail is being made by now
    await p.click(byLabel('Remove this photo'))
    await p.has('.toast-action')
    await p.click(byLabel('Remove this photo')) // a second removal carries out the first
    await p.until(async () => !(await stored()).items.some((it) => it.id === id), 'the clip to be deleted')
    await p.until('window.__late > 0', 'the late thumbnail')
    await new Promise((ok) => setTimeout(ok, 300))
    assert.ok(!(await thumbs()).includes(id), 'the thumbnail of the removed clip stayed')
    assert.equal(p.errors.length, 0, JSON.stringify(p.errors))
  },
  async notes_leave_stills_undo({ p, newSet, stored, order, orderIs, undo }) {
    await newSet('c1.mp4', 'p1.jpg')
    await p.click(byLabel('More for this clip'))
    await p.clickText('button', 'Replace with stills')
    await orderIs((o) => !o.includes('c1.mp4'), 'the clip to leave')
    await p.js("document.querySelector('input[type=file]').dispatchEvent(new Event('cancel')) && 0")
    await p.until("[...document.querySelectorAll('.toast')].some((t) => t.textContent.includes('Nothing added'))", 'the note')
    assert.ok(await p.js("!!document.querySelector('.toast-action')"), 'the note ended Undo')
    await undo()
    await orderIs((o) => o.includes('c1.mp4'), 'the clip to come back')
    assert.deepEqual(await order(), ['c1.mp4', 'p1.jpg'])
    assert.ok((await stored()).items.some((it) => it.name === 'c1.mp4'))
  },

  /** A set kept by the first version: fewer fields than now. */
  async old_set({ p, newSet, tab, stored, order, reload }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.js(`new Promise((ok) => { const s = window.__db.transaction('sets', 'readwrite').objectStore('sets'); s.getAll().onsuccess = (e) => { const { id, name, order } = e.target.result[0]; s.put({ id, name, order, target_width: 1920, target_height: 1080, arrangements: { original: order }, arrangement_active: 'original' }).onsuccess = () => ok(1) } })`)
    await reload()
    for (const t of ['Preview', 'Arrange']) await tab(t)
    await p.click(byLabel('Reverse the order'))
    await p.click(byLabel('Sort by colour'))
    await p.until(async () => (await stored()).sets[0].arrangements['2'], 'the order by colour')
    await p.click(byLabel('Save, collage'))
    await p.has('.sheet')
    assert.equal(p.errors.length, 0, JSON.stringify(p.errors))
    assert.deepEqual(Object.keys((await stored()).sets[0].arrangements).sort(), ['1', '2', 'original'])
  },

  // ---- clips: the timeline and playing
  async three_frames_of_ten_minutes({ p, newSet, item, reload }) {
    await newSet('long.mp4')
    await p.still('.clip-track')
    const before = await p.box('.clipbar')
    const bar = await p.box('.clip-track')
    const y = bar.y + bar.h / 2
    const head = () => p.js("Number(document.querySelector('.clip-track').getAttribute('aria-valuenow'))")
    const touch = (type, ...xs) => p.cmd('Input.dispatchTouchEvent', { type, touchPoints: xs.map((x, id) => ({ x: Math.round(bar.x + x), y, id })) })
    // Halfway through the clip, then in close: the playhead stays on the bar and nothing moves.
    await touch('touchStart', bar.w * 0.4)
    await touch('touchMove', bar.w * 0.5)
    await touch('touchEnd')
    const there = await head()
    assert.ok(Math.abs(there - 9000) < 60, `the playhead is at ${there}`)
    for (let i = 0; i < 12 && !await p.js(`document.querySelector('${byLabel('Zoom in on')}').disabled`); i += 1) await p.click(byLabel('Zoom in on'))
    assert.equal(await head(), there, 'zooming moved the playhead')
    assert.deepEqual(await p.box('.clipbar'), before, 'the clip bar changed its size')
    // A finger's width is a frame now.
    await touch('touchStart', bar.w / 2)
    await touch('touchMove', bar.w / 2 + 48)
    await touch('touchEnd')
    assert.equal(await head(), there + 1)
    await p.click(byLabel('Start the clip here'))
    await p.click(byLabel('One frame forward'))
    await p.click(byLabel('One frame forward'))
    await p.click(byLabel('End the clip here'))
    assert.match(await p.text('.clip-chosen'), /^3 frames0\.10 s$/)
    await p.until(async () => { const it = await item('long.mp4'); return it.in_frame === there + 1 && it.out_frame === there + 3 }, 'the three frames in storage')
    await reload()
    await p.has('.clip-chosen')
    assert.match(await p.text('.clip-chosen'), /^3 frames/)
    // Tap the length: the chosen part fills the bar, both ends on it.
    await p.still('.clip-track')
    await p.click('.clip-chosen')
    const [a, z] = [await p.box('.clip-edge.in'), await p.box('.clip-edge.out')]
    assert.ok(z.x - a.x > 80 && a.x > bar.x && z.x < bar.x + bar.w, `In at ${a.x}, Out at ${z.x}`)
    assert.equal(p.errors.length, 0, JSON.stringify(p.errors))
  },
  /** A duplicate: right behind the picture in every arrangement, its own focal point, one file for both. */
  async duplicate({ p, newSet, item, order, orderIs, stored, undo, tab }) {
    await newSet('p1.jpg', 'c1.mp4', 'p2.jpg')
    await tab('Arrange')
    await p.click(byLabel('Reverse the order'))
    await orderIs((o) => o[0] === 'p2.jpg', 'the reversed order')
    await tab('Focal')
    await p.click('.film:last-child')
    await p.still('.stage')
    await p.mouse('.stage', [0.4, 0.45])
    await p.until(async () => (await item('p1.jpg')).focal_x, 'the focal point')
    await p.click(byLabel('Duplicate'))
    await orderIs((o) => o.join() === 'p2.jpg,c1.mp4,p1.jpg,p1__dup.jpg', 'the copy behind its picture')
    const slots = async () => {
      const { sets, items } = await stored()
      return Object.values(sets[0].arrangements).map((ids) => ids.map((id) => items.find((it) => it.id === id)?.name).join())
    }
    assert.deepEqual((await slots()).sort(), ['p1.jpg,p1__dup.jpg,c1.mp4,p2.jpg', 'p2.jpg,c1.mp4,p1.jpg,p1__dup.jpg'])
    const first = await item('p1.jpg')
    assert.equal((await item('p1__dup.jpg')).focal_x, first.focal_x, 'the copy starts with the focal point')
    assert.equal(await p.js("document.querySelector('.navrow-pos').textContent"), '4/4', 'the copy is the one shown')
    await p.still('.stage')
    await p.mouse('.stage', [0.6, 0.5])
    await p.until(async () => (await item('p1__dup.jpg')).focal_x !== first.focal_x, 'a focal point of its own')
    assert.equal((await item('p1.jpg')).focal_x, first.focal_x, 'the original moved too')
    // The original goes, for good: the copy keeps the file they share.
    await p.click('.film:nth-child(3)')
    await p.timers({ 6000: 50 })
    await p.click(byLabel('Remove this photo'))
    await p.until(async () => !(await item('p1.jpg')), 'the original to be deleted')
    assert.ok((await stored()).files.includes(first.id), 'the file went with the original')
    // A clip, twice, and Undo.
    await p.timers({ 6000: 60000 })
    await p.click('.film:nth-child(2)')
    await p.still('.clip-track')
    await p.click(byLabel('Duplicate'))
    await orderIs((o) => o.join() === 'p2.jpg,c1.mp4,c1__dup.mp4,p1__dup.jpg', 'the copy of the clip')
    await p.still('.clip-track')
    await p.click(byLabel('Duplicate'))
    await orderIs((o) => o.join() === 'p2.jpg,c1.mp4,c1__dup.mp4,c1__dup__dup.mp4,p1__dup.jpg', 'the copy of the copy')
    assert.equal((await stored()).files.length, 3, 'a copy took room')
    await undo()
    assert.deepEqual(await order(), ['p2.jpg', 'c1.mp4', 'c1__dup.mp4', 'p1__dup.jpg'])
    assert.equal(p.errors.length, 0, JSON.stringify(p.errors))
  },
  /** A weave left without Done has a draft: what joins the set meanwhile is still there after Done. */
  async duplicate_in_a_weave_with_a_draft({ p, choose, newSet, tab, stored, undo, reload }) {
    await newSet('c1.mp4', 'p1.jpg')
    const wide = (w, h) => p.cmd('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: true })
    const weave = async () => (await stored()).sets.find((s) => s.weave)
    const take = async (n) => {
      await p.still(byLabel('Take the frame'))
      await p.click(byLabel('Take the frame'))
      await p.until(`document.querySelectorAll('.wv-rtile').length === ${n}`, 'the pick in the row')
      await p.until(async () => (await weave()).weave.picks?.length === n, 'the draft in storage')
    }
    const finish = async (n) => {
      await p.still(byLabel('Done'))
      await p.click(byLabel('Done'))
      await p.has('.tabbar')
      await p.until(async () => { const w = await weave(); return !w.weave.picks && w.order.length === n }, `a weave of ${n}`)
    }
    await wide(844, 390)
    await tab('Arrange')
    await p.click(byLabel('Weave'))
    await take(1)
    await finish(1)
    await p.click(byLabel('Weave'))
    await take(2)
    await p.click(byLabel('Leave the weave'))
    await wide(390, 844)
    await tab('Focal')
    await p.still('.stage')
    await p.click(byLabel('Duplicate'))
    await p.until(async () => (await weave()).weave.picks.length === 3, 'the copy in the draft')
    await undo()
    await p.until(async () => (await weave()).weave.picks.length === 2, 'the copy out of the draft')
    await p.click(byLabel('Duplicate'))
    await p.until(async () => (await weave()).weave.picks.map((x) => x.kind).join() === 'still,item,still', 'the copy behind its picture')
    await choose('p2.jpg')
    await p.until(async () => (await weave()).weave.picks.length === 4, 'the added photo in the draft')
    await wide(844, 390)
    await tab('Arrange')
    await p.click(byLabel('Weave'))
    await finish(4)
    const { items } = await stored()
    const names = (await weave()).order.map((id) => items.find((it) => it.id === id)?.name)
    assert.ok(names[1].includes('__dup') && names[3] === 'p2.jpg', names.join())
    // A copy that was removed again: its empty place in the draft can be tapped.
    await p.click(byLabel('Weave'))
    await take(5)
    await p.click(byLabel('Leave the weave'))
    await wide(390, 844)
    await tab('Focal')
    await p.click('.film:first-child')
    await p.still('.stage')
    await p.click(byLabel('Duplicate'))
    await p.until(async () => (await weave()).weave.picks.length === 6, 'the copy in the draft')
    await p.click(byLabel('Remove this photo'))
    await p.until(async () => (await weave()).order.length === 4, 'the copy to be gone')
    // A pick that was removed is made again by Done, and is still there when the time for Undo ends.
    await p.click('.film:first-child')
    await p.until("document.querySelector('.navrow-pos').textContent === '1/4'", 'the first picture')
    const first = (await weave()).order[0]
    await p.click(byLabel('Remove this photo'))
    await p.until(async () => (await weave()).order.length === 3, 'the first picture to be gone')
    await wide(844, 390)
    await tab('Arrange')
    await p.click(byLabel('Weave'))
    await p.still('.wv-rtile[data-i="1"]')
    await p.mouse('.wv-rtile[data-i="1"]', [0.5, 0.5])
    await p.idle()
    assert.ok(await p.js("!!document.querySelector('.wv-rtile')"), 'the Weave screen is gone after tapping an empty place')
    await finish(5)
    await wide(390, 844)
    await tab('Focal')
    await p.click(byLabel('Duplicate')) // its message takes the place of Undo
    await p.until(async () => !(await stored()).items.some((it) => it.id === first), 'the removed picture to be deleted')
    await reload()
    const after = await stored()
    const made = after.sets.find((s) => s.weave).order
    assert.equal(made.length, 6)
    assert.ok(made.every((id) => after.items.some((it) => it.id === id)), 'a picture Done made again was deleted')
    assert.equal(p.errors.length, 0, JSON.stringify(p.errors))
  },
  /** No space left: said, and nothing half made. */
  async duplicate_full({ p, newSet, stored }) {
    await newSet('p1.jpg')
    await p.js('window.__full = true')
    await p.click(byLabel('Duplicate'))
    await p.until(`/not duplicated.*no space/i.test(document.querySelector('.toast')?.textContent || '')`, 'a message that there is no space')
    await p.js('window.__full = false')
    assert.equal((await stored()).items.length, 1)
  },
  async stills_from_preview({ p, newSet, tab }) {
    await newSet('c1.mp4')
    await tab('Preview')
    await p.still('.clip-track')
    await p.clickText('.clipbar button', 'More for this clip')
    await p.clickText('button', 'Replace with stills')
    await p.until("!document.querySelector('.clipbar')", 'stills in the place of the clip')
    assert.equal(p.errors.length, 0, JSON.stringify(p.errors))
  },
  async pinch_and_edge_of_the_clip_bar({ p, newSet }) {
    await newSet('long.mp4')
    await p.still('.clip-track')
    const bar = await p.box('.clip-track')
    const head = () => p.js("Number(document.querySelector('.clip-track').getAttribute('aria-valuenow'))")
    const touch = (type, ...xs) => p.cmd('Input.dispatchTouchEvent', { type, touchPoints: xs.map((x, id) => ({ x: Math.round(bar.x + x), y: bar.y + 20, id })) })
    const start = await head()
    // Two fingers zoom and leave the playhead where it was, also the finger that comes first.
    await touch('touchStart', bar.w / 2 - 20)
    await touch('touchStart', bar.w / 2 - 20, bar.w / 2 + 20)
    for (const d of [40, 80, 120, 160]) await touch('touchMove', bar.w / 2 - d, bar.w / 2 + d)
    await touch('touchEnd')
    assert.equal(await head(), start, 'the pinch moved the playhead')
    const part = await p.box('.clip-part span')
    assert.ok(part.w < bar.w / 6 && part.w > bar.w / 10, `eight times closer shows ${part.w} of ${bar.w} px`)
    // Held at the end of the bar, the clip moves on under the finger.
    const right = await p.js("document.querySelector('.clip-part span').getBoundingClientRect().left")
    await touch('touchStart', bar.w / 2)
    await touch('touchMove', bar.w - 6)
    const there = await head()
    await p.until(`Number(document.querySelector('.clip-track').getAttribute('aria-valuenow')) > ${there + 300}`, 'the bar to move on')
    await touch('touchEnd')
    assert.ok(await p.js("document.querySelector('.clip-part span').getBoundingClientRect().left") > right)
    const stopped = await head()
    await p.after(200)
    assert.equal(await head(), stopped, 'it moves on after the finger is gone')
    const small = await p.js("[...document.querySelectorAll('.clipbar button, .clip-track')].filter((b) => b.getBoundingClientRect().height < 44 || b.getBoundingClientRect().width < 44).map((b) => b.title)")
    assert.deepEqual(small, [])
    assert.equal(p.errors.length, 0, JSON.stringify(p.errors))
  },
  async pinch_with_the_playhead_outside({ p, newSet, item }) {
    await newSet('c1.mp4')
    await p.still('.clip-track')
    const bar = await p.box('.clip-track')
    const touch = (type, ...xs) => p.cmd('Input.dispatchTouchEvent', { type, touchPoints: xs.map((x, id) => ({ x: Math.round(bar.x + bar.w * x), y: bar.y + 20, id })) })
    const tap = async (x) => { await touch('touchStart', x); await touch('touchEnd') }
    await tap(0.5)
    await p.click(byLabel('Start the clip here'))
    await tap(0.75)
    const { work_frame: work } = await p.until(async () => { const it = await item('c1.mp4'); return it.in_frame > 0 && it.work_frame > it.in_frame && it }, 'In and the playhead in storage')
    await tap(0.1)
    await touch('touchStart', 0.6)
    await touch('touchStart', 0.6, 0.8)
    await touch('touchMove', 0.5, 0.9)
    await touch('touchEnd')
    await p.after(600) // (changes are written after 400 ms)
    assert.equal(await p.js("document.querySelector('.clip-track').getAttribute('aria-valuenow')"), '3')
    assert.equal((await item('c1.mp4')).work_frame, work, 'the pinch moved the saved frame')
  },
  async photo_right_after_moving_the_playhead({ p, newSet, item }) {
    await newSet('c1.mp4', 'p1.jpg')
    const { id } = await item('c1.mp4')
    const stored = () => p.js(`(async () => { const b = await new Promise((ok) => { window.__db.transaction('thumbs').objectStore('thumbs').get(${JSON.stringify(id)}).onsuccess = (e) => ok(e.target.result) }); return (await (b.blob || b).text()) })()`)
    const old = await stored()
    const thumb = () => p.js("document.querySelector('.film img')?.src")
    const before = await p.until(thumb, 'the thumbnail of the clip')
    await p.click(byLabel('One frame forward'))
    await p.click(byLabel('Next photo'))
    await p.until(async () => (await stored()) !== old, 'the thumbnail of the clip to follow its playhead')
    await p.click(byLabel('Previous photo'))
    await p.until(async () => { const now = await thumb(); return now && now !== before }, 'the new thumbnail in the strip')
    assert.equal(p.errors.length, 0, JSON.stringify(p.errors))
  },
  async a_short_loop_gives_its_memory_back({ p, newSet }) {
    await p.js(`(() => { window.__made = []; const make = document.createElement.bind(document)
      document.createElement = (k, ...a) => { const el = make(k, ...a); if (k === 'canvas') window.__made.push(el); return el } })()`)
    await newSet('c1.mp4')
    const bar = "document.querySelector('.clip-track').getAttribute('aria-valuenow')"
    await p.click(byLabel('Start the clip here'))
    for (let i = 0; i < 5; i += 1) await p.click(byLabel('One frame forward'))
    await p.click(byLabel('End the clip here'))
    await p.idle()
    await p.js('window.__made = []; 0')
    for (let round = 0; round < 3; round += 1) {
      await p.click(byLabel('Play the trimmed'))
      await p.js(`new Promise((ok) => { const seen = new Set(); const look = () => { seen.add(${bar}); if (seen.size > 5) ok(1); else requestAnimationFrame(look) }; look() })`)
      await p.after(300)
      await p.click(byLabel('Pause'))
      await p.has(byLabel('Play the trimmed'))
      await p.after(200)
    }
    const held = await p.js("window.__made.filter((c) => !c.isConnected && c.width >= 320 && c.getContext('2d')).length")
    // The last picture of each play, and the two of the clip's reader; it was 26.
    assert.ok(held <= 6, `${held} canvases still hold a frame after three plays`)
    assert.equal(p.errors.length, 0, JSON.stringify(p.errors))
  },
  async a_clip_plays_from_the_screens_refresh({ p, newSet }) {
    await p.js(`(() => {
      window.__bitmaps = 0; window.__frames = []
      const make = window.createImageBitmap
      window.createImageBitmap = (...a) => { window.__bitmaps += 1; return make(...a) }
      const draw = CanvasRenderingContext2D.prototype.drawImage
      CanvasRenderingContext2D.prototype.drawImage = function (...a) { if (this.canvas.closest?.('.stage')) window.__frames.push(document.querySelector('.clip-track')?.getAttribute('aria-valuenow')); return draw.apply(this, a) }
    })()`)
    await newSet('c1.mp4')
    await p.idle()
    await p.js('window.__bitmaps = 0; window.__frames = []; 0')
    await p.click(byLabel('Play the trimmed'))
    await p.until('window.__frames.length > 45', 'the clip to play round')
    // Copying each frame into a bitmap first is what made clips stutter on the iPhone.
    assert.equal(await p.js('window.__bitmaps'), 0)
    await p.click(byLabel('Pause'))
    await p.has(byLabel('Play the trimmed'))
    // Moving the playhead while it plays stops there, not where playing was.
    await p.click(byLabel('Play the trimmed'))
    await p.has(byLabel('Pause'))
    await p.mouse('.clip-track', [0.25, 0.5])
    await p.has(byLabel('Play the trimmed'))
    await p.idle()
    assert.equal(await p.js("document.querySelector('.clip-track').getAttribute('aria-valuenow')"), '7')
    assert.equal(p.errors.length, 0, JSON.stringify(p.errors))
  },

  // ---- Weave, Save
  async weave_made({ p, page, newSet, tab, stored, reload }) {
    await newSet('c1.mp4', 'p1.jpg')
    await p.cmd('Emulation.setDeviceMetricsOverride', { width: 844, height: 390, deviceScaleFactor: 1, mobile: true })
    await tab('Arrange')
    await p.click(byLabel('Weave'))
    for (let i = 0; i < 2; i += 1) {
      await p.still(byLabel('Take the frame'))
      await p.click(byLabel('Take the frame'))
      await p.until(`document.querySelectorAll('.wv-rtile').length === ${i + 1}`, 'the pick in the row')
      await p.idle()
    }
    await p.until(async () => (await stored()).sets.find((s) => s.weave)?.weave.picks?.length === 2, 'the picks in storage')
    await p.go(page)
    await p.until('document.querySelectorAll(".wv-rtile").length === 2', 'the picks after a reload')
    await p.still(byLabel('Done'))
    await p.click(byLabel('Done'))
    await p.has('.tabbar')
    await p.until(async () => (await stored()).sets.find((s) => s.weave)?.order.length === 2, 'the weave in storage')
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
    let shared = 0
    for (const [make, share] of [['Make 3 pictures', 'Share 1'], ['Make the video', 'Share the video'], ['Make the collage', 'Share the collage'], ['Pack the set', 'Send ']]) {
      const button = `[...document.querySelectorAll('.sheet button')].find((b) => b.textContent.trim().startsWith('${share}'))`
      await p.clickText('.sheet button', make)
      await p.until(`!!${button}`, share)
      await p.js(`${button}.click()`)
      await p.until(`window.__shared.length > ${shared} && !document.querySelector('.sheet button[disabled].primary')`, `${share} to be shared`)
      await p.idle()
      shared = await p.js('window.__shared.length')
    }
    assert.deepEqual(await p.js('window.__shared'), [['jpg', true], ['mp4', true], ['jpg', true], ['mp4', true], ['jpg', true], ['zip', true]])
  },

  /** A set too large for the share sheet is saved as one file, and the progress is in view however far down the sheet is. */
  async send_large({ p, newSet }) {
    await newSet('p1.jpg', 'c1.mp4', 'p2.jpg')
    // The zip passes for one of 500 MB.
    await p.js(`(() => {
      const size = Object.getOwnPropertyDescriptor(Blob.prototype, 'size').get
      Object.defineProperty(Blob.prototype, 'size', { get() { return window.__large && this.type === 'application/zip' ? 500 * 1024 * 1024 : size.call(this) } })
      window.__saved = []
      HTMLAnchorElement.prototype.click = function () { window.__saved.push([this.download, this.href]) }
      window.__shared = []
      navigator.canShare = () => true
      navigator.share = async ({ files }) => {
        window.__shared.push(files)
        if (window.__fails) throw new DOMException(window.__fails, 'AbortError')
      }
    })()`)
    await p.click(byLabel('Save, collage'))
    await p.has('.sheet')
    const seen = `window.__bar = []; new MutationObserver(() => {
      const b = document.querySelector('.export-job')
      if (b) { const r = b.getBoundingClientRect(); window.__bar.push(r.height > 20 && r.top >= 0 && r.bottom <= innerHeight) }
    }).observe(document.querySelector('.sheet'), { childList: true, subtree: true }); 0`
    await p.js(seen)
    await p.clickText('.sheet button', 'Make 3 pictures') // at the top of the sheet: the bar was below it, out of sight
    const button = (text) => `[...document.querySelectorAll('.sheet button')].find((b) => b.textContent.trim().startsWith('${text}') && !b.disabled)`
    await p.until(`!!${button('Share 1')}`, 'the pictures')
    assert.deepEqual([...new Set(await p.js('window.__bar'))], [true], 'the progress was out of view')

    await p.clickText('.sheet button', 'Pack the set')
    await p.until(`!!${button('Send ')}`, 'the zip')
    await p.js(`${button('Send ')}.click()`)
    await p.until(`window.__shared.length === 1`, 'the zip in one piece')
    const size = await p.js('window.__shared[0][0].size')
    assert.match(await p.js('window.__shared[0][0].name'), /[^.]\.zip$/)

    // A share that failed because the files could not be read is not taken for one that was closed.
    await p.js(`window.__fails = 'Abort due to error while reading files.'; ${button('Send it again')}.click()`)
    await p.until(`/could not read the files/.test(document.querySelector('.toast')?.textContent || '')`, 'word that it failed')
    await p.js(`window.__fails = ''; window.__large = true; window.__shared = []; 0`)
    await p.click('.sheet ' + byLabel('Close'))
    await p.click(byLabel('Save, collage'))
    await p.clickText('.sheet button', 'Pack the set')
    await p.until(`!!${button('Send ')}`, 'the large zip')
    assert.match(await p.js(`document.querySelector('.sheet .export-block:last-child').textContent`), /The set is large.*500\.0 MB/)
    for (const time of [1, 2]) { // and again
      await p.js(`${button('Send ')}.click()`)
      await p.until(`window.__saved.length === ${time}`, 'the file to be saved')
      await p.until(`!!${button('Send it again')}`, 'the way to send it again')
    }
    const saved = await p.js(`(async () => {
      const [name, url] = window.__saved.at(-1)
      const b = new Uint8Array(await (await fetch(url)).arrayBuffer())
      const old = await fetch(window.__saved[0][1]).then(() => 'kept', () => 'gone')
      return { name, old, size: b.length, start: [...b.slice(0, 4)], end: [...b.slice(-22, -18)] }
    })()`)
    assert.match(saved.name, /[^.]\.zip$/)
    assert.deepEqual([saved.start, saved.end, saved.old], [[80, 75, 3, 4], [80, 75, 5, 6], 'gone'])
    assert.ok(Math.abs(saved.size - size) < 200, 'bytes were lost')
    assert.equal(await p.js('window.__shared.length'), 0, 'the share sheet was asked for a large file')
    assert.equal(p.errors.length, 0, JSON.stringify(p.errors))
  },

  // ---- a picture that cannot be read once
  async photo_fails_once({ p, newSet, reload }) {
    await newSet('p1.jpg', 'p2.jpg')
    await p.cmd('Page.addScriptToEvaluateOnNewDocument', { source: 'const cib = createImageBitmap; let bad = 2; window.createImageBitmap = (...a) => (bad-- > 0 ? Promise.reject(new Error("no memory")) : cib(...a))' })
    await reload()
    await p.click(byLabel('Next photo'))
    await p.idle()
    await p.click(byLabel('Previous photo'))
    await p.until(`(() => { const c = document.querySelector('.stage canvas'); const d = c.getContext('2d').getImageData(c.width / 2, c.height / 2, 1, 1).data; return d[3] === 255 })()`, 'the photo, blank after one failed read', 8000)
  },
  async sort_fails({ p, newSet, tab }) {
    await newSet('p1.jpg', 'c1.mp4')
    await tab('Arrange')
    await p.js('window.createImageBitmap = () => Promise.reject(new Error("cannot decode")); 0')
    await p.click(byLabel('Sort by colour'))
    await p.has('.toast')
    assert.ok(!await p.js('!!document.querySelector(".progress-scrim")'), 'the app stays behind the progress box')
  },
}

