// Tags of the current photo (Montage's montage.json on the Mac): chips + an input, and
// the set's other tags as one-tap suggestions.
import { useMemo, useState } from 'react'
import { parseTags } from '../engine/tags.js'

export default function TagRow({ item, items, updateItem }) {
  const [text, setText] = useState('')
  const [error, setError] = useState('')
  const tags = useMemo(() => item.tags || [], [item.tags])
  const suggestions = useMemo(() => {
    const count = new Map()
    for (const it of items.values()) for (const t of it.tags || []) count.set(t, (count.get(t) || 0) + 1)
    return [...count.entries()].filter(([t]) => !tags.includes(t)).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, 8).map(([t]) => t)
  }, [items, tags])

  const add = (raw) => {
    try {
      const next = parseTags([...tags, raw])
      updateItem(item.id, { tags: next })
      setText('')
      setError('')
    } catch (e) {
      setError(e.message)
    }
  }
  const remove = (t) => updateItem(item.id, { tags: tags.filter((x) => x !== t) })

  return (
    <div className="tagrow">
      <div className="tag-chips" aria-label="Tags">
        {tags.map((t) => (
          <button key={t} type="button" className="tag on" title={`Remove the tag ${t}`} aria-label={`Remove the tag ${t}`} onClick={() => remove(t)}>
            {t} ×
          </button>
        ))}
        {!tags.length && suggestions.map((t) => (
          <button key={t} type="button" className="tag" title={`Add the tag ${t}`} aria-label={`Add the tag ${t}`} onClick={() => add(t)}>
            + {t}
          </button>
        ))}
      </div>
      <form className="tag-form" onSubmit={(e) => { e.preventDefault(); if (text.trim()) add(text) }}>
        <input value={text} onChange={(e) => { setText(e.target.value); setError('') }} placeholder="Add tag"
          aria-label="Add a tag" enterKeyHint="done" autoCapitalize="none" autoCorrect="off" spellCheck={false}
          className={error ? 'bad' : ''} title={error || 'Tags go to Montage with the set (separate several with commas)'} />
      </form>
    </div>
  )
}
