// The phone page's service worker, on a small made-up site: run.mjs calls setup() and one scenario at a time.
import assert from 'node:assert/strict'
import { copyFileSync, mkdirSync, mkdtempSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'

export async function setup({ browser, config, serve }) {
  const folder = mkdtempSync(join(config.work, 'site-'))
  mkdirSync(join(folder, 'assets'))
  const worker = (file = join(config.web, 'src', 'phone', 'static', 'sw.js')) => copyFileSync(file, join(folder, 'sw.js'))
  worker()
  const html = (name) => writeFileSync(join(folder, 'index.html'), `<!doctype html><link rel="icon" href="./icon.png"><body><div id="root"><i></i></div><script src="./assets/${name}.js"></script>`)
  const script = (name) => writeFileSync(join(folder, 'assets', `${name}.js`), `document.body.dataset.version = '${name}'; navigator.serviceWorker.register('./sw.js')`)
  let wait = 0
  const site = await serve(folder, null, () => wait)
  const icon = (text) => writeFileSync(join(folder, 'icon.png'), text)
  const p = await browser.page({ width: 390, height: 844, mobile: true })
  const load = () => p.go(`${site.url}/`)
  const version = () => p.js('document.body?.dataset.version || "blank"')
  /** What is kept for offline use: the version of the page, and the scripts. */
  const kept = () => p.js(`(async () => {
    const c = await caches.open((await caches.keys())[0])
    const page = await (await c.match('./'))?.text()
    return { page: page?.match(/assets\\/(\\w+)\\.js/)?.[1], scripts: (await c.keys()).map((r) => r.url.split('/').pop()).filter((n) => n.endsWith('.js')) }
  })()`)
  const keeps = (name) => p.until(async () => { const k = await kept(); return k.page === name && k.scripts.join() === `${name}.js` }, `version ${name}, and only that one, to be kept`)
  const keptText = (name) => p.js(`caches.keys().then((k) => caches.open(k[0])).then((c) => c.match('./${name}')).then((r) => r?.text())`)
  let up = true
  const offline = async () => { if (up) { up = false; await site.stop() } }
  /** The page itself (not its files) takes this long to arrive. */
  const slow = (ms) => { wait = ms }
  icon('icon')
  return { p, html, script, icon, worker, oldWorker: join(import.meta.dirname, 'sw-0.8.1.js'), load, version, keeps, keptText, slow, offline, done: offline }
}

export const scenarios = {
  /** A new version whose files did not all arrive must not replace the one that works. */
  async half_update({ p, html, script, load, version, keeps, offline }) {
    script('one'); html('one')
    await load()
    await p.until('navigator.serviceWorker.controller', 'the service worker')
    await keeps('one')
    html('two') // published, but its script does not arrive
    await load()
    script('three'); html('three') // a whole update
    await load()
    assert.equal(await version(), 'three')
    await keeps('three')
    html('four')
    await load()
    await p.idle()
    await offline()
    await load()
    await p.until('document.body?.dataset.version', 'the page offline: blank after an update that did not arrive whole', 5000)
    assert.equal(await version(), 'three')
    await keeps('three')
  },
  /** A connection so slow that the kept page is shown each time: the new version still arrives, behind it. */
  async slow_page({ p, html, script, load, version, keeps, slow, offline }) {
    script('one'); html('one')
    await load()
    await p.until('navigator.serviceWorker.controller', 'the service worker')
    await keeps('one')
    script('two'); html('two')
    slow(4000)
    await load()
    assert.equal(await version(), 'one')
    await keeps('two')
    await load()
    assert.equal(await version(), 'two', 'on a slow connection the app stays on the old version for ever')
  },
  /** From the service worker of 0.8.0 and 0.8.1 to this one, then offline. Icons are fetched again. */
  async from_0_8_1({ p, html, script, icon, worker, oldWorker, load, version, keeps, keptText, offline }) {
    worker(oldWorker)
    script('one'); html('one'); icon('old icon')
    await load()
    await p.until('navigator.serviceWorker.controller', 'the service worker')
    await p.until(async () => await keptText('icon.png') === 'old icon', 'the icon to be kept')
    worker()
    script('two'); html('two'); icon('new icon')
    await load()
    assert.equal(await version(), 'two')
    await keeps('two')
    await p.until(async () => await keptText('icon.png') === 'new icon', 'the new icon', 5000)
    await offline()
    await load()
    assert.equal(await version(), 'two')
  },
}
