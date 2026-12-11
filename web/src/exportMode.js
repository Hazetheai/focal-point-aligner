import { IconCopies, IconInPlace } from './icons.jsx'
import { TRASH } from './platform.js'

/** Where exports go. "copy": <workdir>/<set>_aligned, folders never change.
 *  "in_place": export replaces the files in each set's own folder (an archive). */
export const EXPORT_MODES = {
  copy: {
    label: 'Separate copies',
    short: 'Copies',
    icon: IconCopies,
    title: 'Separate copies: exports go to <set>_aligned in the working directory. Your pictures are never changed.',
  },
  in_place: {
    label: 'Work in place',
    short: 'In place',
    icon: IconInPlace,
    title: `Work in place: export replaces the files in each set's own folder, numbered 0000_name… in your order. Originals and discards go to the ${TRASH}.`,
  },
}

/** File name an item gets from an in-place export (matches aligner_core.in_place_names). */
export function inPlaceNames(images, isPlace) {
  const width = Math.max(4, String(Math.max(0, images.length - 1)).length)
  return images.map((im, i) => {
    const orig = im.original_name || im.filename
    const dot = orig.lastIndexOf('.')
    const stem = dot > 0 ? orig.slice(0, dot) : orig
    let ext = im.filename.slice(im.filename.lastIndexOf('.'))
    if (im.focal) {
      const place = isPlace(im)
      ext = im.media_kind === 'video' ? (place ? '.mov' : '.mp4') : (place ? '.png' : '.jpg')
    }
    return `${String(i).padStart(width, '0')}_${stem}${ext}`
  })
}
