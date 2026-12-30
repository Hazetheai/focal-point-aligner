/** Opened from the Home Screen (else in a browser). */
export const fromHomeScreen = () => window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true

let savedUrl = null
/**
 * Save one file of any size: the browser writes it to disk piece by piece, where the share sheet takes it
 * into memory first. From the Home Screen the iPhone shows the file on a screen of its own (More… has
 * AirDrop, ✕ goes back); Safari puts it in Downloads. The address stays until the next file: that
 * screen reads from it.
 */
export function saveFile(file) {
  if (savedUrl) URL.revokeObjectURL(savedUrl)
  savedUrl = URL.createObjectURL(file)
  const a = document.createElement('a')
  a.href = savedUrl
  a.download = file.name
  document.body.append(a)
  a.click()
  a.remove()
}

/** Share files with the share sheet (Save to Photos, AirDrop…); download where that is missing. */
export async function shareFiles(files, title) {
  try {
    if (navigator.canShare?.({ files })) {
      await navigator.share({ files, title })
      return 'shared'
    }
  } catch (e) {
    // Safari gives a file it could not read the same name as a sheet that was closed.
    if (e?.name === 'AbortError' && /reading files/i.test(e.message)) throw new Error('the phone could not read the files. Close other apps and try again')
    if (e?.name === 'AbortError') return 'cancelled'
    throw e
  }
  for (const f of files) {
    const a = document.createElement('a')
    a.href = URL.createObjectURL(f)
    a.download = f.name
    document.body.append(a)
    a.click()
    a.remove()
    setTimeout(() => URL.revokeObjectURL(a.href), 10000)
  }
  return 'downloaded'
}
