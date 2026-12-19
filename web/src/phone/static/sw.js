// Focal Point Aligner (phone): works offline. The page is fetched fresh when online
// (so a new deploy arrives), from the cache otherwise; hashed assets are cache-first.
// Paths are relative to this file, so the app works at a site's root (Netlify) and in a
// sub-folder (GitHub Pages: /focal-point-aligner/).
const CACHE = 'fpa-phone-v2'
const ROOT = new URL('./', self.location).href

async function precache() {
  const cache = await caches.open(CACHE)
  const res = await fetch(ROOT, { cache: 'reload' })
  await cache.put(ROOT, res.clone())
  const html = await res.text()
  const assets = [...html.matchAll(/(?:src|href)="([^"#:]+)"/g)].map((m) => new URL(m[1], ROOT).href)
  await Promise.all(assets.map((u) => cache.add(u).catch(() => {})))
}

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
    // Network first (3 s), then the cached page.
    event.respondWith((async () => {
      const cache = await caches.open(CACHE)
      try {
        const res = await Promise.race([
          fetch(req),
          new Promise((_, reject) => setTimeout(() => reject(new Error('slow')), 3000)),
        ])
        if (res.ok) cache.put(ROOT, res.clone())
        return res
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
