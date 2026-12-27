// The phone page's service worker: node offline.mjs <scenario> <site url> <site folder> <server pid>
import assert from 'node:assert/strict'
import { writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { main, openBrowser, sleep } from './driver.mjs'

const [, , , SITE, FOLDER, PID] = process.argv

const page = (name) => writeFileSync(join(FOLDER, 'index.html'), `<!doctype html><body><div id="root"><i></i></div><script src="./assets/${name}.js"></script>`)
const script = (name) => writeFileSync(join(FOLDER, 'assets', `${name}.js`), `document.body.dataset.version = '${name}'`)

async function setup() {
  const p = await openBrowser({ width: 390, height: 844, mobile: true })
  const version = () => p.js('document.body?.dataset.version || "blank"')
  return { p, version }
}

const scenarios = {
  async half_update({ p, version }) {
    await p.go(SITE)
    await p.until('navigator.serviceWorker.controller', 'the service worker')
    assert.equal(await version(), 'one')
    page('two') // published, but its script does not arrive
    await p.go(SITE)
    await sleep(500)
    script('three')
    page('three') // a whole update
    await p.go(SITE)
    await p.until('document.body?.dataset.version === "three"', 'the new version')
    await sleep(500)
    page('four')
    await p.go(SITE)
    await sleep(500)
    process.kill(Number(PID))
    await sleep(500)
    await p.go(SITE)
    await sleep(500)
    assert.equal(await version(), 'three', 'offline, the page is blank after an update that did not arrive whole')
    const kept = await p.js(`caches.keys().then((k) => caches.open(k[0])).then((c) => c.keys()).then((r) => r.map((x) => x.url.split('/').pop()))`)
    assert.deepEqual(kept.filter((n) => n.endsWith('.js')), ['three.js'], 'files of old versions pile up')
  },
}

await main(scenarios, setup)
