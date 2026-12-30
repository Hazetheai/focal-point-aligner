// Icons: 20×20 stroke drawings in currentColor, named by meaning. Same grid, stroke
// and vocabulary as the Animator web editor (TDXFrame), so the creative tools read as
// one family. Shown at --icon-size (16px) inside 32px controls.

const P = {
  play: <path d="M6 4.5v11l9-5.5z" fill="currentColor" stroke="none" />,
  pause: <path d="M5.5 4.5h3v11h-3zM11.5 4.5h3v11h-3z" fill="currentColor" stroke="none" />,
  help: <g><circle cx="10" cy="10" r="7" /><path d="M7.8 8a2.3 2.3 0 1 1 3.4 2c-.8.5-1.2.9-1.2 1.9M10 14.3v.2" /></g>,
  info: <g><circle cx="10" cy="10" r="7" /><path d="M10 9v5M10 6v.2" /></g>,
  sun: <g><circle cx="10" cy="10" r="3.2" /><path d="M10 2.5v2M10 15.5v2M2.5 10h2M15.5 10h2M4.7 4.7l1.4 1.4M13.9 13.9l1.4 1.4M4.7 15.3l1.4-1.4M13.9 6.1l1.4-1.4" /></g>,
  moon: <path d="M15.5 12A6.5 6.5 0 0 1 8 4.5a6.5 6.5 0 1 0 7.5 7.5z" />,
  // Wrap: navigation loops from the last item back to the first.
  wrap: <path d="M5 8a5 5 0 0 1 8.7-2.5L15 7M15 4v3h-3M15 12a5 5 0 0 1-8.7 2.5L5 13M5 16v-3h3" />,
  // Flip X: mirror across the horizontal axis (upside down).
  flipX: <g><path d="M2.5 10h15" strokeDasharray="2 2" /><path d="M5 7.5V3.5h10v4z" fill="currentColor" fillOpacity="0.3" /><path d="M5 12.5v4h10v-4z" /></g>,
  // Flip Y: mirror across the vertical axis (left ↔ right).
  flipY: <g><path d="M10 2.5v15" strokeDasharray="2 2" /><path d="M7.5 5H3.5v10h4z" fill="currentColor" fillOpacity="0.3" /><path d="M12.5 5h4v10h-4z" /></g>,
  commit: <path d="M4 10.5l4 4 8-9" />,
  left: <path d="M12 5l-5 5 5 5" />,
  right: <path d="M8 5l5 5-5 5" />,
  // One frame back / forward: a frame's edge and a step to it.
  frameBack: <g><path d="M12.5 5v10L6.5 10z" fill="currentColor" stroke="none" /><path d="M15.5 4.5v11" /></g>,
  frameForward: <g><path d="M7.5 5v10l6-5z" fill="currentColor" stroke="none" /><path d="M4.5 4.5v11" /></g>,
  zoomIn: <g><circle cx="8.5" cy="8.5" r="4.5" /><path d="M12 12l4.5 4.5M6.5 8.5h4M8.5 6.5v4" /></g>,
  zoomOut: <g><circle cx="8.5" cy="8.5" r="4.5" /><path d="M12 12l4.5 4.5M6.5 8.5h4" /></g>,
  duplicate: <path d="M4 4h8v8H4zM8 8h8v8H8zM12 10v4M10 12h4" />,
  // A clip (strip with play mark) becoming separate frames.
  stillsReplace: <g><path d="M2.5 3h15v5h-15z" /><path d="M8.7 4.3v2.4l2.2-1.2z" fill="currentColor" stroke="none" /><path d="M10 9.5v1.5" /><path d="M2.5 12.5h4v4h-4zM8 12.5h4v4H8zM13.5 12.5h4v4h-4z" /></g>,
  // Separate frames with options under them.
  stills: <g><path d="M2.5 3.5h4v4h-4zM8 3.5h4v4H8zM13.5 3.5h4v4h-4z" /><path d="M2.5 11.5h15M2.5 15.5h8" /><circle cx="13.5" cy="15.5" r="1.4" /></g>,
  // Export: frames leave the tool (tray with an arrow out).
  export: <path d="M10 3v9M6.5 6.5L10 3l3.5 3.5M4 11v5.5h12V11" />,
  // Done: leave the session (door with an arrow out).
  done: <path d="M11 3.5H4.5v13H11M8.5 10h9M14.5 7l3 3-3 3" />,
  folder: <path d="M2.5 5.5h5l1.5 2h8.5v8.5h-15z" />,
  folderOpen: <path d="M2.5 15.5V5h5l1.5 2h7v2M2.5 15.5l2.5-6.5h13l-2.5 6.5z" />,
  file: <path d="M5 2.5h6.5L15 6v11.5H5zM11.5 2.5V6H15" />,
  refresh: <path d="M15.5 8.5A6 6 0 1 0 15 13M15.5 4v4.5H11" />,
  download: <path d="M10 3v10M6 9.5l4 4 4-4M4 16.5h12" />,
  merge: <path d="M5 3v4c0 3 5 3 5 6v4M15 3v4c0 3-5 3-5 6M7.5 14.5L10 17l2.5-2.5" />,
  move: <path d="M3 10h12M11.5 6.5L15 10l-3.5 3.5M17.5 4v12" />,
  // Fix extension: file with a check, the name made to match its contents.
  fixExt: <g><path d="M5 2.5h6.5L15 6v4M11.5 2.5V6H15M5 2.5v15h5" /><path d="M11.5 15l2 2 4-4.5" /></g>,
  play2: <path d="M6 4.5v11l9-5.5z" fill="currentColor" stroke="none" />,
  close: <path d="M5 5l10 10M15 5L5 15" />,
  // Add from phone: a phone with an arrow leaving it (a set sent to the computer).
  // Trim: set the clip's In (start) / Out (end) at the playhead line.
  trimIn: <path d="M9 3.5H5.5v13H9M13 3.5v13" />,
  trimOut: <path d="M11 3.5h3.5v13H11M7 3.5v13" />,
  // Keyframe (diamond): add one at the playhead / remove the one there.
  keyframeAdd: <path d="M10 3.5l6.5 6.5-6.5 6.5L3.5 10zM10 7.5v5M7.5 10h5" />,
  keyframeRemove: <path d="M10 3.5l6.5 6.5-6.5 6.5L3.5 10zM7.5 10h5" />,
  // Hold: how long one still stays on screen in a sequence (hourglass).
  hold: <path d="M5.5 3h9M5.5 17h9M7 3v2.5L10 10l-3 4.5V17M13 3v2.5L10 10l3 4.5V17" />,
  phoneImport: <g><path d="M5 2.5h5.5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-13a1 1 0 0 1 1-1zM6.75 15h2" /><path d="M13.5 10h4M15.5 8l2 2-2 2" /></g>,
  // Add folder: folder with a plus.
  folderPlus: <g><path d="M2.5 15.5V5h5l1.5 2h8.5v8.5z" /><path d="M10 9.5v4M8 11.5h4" /></g>,
  // External source: chain link (the folder lives elsewhere and is only referenced).
  link: <path d="M8.5 11.5l3-3M7 9.5L5.2 11.3a2.5 2.5 0 0 0 3.5 3.5l1.8-1.8M13 10.5l1.8-1.8a2.5 2.5 0 0 0-3.5-3.5L9.5 7" />,
  // Recent: clock face.
  history: <g><circle cx="10" cy="10" r="7" /><path d="M10 6v4.2l2.8 1.8" /></g>,
  // Work through: play with a step bar (go set by set).
  playNext: <g><path d="M4.5 4.5v11l8-5.5z" fill="currentColor" stroke="none" /><path d="M15.5 4.5v11" /></g>,
  tools: <path d="M12.5 3.5a3.5 3.5 0 0 0-3.3 4.6L3.5 13.8a1.5 1.5 0 0 0 2.1 2.1l5.7-5.7a3.5 3.5 0 0 0 4.6-3.3l-2.1 2.1-2.1-.5-.5-2.1z" />,
  // Tag: a label with a hole (Montage tags in montage.json).
  tag: <g><path d="M3 3.5h6.5l7.5 7.5-6 6-8-7.5z" /><circle cx="6.5" cy="7" r="1.2" /></g>,
  // Add to all: a plus (give every selected item this tag).
  add: <path d="M10 4v12M4 10h12" />,
  // Arrange views
  viewOriginal: <g><path d="M3 4.5h14v11H3z" /><path d="M3 13l4-4 3 3 2-2 5 5" /></g>,
  viewAligned: <g><path d="M3 4.5h14v11H3z" /><path d="M10 7.5v5M7.5 10h5" /></g>,
  reverse: <path d="M4 7h12l-3-3M16 13H4l3 3" />,
  slot: <path d="M3.5 3.5h5v5h-5zM11.5 3.5h5v5h-5zM3.5 11.5h5v5h-5zM11.5 11.5h5v5h-5z" />,
  // Overlay of the previous / next neighbour in Preview
  overlayPrev: <g><path d="M7 5.5h10v9H7z" /><path d="M3 3.5h10v9" strokeOpacity="0.45" /><path d="M10.5 8l-2 2 2 2" /></g>,
  overlayNext: <g><path d="M3 5.5h10v9H3z" /><path d="M7 3.5h10v9" strokeOpacity="0.45" /><path d="M9.5 8l2 2-2 2" /></g>,
  overlayClear: <g><path d="M3.5 5.5h13v9h-13z" /><path d="M7.5 8l5 4M12.5 8l-5 4" /></g>,
  // AutoArrange methods
  arrangeColor: <g><circle cx="10" cy="10" r="6.5" /><path d="M10 3.5v13" /><path d="M10 3.5a6.5 6.5 0 0 1 0 13z" fill="currentColor" stroke="none" /></g>,
  arrangeDepth: <path d="M2.5 16.5L8 6l3.5 6 2-3 4 7.5zM8 6l1.7 3" />,
  arrangeLead: <g><path d="M3 5h5v5H3z" fill="currentColor" fillOpacity="0.35" /><path d="M12 5h5v5h-5zM3 13h5v3H3zM12 13h5v3h-5zM8 7.5h4" /></g>,
  arrangeFaces: <g><circle cx="10" cy="10" r="6.5" /><path d="M7.5 8.5v.2M12.5 8.5v.2M7 12.5c1.6 1.6 4.4 1.6 6 0" /></g>,
  arrangeManual: <path d="M7 9V4.5a1.3 1.3 0 0 1 2.6 0V9m0-1.5a1.3 1.3 0 0 1 2.6 0V9m0-.5a1.3 1.3 0 0 1 2.6 0v3.5c0 3-2 4.5-4.5 4.5S7 15 5.5 13L4 10.5a1.3 1.3 0 0 1 2.2-1.3L7 10.5" />,
  key: <path d="M10 3.5l6.5 6.5-6.5 6.5L3.5 10z" />,
  grid: <path d="M3 3h14v14H3zM7.7 3v14M12.3 3v14M3 7.7h14M3 12.3h14" />,
  more: <g fill="currentColor" stroke="none"><circle cx="5" cy="10" r="1.6" /><circle cx="10" cy="10" r="1.6" /><circle cx="15" cy="10" r="1.6" /></g>,
  chevron: <path d="M6 8l4 4 4-4" />,
  // Framing: Fill covers the whole canvas (the picture runs to every edge).
  framingFill: <g><path d="M2.5 4.5h15v11h-15z" /><path d="M2.5 13l4-4 3.5 3.5 2.5-2.5 5 5" /></g>,
  // Framing: Place puts the picture anywhere on a clear canvas (dashed edge).
  framingPlace: <g><path d="M2.5 4.5h15v11h-15z" strokeDasharray="2 1.6" /><path d="M5 7h6.5v5.5H5z" fill="currentColor" fillOpacity="0.3" /></g>,
  // Place presets: Fit (whole picture inside), Fill (covers), 1:1 (pixel for pixel), Center.
  placeFit: <g><path d="M2.5 4.5h15v11h-15z" /><path d="M6.5 4.5h7v11h-7z" fill="currentColor" fillOpacity="0.3" stroke="none" /><path d="M6.5 4.5v11M13.5 4.5v11" /></g>,
  placeFill: <g><path d="M5 6.5h10v7H5z" /><path d="M2 3.5h16v13H2z" fill="currentColor" fillOpacity="0.2" strokeDasharray="2 1.6" /></g>,
  placeActual: <path d="M5.5 7l1.8-1.2V14.5M13 7l1.8-1.2V14.5M10 8.6v.2M10 12v.2" />,
  placeCenter: <g><path d="M2.5 4.5h15v11h-15z" /><path d="M7 8h6v4H7z" fill="currentColor" fillOpacity="0.3" /><path d="M10 4.5v1.8M10 13.7v1.8M2.5 10h2M15.5 10h2" /></g>,
  // Trim: crop marks (mask the picture to a box).
  trim: <path d="M6 2.5V14h11.5M2.5 6H14v11.5" />,
  // Export as separate copies: the original stays, a new file is made beside it (filled).
  copies: <g><path d="M2.5 3.5h8v9.5h-8z" /><path d="M9.5 7h8v9.5h-8z" fill="currentColor" fillOpacity="0.3" /></g>,
  // Work in place: the file itself is replaced (picture with a turn-around arrow).
  inPlace: <g><path d="M2.5 4.5h15v11h-15z" /><path d="M13 9.2a3.2 3.2 0 1 0-.3 2.6M13.2 6.4v2.8h-2.8" /></g>,
  // Play the sequence: a film strip with a play mark (flip through the pictures in order).
  playSequence: <g><path d="M2.5 4.5h15v11h-15zM5.5 4.5v11M14.5 4.5v11" /><path d="M8.5 8v4l3.2-2z" fill="currentColor" stroke="none" /></g>,
  // Open in Montage: a stack of frames leaving for the player (box with an arrow out).
  openMontage: <g><path d="M9 4.5H3v11h11V11" /><path d="M5.5 12.5l3-3 2 2" /><path d="M11.5 3.5h5v5M16.5 3.5L10.5 9.5" /></g>,
  // Neighbours: the previous and next pictures beside, above and below, or hidden.
  neighborsBeside: <path d="M6.5 5.5h7v9h-7zM2.5 7h2.5v6H2.5M17.5 7H15v6h2.5" />,
  neighborsStacked: <path d="M5 6.5h10v7H5zM7 2.5v2.5h6V2.5M7 17.5V15h6v2.5" />,
  neighborsOff: <g><path d="M5 6.5h10v7H5z" /><path d="M2.5 7v6M17.5 7v6" strokeDasharray="1.5 1.5" strokeOpacity="0.5" /></g>,
  // Discarded items, and bringing one back.
  trash: <path d="M4 5.5h12M8 5.5v-2h4v2M5.5 5.5l1 11h7l1-11" />,
  // Sets (phone): put away in the archive / rename.
  archive: <g><path d="M3 4h14v3.5H3z" /><path d="M4.5 7.5v8.5h11V7.5M8 10.5h4" /></g>,
  rename: <g><path d="M3 15.5h4l8.5-8.5-4-4L3 11.5z" /><path d="M10 5l4 4" /></g>,
  restore: <path d="M5.5 8.5h7a4 4 0 0 1 0 8H9M8.5 5L5 8.5 8.5 12" />,
  // Weave (phone): picks from several clips in one row, like comping takes.
  weave: <g><path d="M2.5 5h6M11.5 5h6M2.5 10h3M8.5 10h9M2.5 15h9M14.5 15h3" /><path d="M8.5 3.5v3M11.5 3.5v3M5.5 8.5v3M11.5 13.5v3" /></g>,
  take: <g><path d="M3 5.5h14v9H3z" /><path d="M10 8v4M8 10h4" /></g>,
  scrub: <g><path d="M10 6v11.5" /><path d="M7 2.5h6L10 6z" fill="currentColor" /></g>,
  paint: <g><path d="M12.5 3.5l4 4-7.5 7.5H5v-4z" /><path d="M3 17.5h14" /></g>,
  split: <g><circle cx="5" cy="6" r="2.3" /><circle cx="5" cy="14" r="2.3" /><path d="M7 7.2l10 6.8M7 12.8l10-6.8" /></g>,
  insertBefore: <g><path d="M10 5h7v10h-7z" /><path d="M6 4v12M3 10h3" /></g>,
  insertAfter: <g><path d="M3 5h7v10H3z" /><path d="M14 4v12M14 10h3" /></g>,
  sizesEven: <path d="M2.5 6.5h4v7h-4zM8 6.5h4v7H8zM13.5 6.5h4v7h-4z" />,
  sizesTimed: <path d="M2.5 6.5h2v7h-2zM6 6.5h9v7H6zM16.5 6.5h1v7h-1z" />,
  clipTiming: <g><path d="M3 4h14v12H3z" /><path d="M6 4v12M14 4v12M3 8h3M3 12h3M14 8h3M14 12h3" /></g>,
  fullScreen: <path d="M3 7.5V3h4.5M12.5 3H17v4.5M17 12.5V17h-4.5M7.5 17H3v-4.5" />,
  find: <g><circle cx="8.5" cy="8.5" r="5" /><path d="M12.3 12.3L17 17" /></g>,
  rotate: <g><path d="M6 2.5h8v15H6z" /><path d="M2.5 10a7.5 7.5 0 0 1 5-7M17.5 10a7.5 7.5 0 0 1-5 7" /></g>,
  // Weave patterns: clips woven by a rule (steps repeated), and the rule's switches.
  pattern: <path d="M2.5 5.5h3v9h-3zM7.5 5.5h5v9h-5zM14.5 5.5h3v9h-3z" />,
  breakApart: <g><path d="M2.5 6.5h5v7h-5zM12.5 6.5h5v7h-5z" /><path d="M10 3v2M10 9v2M10 15v2" /></g>,
  carryOn: <g><path d="M3 7h11M3 13h11" /><path d="M12 5l3 2-3 2M12 11l3 2-3 2" /></g>,
  oneClock: <g><circle cx="10" cy="10" r="7" /><path d="M10 6v4l3 2" /></g>,
  endLoop: <g><path d="M4 8h9a3 3 0 0 1 0 6H7" /><path d="M9 12l-2 2 2 2" /></g>,
  endStop: <path d="M5.5 5.5h9v9h-9z" />,
  endSkip: <path d="M4 5l7 5-7 5zM14.5 5v10" />,
  check: <path d="M4 10l4 4 8-8" />,
}

export function Icon({ name, size = 16, className = '' }) {
  const p = P[name]
  if (!p) return null
  return (
    <svg
      className={`icon ${className}`.trim()}
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {p}
    </svg>
  )
}

const named = (name) => function NamedIcon(props) { return <Icon name={name} {...props} /> }

export const IconSun = named('sun')
export const IconMoon = named('moon')
export const IconInfo = named('info')
export const IconHelp = named('help')
export const IconPlay = named('play')
export const IconPause = named('pause')
export const IconWrap = named('wrap')
export const IconFlipX = named('flipX')
export const IconFlipY = named('flipY')
export const IconCommit = named('commit')
export const IconChevronLeft = named('left')
export const IconChevronRight = named('right')
export const IconZoomOut = named('zoomOut')
export const IconZoomIn = named('zoomIn')
export const IconDuplicate = named('duplicate')
export const IconStills = named('stills')
export const IconStillsReplace = named('stillsReplace')
export const IconExport = named('export')
export const IconDone = named('done')
export const IconViewOriginal = named('viewOriginal')
export const IconViewAligned = named('viewAligned')
export const IconSwap = named('reverse')
export const IconShowSlot = named('slot')
export const IconOverlayPrev = named('overlayPrev')
export const IconOverlayClear = named('overlayClear')
export const IconOverlayNext = named('overlayNext')
export const IconArrangeColor = named('arrangeColor')
export const IconArrangeDepth = named('arrangeDepth')
export const IconArrangeLead = named('arrangeLead')
export const IconArrangeFaces = named('arrangeFaces')
export const IconArrangeManual = named('arrangeManual')
export const IconFolder = named('folderOpen')
export const IconFile = named('file')
export const IconRefresh = named('refresh')
export const IconDownload = named('download')
export const IconMerge = named('merge')
export const IconMove = named('move')
export const IconFixExt = named('fixExt')
export const IconClose = named('close')
export const IconFolderPlus = named('folderPlus')
export const IconPhoneImport = named('phoneImport')
export const IconHold = named('hold')
export const IconLink = named('link')
export const IconHistory = named('history')
export const IconPlayNext = named('playNext')
export const IconTools = named('tools')
export const IconChevron = named('chevron')
export const IconOpenSet = named('right')
export const IconTag = named('tag')
export const IconAdd = named('add')
export const IconFramingFill = named('framingFill')
export const IconFramingPlace = named('framingPlace')
export const IconPlaceFit = named('placeFit')
export const IconPlaceFill = named('placeFill')
export const IconPlaceActual = named('placeActual')
export const IconPlaceCenter = named('placeCenter')
export const IconTrim = named('trim')
export const IconTrash = named('trash')
export const IconRestore = named('restore')
export const IconCopies = named('copies')
export const IconInPlace = named('inPlace')
export const IconPlaySequence = named('playSequence')
export const IconOpenMontage = named('openMontage')
export const IconNeighborsBeside = named('neighborsBeside')
export const IconNeighborsStacked = named('neighborsStacked')
export const IconNeighborsOff = named('neighborsOff')
