// Runs page scenarios side by side in one browser: node --experimental-websocket run.mjs <config.json>
// (tests/test_pages.py starts the engines, writes the config and reads one result a line).
//   config: { web, dist, chrome, media, work, engines: [port], scenarios: { desktop: [name], phone: [name], offline: [name] }, limit }
import { createReadStream, existsSync, readFileSync, statSync } from 'node:fs'
import { createServer, request } from 'node:http'
import { createRequire } from 'node:module'
import { extname, join, normalize, sep } from 'node:path'
import { pathToFileURL } from 'node:url'
import { openBrowser, sleep } from './driver.mjs'

const config = JSON.parse(readFileSync(process.argv[2], 'utf8'))

const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.svg': 'image/svg+xml', '.webmanifest': 'application/manifest+json' }

/** A folder on a port of its own (`wait()`: ms before the page itself is sent); what is not a file there goes to the engine, as in the development page. */
export function serve(folder, engine, wait = () => 0) {
  const server = createServer(async (req, res) => {
    const path = decodeURIComponent(new URL(req.url, 'http://x').pathname)
    if (path === '/' && wait()) await sleep(wait())
    const file = normalize(join(folder, path === '/' ? 'index.html' : path))
    if (file.startsWith(folder + sep) && existsSync(file) && statSync(file).isFile()) {
      res.writeHead(200, { 'Content-Type': TYPES[extname(file)] || 'application/octet-stream', 'Cache-Control': 'no-cache' })
      createReadStream(file).pipe(res)
      return
    }
    if (!engine) { res.writeHead(404).end(); return }
    const up = request({ host: '127.0.0.1', port: engine, path: req.url, method: req.method, headers: req.headers }, (r) => {
      res.writeHead(r.statusCode, r.headers)
      r.pipe(res)
    })
    up.on('error', () => { if (!res.headersSent) res.writeHead(502); res.end() })
    req.pipe(up)
  })
  return new Promise((ok, fail) => {
    server.once('error', fail)
    server.listen(0, '127.0.0.1', () => ok({
      url: `http://127.0.0.1:${server.address().port}`,
      stop: () => new Promise((r) => { server.close(r); server.closeAllConnections() }),
    }))
  })
}

/** Both pages as in development: React's strict mode runs effects twice there, and mistakes show. */
async function build() {
  process.env.NODE_ENV = 'development'
  const from = createRequire(join(config.web, 'package.json'))
  const load = (name) => import(pathToFileURL(from.resolve(name)).href)
  const [vite, react] = [await load('vite'), await load('@vitejs/plugin-react')]
  await vite.build({
    configFile: false, root: config.web, mode: 'development', logLevel: 'error', plugins: [react.default()],
    build: { outDir: config.dist, emptyOutDir: true, minify: false, rollupOptions: { input: { index: join(config.web, 'index.html'), phone: join(config.web, 'phone.html') } } },
  })
}

let browser = null
const servers = []
let ended = false
async function end(code) {
  if (ended) return
  ended = true
  await browser?.close().catch(() => browser.kill())
  await Promise.all(servers.map((s) => s.stop()))
  process.exit(code)
}
process.on('SIGINT', () => end(1))
process.on('SIGTERM', () => end(1))
process.on('exit', () => browser?.kill())
// The program that started this one is gone: its end of the pipe closes.
process.stdin.on('end', () => end(1)).on('error', () => end(1)).resume()
setTimeout(() => { console.error('The page scenarios took too long'); end(1) }, config.limit * 1000).unref()

async function runLane(queue, context) {
  for (let job = queue.shift(); job; job = queue.shift()) {
    const [kind, name, scenarios, setup] = job
    const t0 = Date.now()
    let error = null
    let ctx = null
    try {
      ctx = await setup(context)
      await scenarios[name](ctx)
    } catch (e) {
      error = `${e.stack || e}${ctx?.p.errors.length ? `\nErrors in the page:\n${ctx.p.errors.join('\n')}` : ''}`
    }
    if (error && config.shots) await ctx?.p.shot(join(config.shots, `${kind}-${name}.png`)).catch(() => {})
    await ctx?.done?.()
    await ctx?.p.close()
    console.log(JSON.stringify({ kind, name, error, seconds: (Date.now() - t0) / 1000 }))
  }
}

try {
  const wanted = Object.entries(config.scenarios).filter(([, names]) => names.length)
  const pages = wanted.some(([kind]) => kind !== 'offline')
  const queues = {}
  const jobs = async () => {
    for (const [kind, names] of wanted) {
      const { scenarios, setup } = await import(`./${kind}.mjs`)
      queues[kind] = names.map((name) => [kind, name, scenarios, setup])
    }
  }
  ;[browser] = await Promise.all([openBrowser(config.chrome), pages && !config.built && build(), jobs()])
  const lanes = []
  // The desktop page: one lane for each engine (an engine holds one open set). The phone needs none.
  for (const port of config.engines) {
    const site = await serve(config.dist, port)
    servers.push(site)
    lanes.push(runLane(queues.desktop || [], { browser, config, url: site.url, engine: `http://127.0.0.1:${port}` }))
  }
  const site = await serve(config.dist)
  servers.push(site)
  const rest = [...(queues.offline || []), ...(queues.phone || [])]
  for (let i = 0; i < config.phones; i += 1) lanes.push(runLane(rest, { browser, config, url: site.url, serve }))
  await Promise.all(lanes)
  await end(0)
} catch (e) {
  console.error(e.stack || e)
  await end(1)
}
