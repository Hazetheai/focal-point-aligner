// Wording and first ticks of Add from phone (PhoneAdd.jsx). No React: tested with node.

export function plural(n, word) {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

export function sizeText(bytes) {
  return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`
}

export function partsOf({ photos, clips, voice }) {
  return [
    photos && plural(photos, 'photo'),
    clips && plural(clips, 'clip'),
    voice && plural(voice, 'voice recording'),
  ].filter(Boolean)
}

/** Everything of the newest day there is; older days wait to be ticked. */
export function defaultPicks({ days, zips }) {
  const newest = [...days, ...zips].reduce((a, x) => (x.day > a ? x.day : a), '')
  return {
    days: days.filter((d) => d.day === newest).map((d) => d.day),
    zips: zips.filter((z) => z.day === newest).map((z) => z.path),
  }
}

/** A weave's runs have no files of their own, so they are counted beside them. */
export const runsText = (r) => (r.runs ? `, ${plural(r.runs, 'run')} from its clips` : '')

/** The status line after adding: `{info}` or, when a file failed, `{error}`. */
export function phoneAddMessage(r) {
  const failed = r.failed || []
  const parts = []
  if (r.added.length) {
    const files = r.photos + r.clips + (r.zip_media || 0)
    parts.push(`Added ${r.added.join(', ')} from the phone: ${plural(files, 'file')}${runsText(r)}`)
  }
  if (r.voice) parts.push(`${plural(r.voice, 'voice recording')} in ${r.voice_folder}`)
  if (r.live) parts.push(`${plural(r.live, 'Live Photo movie')} left out`)
  const skipped = r.skipped || []
  if (skipped.length) parts.push(`skipped ${skipped.slice(0, 3).join(', ')}${skipped.length > 3 ? ` and ${skipped.length - 3} more` : ''}`)
  if (r.cancelled) parts.push(parts.length ? 'stopped before the rest' : 'Stopped; nothing was added')
  if (!failed.length) return { info: parts.join(' · ') || 'Nothing was added' }
  const more = failed.length > 3 ? ` and ${failed.length - 3} more` : ''
  return { error: [...parts, `Could not add ${failed.slice(0, 3).join('; ')}${more}`].join(' · ') }
}
