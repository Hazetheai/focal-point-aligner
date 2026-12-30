// What goes into one share sheet. Safari reads every shared file into memory, twice, before the sheet
// opens: with a set of 1 GB the page was closed by the iPhone (a white, then a black screen).

/** Per share sheet: bytes, and pictures. */
export const LIMITS = { bytes: 200 * 1024 * 1024, count: 20 }

const pad = (n) => String(n).padStart(2, '0')

/**
 * The set's zip as files to share one after the other: `Set.zip`, or, when it is too large for one
 * share sheet, its bytes in a row as `Set at 2026-12-30 13.02.05.zip.001`, `.002`… (the common way to split a zip; the
 * desktop app reads them as one, and `cat` joins them). The time keeps the parts of two sends apart.
 */
export function zipParts(zip, name, { max = LIMITS.bytes, now = new Date() } = {}) {
  if (zip.size <= max) return [new File([zip], `${name}.zip`, { type: 'application/zip' })]
  const count = Math.ceil(zip.size / max)
  const day = [now.getFullYear(), pad(now.getMonth() + 1), pad(now.getDate())].join('-')
  const time = [now.getHours(), now.getMinutes(), now.getSeconds()].map(pad).join('.')
  const base = `${name} at ${day} ${time}.zip`
  return Array.from({ length: count }, (_, i) => new File(
    [zip.slice(i * max, (i + 1) * max)], `${base}.${String(i + 1).padStart(3, '0')}`, { type: 'application/octet-stream' }))
}

/** How many of `files` from `start` on go into the next share sheet (at least one). */
export function batchSize(files, start, { count = LIMITS.count, max = LIMITS.bytes } = {}) {
  let n = 0
  let bytes = 0
  while (start + n < files.length && n < count) {
    bytes += files[start + n].size
    if (n && bytes > max) break
    n += 1
  }
  return n
}
