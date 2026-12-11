// Port of arrange_auto.classify_dominant_color / sort_indices_by_color (the Color AutoArrange).
// Works on RGBA pixels (canvas ImageData), so it runs in the phone app and in node tests.
// HSV follows OpenCV's 8-bit COLOR_BGR2HSV (H 0–179, S and V 0–255, same integer tables), exactly as
// the desktop's arrange_auto.bgr_to_hsv8 does, so a set sorts the same on the phone, the Mac and the PC.

export const COLOR_BUCKETS = [
  ['red', 0],
  ['orange', 15],
  ['yellow', 30],
  ['green', 60],
  ['cyan', 90],
  ['blue', 120],
  ['purple', 150],
]

const SHIFT = 12
const SDIV = new Int32Array(256)
const HDIV = new Int32Array(256)
for (let i = 1; i < 256; i += 1) {
  SDIV[i] = Math.round((255 << SHIFT) / i)
  HDIV[i] = Math.round((180 << SHIFT) / (6 * i))
}
// The Mac's OpenCV saturation table is one lower at these values (checked against every diff/value
// pair); x86 builds (the PC) round them up, which is why the desktop keeps its own copy of the tables.
for (const i of [2, 4, 14, 18, 118, 209]) SDIV[i] -= 1

/** OpenCV RGB → HSV for one 8-bit pixel: [h, s, v]. */
export function hsv8(r, g, b) {
  const v = Math.max(r, g, b)
  const diff = v - Math.min(r, g, b)
  const s = (diff * SDIV[v] + (1 << (SHIFT - 1))) >> SHIFT
  let h
  if (v === r) h = g - b
  else if (v === g) h = b - r + 2 * diff
  else h = r - g + 4 * diff
  h = (h * HDIV[diff] + (1 << (SHIFT - 1))) >> SHIFT
  if (h < 0) h += 180
  return [h, s, v]
}

/**
 * Dominant colour of RGBA pixels: { label, key }. Whites, grays and blacks first by
 * lightness, then hue buckets in rainbow order (sort by key ascending).
 */
export function classifyColor(rgba) {
  const n = Math.floor(rgba.length / 4)
  if (!n) return { label: 'unknown', key: 999 }
  let white = 0
  let black = 0
  let gray = 0
  let whiteV = 0
  let sumV = 0
  let chroma = 0
  const hist = new Int32Array(180)
  for (let i = 0; i < n; i += 1) {
    const [h, s, v] = hsv8(rgba[i * 4], rgba[i * 4 + 1], rgba[i * 4 + 2])
    sumV += v
    const isWhite = v >= 200 && s <= 40
    const isBlack = v <= 40
    if (isWhite) { white += 1; whiteV += v }
    if (isBlack) black += 1
    if (s <= 35 && !isWhite && !isBlack) gray += 1
    if (s >= 50) { chroma += 1; hist[h] += 1 }
  }
  const lightness = sumV / n / 255
  if (white / n >= 0.35) return { label: 'mostly white', key: 1 - (white ? whiteV / white / 255 : 0) }
  if (black / n >= 0.35) return { label: 'mostly black', key: 100 + lightness }
  if (gray / n >= 0.45 || !chroma) return { label: 'mostly gray', key: 50 + lightness }
  let peak = 0
  for (let i = 1; i < 180; i += 1) if (hist[i] > hist[peak]) peak = i
  let best = 0
  let bestDist = 999
  COLOR_BUCKETS.forEach(([, centre], i) => {
    const d = Math.min(Math.abs(peak - centre), 180 - Math.abs(peak - centre))
    if (d < bestDist) { bestDist = d; best = i }
  })
  return { label: COLOR_BUCKETS[best][0], key: 200 + best * 10 + lightness }
}

/** Positions sorted by colour key (stable, like Python's sort). */
export function sortByColor(keys) {
  return keys.map((key, i) => [key, i]).sort((a, b) => a[0] - b[0] || a[1] - b[1]).map(([, i]) => i)
}
