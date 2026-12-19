import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// FPA_API_PORT / FPA_WEB_PORT let a second copy run beside one already on 8765 / 5173.
const api = `http://127.0.0.1:${process.env.FPA_API_PORT || 8765}`
const webPort = Number(process.env.FPA_WEB_PORT || 5173)

// Standalone pages built on their own for static hosting (GitHub Pages, Netlify), each as index.html so a
// host serves it at / and the Home Screen app starts there:
//   --mode phone        (npm run build:phone)       phone.html → dist-phone/        the phone app
//   --mode phone-check  (npm run build:phone-check) phone-check.html → dist-phone-check/
const STANDALONE = {
  phone: { page: 'phone.html', outDir: 'dist-phone', publicDir: 'src/phone/static' },
  'phone-check': { page: 'phone-check.html', outDir: 'dist-phone-check', publicDir: 'src/phone-check/static' },
}

function standalone({ page, outDir, publicDir }) {
  return {
    plugins: [react(), {
      name: 'standalone-index',
      enforce: 'post',
      generateBundle(_, bundle) {
        const html = bundle[page]
        if (!html) return
        delete bundle[page]
        this.emitFile({ type: 'asset', fileName: 'index.html', source: html.source })
      },
    }],
    publicDir,
    base: './', // relative paths: served at a site's root (Netlify) or in a sub-folder (GitHub Pages)
    build: { outDir, emptyOutDir: true, rollupOptions: { input: { app: page } } },
  }
}

export default defineConfig(({ mode }) => ({
  plugins: [react()],
  clearScreen: false,
  ...(STANDALONE[mode] && standalone(STANDALONE[mode])),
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
}))
