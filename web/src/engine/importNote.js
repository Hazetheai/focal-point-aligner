// What to say about picked files that did not make it into a set: which ones, why, what to do.

// Also right when the person only closed the picker: the page cannot tell the two apart.
export const NOTHING_ARRIVED = 'Nothing added. If you did choose photos, one may still be in iCloud: open them in Photos first, or save them to Files'

const NAMES_MAX = 3

const WHY = {
  // The file is empty or its bytes cannot be read: the phone did not hand it over.
  missing: (one) => `The iPhone did not hand ${one ? 'it' : 'them'} over, maybe because ${one ? 'it is' : 'they are'} still in iCloud: open ${one ? 'it' : 'them'} in Photos first, or save ${one ? 'it' : 'them'} to Files and choose ${one ? 'it' : 'them'} there`,
  format: (one) => `This phone cannot read ${one ? 'it' : 'them'}: save ${one ? 'it' : 'them'} as JPEG (a clip as MP4) and add that`,
}

/** Did the phone hand over the file's bytes? (An online-only photo can arrive empty or unreadable.) */
export async function arrived(file) {
  if (!file.size) return false
  try {
    return (await file.slice(0, 16).arrayBuffer()).byteLength > 0
  } catch {
    return false
  }
}

/** One message for `failed` = [{name, why: 'missing' | 'format' | a text}], or null. */
export function failedNote(failed) {
  if (!failed.length) return null
  const groups = new Map()
  for (const f of failed) groups.set(f.why, [...(groups.get(f.why) || []), f.name])
  const parts = [...groups].map(([why, names]) => {
    const more = names.length - NAMES_MAX
    const list = names.slice(0, NAMES_MAX).join(', ') + (more > 0 ? ` and ${more} more` : '')
    return `${list}. ${WHY[why] ? WHY[why](names.length === 1) : `Reason: ${why}`}`
  })
  return `${failed.length} could not be added: ${parts.join('. ')}`
}
