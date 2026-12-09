// Port of tags.normalize_tag / parse_tags (Montage's montage.json tag rules).

const SEPARATORS = /[,;]/
const FORBIDDEN = /[()&|!]/

/** Lowercase, trimmed, inner whitespace as '_'. Throws for empty / Montage query characters. */
export function normalizeTag(raw) {
  const tag = String(raw).trim().toLowerCase().replace(/\s+/g, '_')
  if (!tag) throw new Error('Empty tag')
  if (FORBIDDEN.test(tag)) throw new Error(`A tag cannot contain ( ) & | !`)
  return tag
}

/** Normalized, sorted, unique tags from strings that may each hold several (`,` / `;`). */
export function parseTags(values) {
  const out = new Set()
  for (const value of values || []) {
    for (const part of String(value).split(SEPARATORS)) {
      if (part.trim()) out.add(normalizeTag(part))
    }
  }
  return [...out].sort()
}
