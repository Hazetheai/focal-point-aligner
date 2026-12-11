// The computer this page runs on, for wording that differs (the Trash is the Recycle Bin on Windows).
export const IS_WINDOWS = typeof navigator !== 'undefined' && /Windows/i.test(navigator.userAgent || '')
export const TRASH = IS_WINDOWS ? 'Recycle Bin' : 'Trash'
