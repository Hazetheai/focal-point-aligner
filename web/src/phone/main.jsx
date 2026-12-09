import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { initTheme } from '../theme.js'
import PhoneApp from './PhoneApp.jsx'
import './phone.css'

initTheme()

if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => { navigator.serviceWorker.register('/sw.js').catch(() => {}) })
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <PhoneApp />
  </StrictMode>,
)
