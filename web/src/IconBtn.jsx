/** Compact icon action button — same size across Preview / Arrange / header. */
export function IconBtn({
  icon,
  title,
  label,
  className = 'secondary',
  pressed,
  selected,
  disabled,
  onClick,
  type = 'button',
  ...rest
}) {
  return (
    <button
      type={type}
      className={`icon-btn ${className}`.trim()}
      title={title}
      aria-label={label || title}
      aria-pressed={pressed}
      aria-selected={selected}
      disabled={disabled}
      onClick={onClick}
      {...rest}
    >
      {icon}
    </button>
  )
}
