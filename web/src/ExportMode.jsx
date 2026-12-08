import { EXPORT_MODES } from './exportMode.js'

/** Two-option switch (radio group). The chosen option is lit amber; In place also warns. */
export default function ExportModeSwitch({ mode, onChange, disabled, label = 'Where exports go' }) {
  return (
    <div className="mode-switch" role="radiogroup" aria-label={label}>
      {Object.entries(EXPORT_MODES).map(([key, m]) => {
        const Icon = m.icon
        const on = mode === key
        return (
          <button
            key={key}
            type="button"
            role="radio"
            aria-checked={on}
            className={`mode-option${on ? ' on' : ''}${key === 'in_place' ? ' in-place' : ''}`}
            title={m.title}
            aria-label={m.title}
            disabled={disabled}
            onClick={() => !on && onChange?.(key)}
          >
            <Icon /> <span>{m.label}</span>
          </button>
        )
      })}
    </div>
  )
}
