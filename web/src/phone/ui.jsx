// Small shared pieces of the phone UI.
import { Icon } from '../icons.jsx'

/** Icon button: 44 px touch target, glyph + matching title / aria-label. */
export function Btn({ icon, label, className = '', pressed, children, ...rest }) {
  return (
    <button type="button" className={`btn ${className}`.trim()} title={label} aria-label={label}
      aria-pressed={pressed} {...rest}>
      <Icon name={icon} size={20} />
      {children}
    </button>
  )
}

export function Segmented({ value, options, onChange, label }) {
  return (
    <div className="segmented" role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <button key={o.value} type="button" role="radio" aria-checked={value === o.value}
          className={value === o.value ? 'on' : ''} title={o.title || o.label} aria-label={o.title || o.label}
          onClick={() => onChange(o.value)}>
          {o.icon && <Icon name={o.icon} size={18} />}
          {o.text && <span>{o.text}</span>}
        </button>
      ))}
    </div>
  )
}

export function Progress({ label, done, total, onCancel }) {
  return (
    <div className="progress-scrim" role="status" aria-live="polite">
      <div className="progress-box">
        <div>{label}{total ? ` · ${done}/${total}` : '…'}</div>
        <div className="progress-bar"><span style={{ width: `${total ? (100 * done) / total : 30}%` }} /></div>
        {onCancel && <button type="button" className="secondary" onClick={onCancel}>Cancel</button>}
      </div>
    </div>
  )
}

/** Bottom sheet over the app; tapping outside closes it. `footer` stays in view under the scrolling part. */
export function Sheet({ title, onClose, children, footer = null, full = false }) {
  return (
    <div className={`sheet-scrim${full ? ' full' : ''}`} onClick={onClose}>
      <section className={`sheet${full ? ' full' : ''}`} role="dialog" aria-label={title} onClick={(e) => e.stopPropagation()}>
        <header className="sheet-head">
          <h2>{title}</h2>
          <Btn icon="close" label="Close" onClick={onClose} />
        </header>
        <div className="sheet-body">{children}</div>
        {footer}
      </section>
    </div>
  )
}

/** The messages of useToast, the one with Undo lowest: it stays where it is when a note comes or goes. */
export function Toasts({ toasts }) {
  if (!toasts.length) return null
  return (
    <div className="toasts">
      {toasts.map((toast) => (
        <div key={toast.action ? 'undo' : 'note'} className={`toast${toast.quiet ? ' quiet' : ''}`} role="status">
          <span>{toast.text}</span>
          {toast.action && <button type="button" className="toast-action" onClick={toast.act}>{toast.action.label}</button>}
        </div>
      ))}
    </div>
  )
}
