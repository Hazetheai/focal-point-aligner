import { Component, StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { initTheme } from '../theme.js'
import PhoneApp from './PhoneApp.jsx'
import './phone.css'

initTheme()

if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => { navigator.serviceWorker.register('./sw.js').catch(() => {}) })
}

/** An error anywhere would leave a blank page: show what went wrong and a way back instead. */
class Crash extends Component {
  constructor(props) {
    super(props)
    this.state = { error: null }
  }

  static getDerivedStateFromError(error) {
    return { error }
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children
    return (
      <div className="crash" role="alert">
        <h1>Something went wrong</h1>
        <p>Your sets are safe: they are kept in the app. Reload to carry on.</p>
        <pre>{String(error?.message || error)}</pre>
        <button type="button" className="primary" onClick={() => window.location.reload()}>Reload</button>
      </div>
    )
  }
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <Crash>
      <PhoneApp />
    </Crash>
  </StrictMode>,
)
