import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// FPA_API_PORT / FPA_WEB_PORT let a second copy run beside one already on 8765 / 5173.
const api = `http://127.0.0.1:${process.env.FPA_API_PORT || 8765}`
const webPort = Number(process.env.FPA_WEB_PORT || 5173)

export default defineConfig({
  plugins: [react()],
  clearScreen: false,
  server: {
    port: webPort,
    strictPort: true,
    proxy: {
      '/health': api,
      '/diagnostics': api,
      '/prefs': api,
      '/session': api,
      '/focal': api,
      '/framing': api,
      '/confirm': api,
      '/navigate': api,
      '/discard': api,
      '/duplicate': api,
      '/tags': api,
      '/montage': api,
      '/order': api,
      '/shift': api,
      '/mode': api,
      '/crop': api,
      '/previews': api,
      '/thumbs': api,
      '/reset': api,
      '/export': api,
      '/media': api,
      '/batch': api,
      '/workdir': api,
      '/import': api,
      '/arrange': api,
      '/video': api,
      '/dialog': { target: api, timeout: 600000 },
    },
  },
})
