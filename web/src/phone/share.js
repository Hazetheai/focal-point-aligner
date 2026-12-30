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
