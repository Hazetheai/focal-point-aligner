// Focal Point Aligner (phone): works offline. The page is fetched fresh when online
// (so a new deploy arrives), from the cache otherwise; hashed assets are cache-first.
// Paths are relative to this file, so the app works at a site's root (Netlify) and in a
// sub-folder (GitHub Pages: /focal-point-aligner/).
const CACHE = 'fpa-phone-v2'
const ROOT = new URL('./', self.location).href

/**
 * Keep a page for offline use: its files first, the page last, so a version that did not
 * arrive whole never replaces the one that works. Then the files of older versions go.
 * Icons and the like keep their names between versions: `fresh` fetches them again.
 */
async function keep(res, fresh = false) {
  const cache = await caches.open(CACHE)
  const html = await res.clone().text()
  const files = [...html.matchAll(/(?:src|href)="([^"#:]+)"/g)].map((m) => new URL(m[1], ROOT).href)
  await Promise.all(files.map(async (u) => {
    if (!(fresh && !u.includes('/assets/')) && await cache.match(u)) return
    await cache.add(u).catch((e) => { if (u.includes('/assets/')) throw e })
  }))
  await cache.put(ROOT, res)
  for (const { url } of await cache.keys()) if (url.includes('/assets/') && !files.includes(url)) await cache.delete(url)
}

const precache = async () => keep(await fetch(ROOT, { cache: 'reload' }), true)

self.addEventListener('install', (event) => {
  event.waitUntil(precache().then(() => self.skipWaiting()))
})

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  )
})

self.addEventListener('fetch', (event) => {
  const req = event.request
  const url = new URL(req.url)
  if (req.method !== 'GET' || url.origin !== self.location.origin) return
  if (req.mode === 'navigate') {
    // Network first (3 s), then the cached page; a page that comes later is kept for the next start.
    event.respondWith((async () => {
      const cache = await caches.open(CACHE)
      const page = fetch(req)
      event.waitUntil(page.then((res) => (res.ok ? keep(res.clone()) : null)).catch(() => {}))
      try {
        return await Promise.race([
          page,
          new Promise((_, reject) => setTimeout(() => reject(new Error('slow')), 3000)),
        ])
      } catch {
        return (await cache.match(ROOT)) || Response.error()
      }
    })())
    return
  }
  event.respondWith((async () => {
    const cache = await caches.open(CACHE)
    const hit = await cache.match(req)
    if (hit) return hit
    const res = await fetch(req)
    if (res.ok) cache.put(req, res.clone())
    return res
  })())
})
