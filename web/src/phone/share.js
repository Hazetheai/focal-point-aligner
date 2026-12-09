/** Share files with the share sheet (Save to Photos, AirDrop…); download where that is missing. */
export async function shareFiles(files, title) {
  try {
    if (navigator.canShare?.({ files })) {
      await navigator.share({ files, title })
      return 'shared'
    }
  } catch (e) {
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
