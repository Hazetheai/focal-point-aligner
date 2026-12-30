// What goes into one share sheet. Safari reads every shared file into memory, twice, before the sheet
// opens: with a set of 1 GB the page was closed by the iPhone (a white, then a black screen).

/** Per share sheet: bytes, and pictures. A set's zip over this is saved instead (share.js, saveFile). */
export const LIMITS = { bytes: 200 * 1024 * 1024, count: 20 }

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
