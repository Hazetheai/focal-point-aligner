// Help mode (phone): tap the ? button, then anything on the screen, to learn what it does and
// what it would do right now. The explanation is the element's `data-help`, else the first rule
// below whose pattern matches its label; "Right now" is the nearest `data-help-now`, which each
// screen fills from its state (the set, the selected picture or pick, the clip on the lane).
import { useEffect, useState, useSyncExternalStore } from 'react'
import { Icon } from '../icons.jsx'
import { Btn } from './ui.jsx'

let on = false
const subs = new Set()
export function setHelpMode(v) {
  on = v
  for (const f of subs) f()
}
const subscribe = (cb) => { subs.add(cb); return () => subs.delete(cb) }
export const useHelpMode = () => useSyncExternalStore(subscribe, () => on)

const TOGGLE_ON = 'Help mode is on: tap anything to learn what it does (tap here to turn it off)'
const TOGGLE_OFF = 'Help mode: tap anything on the screen to learn what it does'

/** The ? button, in every screen's top bar. */
export function HelpButton() {
  const active = useHelpMode()
  return <Btn icon="help" label={active ? TOGGLE_ON : TOGGLE_OFF} pressed={active} data-help-toggle="" onClick={() => setHelpMode(!active)} />
}

// [pattern on the control's label, explanation]. More specific patterns first.
const RULES = [
  // home
  [/^Help mode/, 'Turns help mode on and off. While it is on, a tap explains instead of acting.'],
  [/^Open .*, a weave of/, 'Opens this weave. A weave is a set of its own, made of frames and runs picked from another set’s clips; its pictures share that set’s files.'],
  [/^Open (?!the weave|.*the set this weave)/, 'Opens the set: Focal to tap each subject, Preview to fine-tune, Arrange to order and play.'],
  [/rename, copy, archive or delete$/, 'Rename, copy, archive or delete this set. A set’s weaves are listed there too, and a weave shows the set it came from.'],
  [/^New set from Photos/, 'Pick photos and clips: they are copied into the app (your Photos library is not changed) as a new set.'],
  [/archived sets$/, 'Archived sets wait here, out of the way. Nothing in them is deleted; Unarchive brings one back.'],
  [/^Copy the set/, 'The copy has its own order, focal points, tags and weave picks, but shares the photo and clip files, so it takes almost no space. Change either without touching the other.'],
  [/^Archive:|^Take it out of the archive/, 'Moves the set to the Archive at the bottom of the list, or back. Nothing is deleted.'],
  [/^Delete the set/, 'Removes the set and its pictures from this app. Files a weave still uses stay for that weave. Your Photos library is never touched.'],
  [/^Open .*the set this weave picks from/, 'Opens the set whose clips this weave picks from.'],
  [/^Open the weave/, 'Opens this weave of the set: its picks are kept, so you carry on where you left off.'],
  [/^Start a new weave/, 'Starts another weave of this set, with no picks yet. The other weaves stay as they are.'],
  [/^(Light|Dark) theme/, 'Switches between the light and the dark look.'],
  // set
  [/^All sets/, 'Back to the list of sets. Changes are saved as you go.'],
  [/^Set name/, 'Tap to rename the set. On the Mac its folder gets this name.'],
  [/^Picture size/, 'The size every aligned picture is made at (and its shape). Change it any time: focal points stay.'],
  [/^Save, collage or send/, 'Save the aligned pictures or a video to Photos, make a collage, or send the set to the Mac as a zip (Add from phone there).'],
  [/^Focal:/, 'Tap the subject of each photo: that point lands in the same place in every aligned picture.'],
  [/^Preview: the aligned/, 'The aligned picture as it will be saved. Drag to move it, pinch to change the frame, flip it, or Place it on the canvas.'],
  [/^Arrange:/, 'The order the pictures play in. Original is never changed: a new order goes into a numbered slot.'],
  [/^Arrangement/, 'A saved order. Original is the order they were added in; 1 to 6 hold sorts and your own orders.'],
  [/^Sort by colour/, 'Sorts white, grey, black, then the colours of the rainbow, into a free numbered slot. Original stays as it is.'],
  [/^Reverse the order/, 'Turns the order around (lit while it is reversed). On Original it makes a new numbered slot.'],
  [/^Weave: change the picks/, 'Opens this weave’s editor: the clips on a lane, the picks in one row underneath.'],
  [/^Weave:/, 'Weave picks single frames and short runs from this set’s clips (and its photos) and lays them out in one row, in the order they play. The weave becomes a set of its own; this set is not changed.'],
  [/^Add photos/, 'Adds more photos or clips from your library to this set, at the end of every order.'],
  [/^Play the sequence/, 'Plays the pictures full screen in this order, at the player’s pace (a still with its own length keeps it).'],
  [/^Photo \d+/, 'Tap to choose it, double-tap to open it in Focal, press and hold then drag to move it.'],
  [/^(Previous|Next) photo$/, 'Goes to the previous or next picture in the order.'],
  [/^Photo \d+ of/, 'Where you are in the order.'],
  [/^Photo: tap the subject/, 'Tap the subject to set the focal point, drag to move it, pinch to make the frame bigger or smaller, double-tap to save and go to the next photo.'],
  [/^Duplicate: /, 'A copy right after this picture, in every order, with a focal point, frame, trim and tags of its own. It shares the file, so it takes no extra room (Undo in the message).'],
  [/^Remove this photo/, 'Takes it out of the set (Undo in the message). Your Photos library is not touched.'],
  [/^Overlay/, 'Lays the previous (left) or next (right) picture over this one, to line them up by eye. The further out, the stronger.'],
  [/over this one/, 'Shows the previous or next picture over this one, to line them up.'],
  [/^Flip/, 'Mirrors the picture. Saved with the picture, so exports are flipped too.'],
  [/^Fit:|^Fill size:|^1:1:|^Centre the picture/, 'Place presets: how big the picture sits on the canvas, and where.'],
  [/^Framing/, 'Fill covers the canvas with the picture, centred on the focal point. Place puts the picture anywhere on a see-through canvas.'],
  [/^Background/, 'What shows behind a placed picture where it does not cover the canvas.'],
  [/keyframe/i, 'Keyframes: the focal point and frame size at a moment in the clip. Between two keyframes the aligned picture moves smoothly from one to the next.'],
  [/^Start the clip here|^End the clip here/, 'In and Out: the part of the clip that is used. Exports and the player use only this part.'],
  [/^Frame \d+ of \d+; the trim/, 'The clip bar: drag to move the playhead. In and Out mark the part that is used.'],
  [/^More for this clip/, 'More for this clip: turn frames of it into still pictures.'],
  [/^Stills from this clip|^Choose frames and where the stills go/, 'Turns frames of the clip into still pictures in the set, every so many frames, placed where you choose.'],
  [/^The whole trim becomes stills/, 'Every so many frames of the trim become stills where the clip was; the clip leaves the set (Undo in the message).'],
  [/^Keep the clip’s timing/, 'On: each still lasts as long as the gap to the next one in the clip. Off: the player’s pace decides.'],
  [/^Keep the clip \(/, 'Keep the clip in the set as well as its stills.'],
  [/^Hold |^Own length|per picture/, 'How long a still stays on screen when the set plays, in frames at 60 fps. Left alone, the player’s pace decides.'],
  [/tag/i, 'Tags travel with the set to the Mac (montage.json), where Montage can find pictures by them.'],
  [/^Close the player|^Back to the player/, 'Closes the player; the picture it showed becomes the selected one.'],
  [/^(Previous|Next) picture$/, 'Steps through the pictures by hand.'],
  // weave
  [/^Leave the weave/, 'Back to the weave set. Your picks wait here, and Weave brings you back. Nothing is made until Done.'],
  [/^Play the weave full screen/, 'Plays the weave from the selected pick, full screen, at the player’s pace; runs at the clip’s own speed.'],
  [/^Done: make the weave/, 'Makes each pick: a still becomes a picture, a run (and every piece of a pattern) a short clip that shares the clip’s file. Done again after changes makes only what changed.'],
  [/^The clips you can pick frames from/, 'The source set’s clips. Tap one to show it on the lane.'],
  [/^Photos to put in between/, 'The source set’s photos. Tap one to put it into the weave as it is.'],
  [/^Open .*\(\d+:\d/, 'Shows this clip on the lane below, where you choose frames. The number is how many picks use it.'],
  [/in the next pattern$/, 'Tick two or more clips, then Pattern: they are woven by a rule, so many frames of each in turn, repeated.'],
  [/^Pattern from|^Tick the clips/, 'Makes a pattern from the ticked clips: one frame of each in turn, ten times over, each clip from its playhead. Change the rules in the panel.'],
  [/^Take/, 'Adds the frame under the playhead as a still, or the painted frames as a run, to the row below, after (or before) the selected pick.'],
  [/^Drag on the clip moves the playhead/, 'Dragging on the lane moves the playhead, to look for a frame.'],
  [/^Drag on the clip chooses frames/, 'Dragging on the lane paints a run of frames; Take adds them.'],
  [/^(Play|Pause) the clip/, 'Plays the clip on the lane from the playhead, at its own speed.'],
  [/^Zoom (in|out) on the clip/, 'Zooms the clip bar, down to single frames, around the playhead. Pinching the bar does the same; the thin line under it shows which part you see.'],
  [/^One frame (back|forward)/, 'Moves the playhead by a single frame. Then In or Out sets the trim exactly there.'],
  [/^Show the chosen part/, 'How long the part between In and Out is. Tap to fit it on the bar.'],
  [/^Zoom (in|out)/, 'Zooms the lane: in, down to single frames; out, more of the clip at once.'],
  [/^New picks go/, 'Where Take puts a new pick: after or before the selected one.'],
  [/^Tiles/, 'Tiles in the row all the same width, or as wide as they play.'],
  [/^\d+: pattern/, 'A pattern: clips woven by a rule, as one pick. Tap to select it: its rules show in the panel, and stripes on the lane show what it plays. Press and hold, then drag to move it. Its tile shows frames from across it.'],
  [/Press and hold, then drag to move/, 'A pick, in the order it plays. Tap to select it: its box on the lane turns white, drag the box to slip it, its ends to trim it. Press and hold, then drag to move it.'],
  [/^Drag to paint more frames/, 'Drag the amber edge to take more (or fewer) frames into this run.'],
  [/^Drag to hold longer/, 'Drag the amber edge to make this still stay longer.'],
  [/^Loop the pattern|^Loop this run|^Stop the loop/, 'Plays it over and over in the preview, to judge it. The first round of a pattern can stutter while frames are read.'],
  [/^Show this pick in its clip/, 'Opens the clip this pick comes from on the lane, with the playhead on the pick.'],
  [/^Delete this (pick|pattern)/, 'Takes it out of the weave. Undo in the message brings it back.'],
  [/^Length in frames|^One frame (shorter|longer)/, 'How many frames of the clip this run plays.'],
  [/[Ss]tills apart|^Frames between the stills|^(Fewer|More) frames between the stills/, 'For Split: every how many frames a still is taken from the run.'],
  [/How long the stills hold|player’s pace|clip’s timing/, 'Split stills hold for the player’s pace, or keep the clip’s timing (each lasts until the next).'],
  [/^Split this run/, 'Turns the run into separate stills, every so many frames.'],
  [/^Break apart/, 'Turns the pattern into ordinary picks: you lose the rules, but can slip and trim each piece. Undo brings the pattern back.'],
  [/^Step \d+:/, 'A step of the pattern: each round, this clip plays its frames here. Tap to show the clip on the lane; its stripes are what the pattern plays from it.'],
  [/^One frame (fewer|more) from this clip|^Frames of .* in this step/, 'How many frames of this clip play in each round.'],
  [/step out of the pattern$/, 'Takes this step out of the pattern.'],
  [/^Add a step of/, 'Adds the clip on the lane as another step, from its playhead (up to six steps).'],
  [/^How many times the pattern repeats|^Repeat the pattern/, 'How many rounds the pattern plays. A pattern makes at most 300 pieces.'],
  [/^Carry on|^One clock/, 'Carry on: each clip picks up where it stopped last time, so it plays on unbroken between the others. One clock: all clips run on the same clock, like cutting between cameras; what a clip shows while another plays is passed over.'],
  [/^At its end a clip/, 'What happens when a clip runs out: it loops back to its start, the pattern stops, or that clip drops out and the others carry on.'],
  [/^Preview:/, 'The preview: the open clip at the playhead, or the selected pick, aligned as the weave will be.'],
  [/^Playhead|drag to move the playhead|^Lane|stripes/i, 'The lane: the open clip as a strip of frames. Coloured boxes are its picks; stripes show what a selected pattern plays.'],
]

function explain(el) {
  const name = el.getAttribute('aria-label') || el.getAttribute('title') || el.textContent.trim().replace(/\s+/g, ' ').slice(0, 90)
  let text = el.dataset?.help || ''
  if (!text) for (const [re, t] of RULES) if (re.test(name)) { text = t; break }
  const now = el.closest('[data-help-now]')?.dataset.helpNow || ''
  // Heading: the label up to its first ": " or " (" (labels here often explain themselves after it).
  let cut = name.search(/: | \(/)
  if (/^\d+$/.test(name.slice(0, cut))) cut = name.indexOf('. ') // "19: pattern canal1·tram ×9. Press…" 
  const head = cut > 0 && cut < 48 ? name.slice(0, cut) : name
  const rest = head === name ? '' : name.slice(cut).replace(/^: /, '').replace(/^ \((.*)\)$/, '$1')
  return { name: head, text: text || (rest ? rest.charAt(0).toUpperCase() + rest.slice(1) : ''), now }
}

const TARGET = '[data-help], [data-help-toggle], button, a, input, select, textarea, [role="button"], [role="tab"], [role="radio"], [role="checkbox"], [role="slider"], canvas[aria-label], img[aria-label], [aria-label], [title]'

/** The layer over the app while help mode is on (mounted fresh each time it is turned on). */
export function HelpLayer() {
  return useHelpMode() ? <HelpOverlay /> : null
}

/** A tap explains what is under it. */
function HelpOverlay() {
  const [shown, setShown] = useState(null) // {rect, name, text, now} or {screen, now}
  useEffect(() => {
    const key = (e) => { if (e.key === 'Escape') setHelpMode(false) }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  }, [])

  const tap = (e) => {
    if (e.target !== e.currentTarget) return
    e.preventDefault()
    const layer = e.currentTarget
    layer.style.pointerEvents = 'none'
    const hit = document.elementFromPoint(e.clientX, e.clientY)
    layer.style.pointerEvents = ''
    const el = hit?.closest(TARGET)
    if (el?.hasAttribute('data-help-toggle')) { setHelpMode(false); return }
    if (!el || el === document.body) {
      setShown({ screen: true, now: hit?.closest('[data-help-now]')?.dataset.helpNow || screenNow() })
      return
    }
    setShown({ rect: el.getBoundingClientRect(), ...explain(el) })
  }

  // Below or above the control, whichever has room; in a short (landscape) screen, beside it.
  const vw = window.innerWidth
  const vh = window.innerHeight
  let w = Math.min(340, vw - 16)
  let pos = { left: (vw - w) / 2, bottom: 16, maxHeight: vh / 2 } // the intro: low, out of the way of the top bar and lists
  if (shown?.rect) {
    const r = shown.rect
    const below = vh - r.bottom - 16
    const above = r.top - 16
    if (Math.max(below, above) >= 200) {
      const left = Math.max(8, Math.min(vw - w - 8, r.left + r.width / 2 - w / 2))
      pos = below >= above ? { left, top: r.bottom + 8, maxHeight: below } : { left, bottom: vh - r.top + 8, maxHeight: above }
    } else if (Math.max(r.left, vw - r.right) - 16 < 220) {
      pos = { left: (vw - w) / 2, top: 8, maxHeight: Math.max(120, Math.max(below, above) + 120) } // no room anywhere: over the screen's top
    } else {
      const leftRoom = r.left - 16
      const rightRoom = vw - r.right - 16
      w = Math.min(340, Math.max(leftRoom, rightRoom))
      pos = { top: 8, maxHeight: vh - 16, ...(rightRoom >= leftRoom ? { left: r.right + 8 } : { left: r.left - 8 - w }) }
    }
  }
  const info = shown || { screen: true, now: screenNow(), intro: true }
  return (
    <div className="help-layer" onPointerDown={tap} onClick={(e) => e.preventDefault()}>
      {shown?.rect && (
        <span className="help-ring" style={{ left: shown.rect.left - 3, top: shown.rect.top - 3, width: shown.rect.width + 6, height: shown.rect.height + 6 }} />
      )}
      <div className="help-bubble" role="dialog" aria-label="Help" style={{ ...pos, width: w }} onPointerDown={(e) => e.stopPropagation()}>
        {info.screen ? (
          <>
            <strong>{info.intro ? 'Help mode' : 'This screen'}</strong>
            {info.intro && <p>Tap anything to learn what it does. A tap explains instead of acting, until you tap ? again or Done.</p>}
          </>
        ) : (
          <>
            <strong>{info.name}</strong>
            {info.text && <p>{info.text}</p>}
          </>
        )}
        {info.now && <p className="help-now"><span>Right now</span> {info.now}</p>}
        <button type="button" className="secondary help-done" title="Leave help mode" aria-label="Leave help mode" onClick={() => setHelpMode(false)}>
          <Icon name="done" /> Done
        </button>
      </div>
    </div>
  )
}

const screenNow = () => document.querySelector('[data-help-now]')?.dataset.helpNow || ''
