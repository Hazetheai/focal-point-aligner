// On-screen tour steps. `target` is a CSS selector; steps whose target is not on screen are
// skipped, unless they have no target (then the card shows in the middle).
import { TRASH } from './platform.js'

export const OPENER_TOUR = [
  {
    title: 'Welcome',
    body: 'Focal Point Aligner lines up photos and videos around the spot that matters in each one, then exports them at one size. This tour shows the start screen.',
  },
  {
    target: '[data-tour="workdir"]',
    title: 'Working directory',
    body: 'Everything you make is saved here: finished exports and your progress. Your original pictures are not changed, unless you choose Work in place.',
  },
  {
    target: '[data-tour="export-mode"]',
    title: 'Copies or in place',
    body: `Separate copies keeps your folders as they are and saves exports in the working directory. Work in place (red) is for tidying a folder for good: export replaces its pictures, numbered in your order, and the originals go to the ${TRASH}.`,
  },
  {
    target: '[data-tour="add-folders"]',
    title: 'Add folders',
    body: 'Pick folders of photos or videos from anywhere. Each becomes a set. On the desktop app you can also drop folders onto the window.',
  },
  {
    target: '[data-tour="add-urls"]',
    title: 'Download from links',
    body: 'Paste web links to pictures, or pick a text file of links. Each list becomes a new set.',
  },
  {
    target: '[data-tour="sets"]',
    title: 'Your sets',
    body: 'One row per folder: how many pictures, how many have a focal point, and whether it is exported. Click a row to open it.',
  },
  {
    target: '[data-tour="work-through"]',
    title: 'Work through',
    body: 'Opens each unfinished set in turn. Press Done in a set and the next one opens.',
  },
  {
    target: '[data-tour="help"]',
    title: 'Help is always here',
    body: 'The guide, this tour, and the help level: choose High to have every button explain itself as you point at it.',
  },
]

export const ALIGNER_TOUR = [
  {
    target: '.tabs',
    title: 'Three views of one picture',
    body: 'Original: choose the focal point. Preview: see and fine-tune the finished frame. Arrange: put the pictures in order. P and A switch between them.',
  },
  {
    target: '.stage',
    title: 'Click the spot that matters',
    body: 'That is the focal point. The white box shows what is kept; scroll to make it bigger or smaller. Enter saves and goes to the next picture, Space skips.',
  },
  {
    target: '.nav-dots',
    title: 'Progress',
    body: 'One square per picture: green has a focal point, amber is the one you are on. Click a square to jump there.',
  },
  {
    target: '.size-panel',
    title: 'Output size',
    body: 'The size of every exported picture, for example 16:9 for video or 1:1 for square posts. You can change it any time.',
  },
  {
    target: '.framing-panel',
    title: 'Fill or Place',
    body: 'Fill covers the whole frame. Place keeps the picture’s shape and lets you put it anywhere on a transparent background (F switches).',
  },
  {
    target: '.hotkeys',
    title: 'Shortcuts',
    body: 'The keys that work in this view. Click one, or press its key.',
  },
  {
    target: '[data-tour="export"]',
    title: 'Export',
    body: 'Writes the finished files into the set’s _aligned folder in your working directory, numbered in the Arrange order.',
  },
  {
    target: '[data-tour="done"]',
    title: 'Done',
    body: 'Back to your sets. Your progress is saved as you go.',
  },
]
