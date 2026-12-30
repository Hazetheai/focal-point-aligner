// Minimal store-only zip writer (photos are already compressed, so storing is as small
// as deflating and much faster on a phone). UTF-8 names; no ZIP64, so < 4 GB in all.
// Blobs (photos, clips) go in as they are, so a big set is never copied into memory.

// The checksum takes 16 bytes at a time. An iPhone can run this without the browser's fast compiler: byte
// by byte, a set of 1 GB took a minute and a half there. Signed numbers, which stay whole numbers in Safari.
const TABLES = Array.from({ length: 16 }, () => new Int32Array(256))
{
  for (let n = 0; n < 256; n += 1) {
    let c = n
    for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    TABLES[0][n] = c
  }
  for (let n = 0; n < 256; n += 1) {
    for (let k = 1; k < 16; k += 1) TABLES[k][n] = (TABLES[k - 1][n] >>> 8) ^ TABLES[0][TABLES[k - 1][n] & 0xff]
  }
}
const [T0, T1, T2, T3, T4, T5, T6, T7, T8, T9, T10, T11, T12, T13, T14, T15] = TABLES

export function crc32(bytes, crc = 0) {
  let c = ~crc
  let i = 0
  const start = Math.min(bytes.length, -bytes.byteOffset & 3) // whole words begin here
  for (; i < start; i += 1) c = T0[(c ^ bytes[i]) & 0xff] ^ (c >>> 8)
  const count = ((bytes.length - i) >> 4) << 2
  const words = count ? new Int32Array(bytes.buffer, bytes.byteOffset + i, count) : []
  for (let w = 0; w < words.length; w += 4) {
    const p = words[w] ^ c
    const q = words[w + 1]
    const r = words[w + 2]
    const s = words[w + 3]
    c = T15[p & 0xff] ^ T14[(p >>> 8) & 0xff] ^ T13[(p >>> 16) & 0xff] ^ T12[p >>> 24]
      ^ T11[q & 0xff] ^ T10[(q >>> 8) & 0xff] ^ T9[(q >>> 16) & 0xff] ^ T8[q >>> 24]
      ^ T7[r & 0xff] ^ T6[(r >>> 8) & 0xff] ^ T5[(r >>> 16) & 0xff] ^ T4[r >>> 24]
      ^ T3[s & 0xff] ^ T2[(s >>> 8) & 0xff] ^ T1[(s >>> 16) & 0xff] ^ T0[s >>> 24]
  }
  for (i += words.length * 4; i < bytes.length; i += 1) c = T0[(c ^ bytes[i]) & 0xff] ^ (c >>> 8)
  return ~c >>> 0
}

function dosDateTime(date) {
  const d = date instanceof Date ? date : new Date()
  const time = (d.getHours() << 11) | (d.getMinutes() << 5) | (Math.floor(d.getSeconds() / 2))
  const day = ((Math.max(1980, d.getFullYear()) - 1980) << 9) | ((d.getMonth() + 1) << 5) | d.getDate()
  return [time, day]
}

const CHUNK = 8 << 20

/** { part, size, crc }: a Blob stays a Blob (read in chunks for the CRC, never whole: clips are big). */
async function prepare(data, onBytes) {
  if (typeof data === 'string') data = new TextEncoder().encode(data)
  if (data instanceof ArrayBuffer) data = new Uint8Array(data)
  if (data instanceof Uint8Array) return { part: data, size: data.length, crc: crc32(data) }
  let crc = 0
  for (let at = 0; at < data.size; at += CHUNK) {
    crc = crc32(new Uint8Array(await data.slice(at, at + CHUNK).arrayBuffer()), crc)
    onBytes?.(Math.min(CHUNK, data.size - at))
  }
  return { part: data, size: data.size, crc }
}

/**
 * entries: [{ name: 'Set/IMG_1.jpeg', data: Blob | Uint8Array | string, date? }]
 * Returns a Blob (application/zip). onProgress(done, total) in bytes of the Blobs, as they are read.
 */
export async function makeZip(entries, onProgress) {
  const parts = []
  const central = []
  let offset = 0
  const enc = new TextEncoder()
  const total = entries.reduce((n, { data }) => n + (data instanceof Blob ? data.size : 0), 0)
  let done = 0
  const onBytes = (n) => { done += n; onProgress?.(done, total) }
  for (let i = 0; i < entries.length; i += 1) {
    const { name, data, date } = entries[i]
    const { part, size, crc } = await prepare(data, onBytes)
    if (offset + 30 + size > 0xffffffff) throw new Error('This set is too large for one zip (over 4 GB)')
    const nameBytes = enc.encode(name)
    const [time, day] = dosDateTime(date)
    const local = new DataView(new ArrayBuffer(30))
    local.setUint32(0, 0x04034b50, true)
    local.setUint16(4, 20, true)
    local.setUint16(6, 0x0800, true) // names are UTF-8
    local.setUint16(8, 0, true) // stored
    local.setUint16(10, time, true)
    local.setUint16(12, day, true)
    local.setUint32(14, crc, true)
    local.setUint32(18, size, true)
    local.setUint32(22, size, true)
    local.setUint16(26, nameBytes.length, true)
    local.setUint16(28, 0, true)
    parts.push(local.buffer, nameBytes, part)

    const cd = new DataView(new ArrayBuffer(46))
    cd.setUint32(0, 0x02014b50, true)
    cd.setUint16(4, 20, true)
    cd.setUint16(6, 20, true)
    cd.setUint16(8, 0x0800, true)
    cd.setUint16(10, 0, true)
    cd.setUint16(12, time, true)
    cd.setUint16(14, day, true)
    cd.setUint32(16, crc, true)
    cd.setUint32(20, size, true)
    cd.setUint32(24, size, true)
    cd.setUint16(28, nameBytes.length, true)
    cd.setUint32(42, offset, true)
    central.push(cd.buffer, nameBytes)

    offset += 30 + nameBytes.length + size
  }
  const cdSize = central.reduce((n, p) => n + (p.byteLength ?? p.length), 0)
  const end = new DataView(new ArrayBuffer(22))
  end.setUint32(0, 0x06054b50, true)
  end.setUint16(8, entries.length, true)
  end.setUint16(10, entries.length, true)
  end.setUint32(12, cdSize, true)
  end.setUint32(16, offset, true)
  return new Blob([...parts, ...central, end.buffer], { type: 'application/zip' })
}
