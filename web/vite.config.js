import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// FPA_API_PORT / FPA_WEB_PORT let a second copy run beside one already on 8765 / 5173.
const api = `http://127.0.0.1:${process.env.FPA_API_PORT || 8765}`
const webPort = Number(process.env.FPA_WEB_PORT || 5173)

// `vite build --mode phone-check` (npm run build:phone-check): only phone-check.html, a standalone
// page that tests a phone's browser for a phone version, into dist-phone-check/index.html for static hosting.
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  clearScreen: false,
  ...(mode === 'phone-check' && {
    // Hosts serve / from index.html; the Home Screen app starts at /.
    plugins: [react(), {
      name: 'phone-check-index',
      enforce: 'post',
      generateBundle(_, bundle) {
        const page = bundle['phone-check.html']
        if (!page) return
        delete bundle['phone-check.html']
        this.emitFile({ type: 'asset', fileName: 'index.html', source: page.source })
      },
    }],
    publicDir: 'src/phone-check/static',
    build: {
      outDir: 'dist-phone-check',
      emptyOutDir: true,
      rollupOptions: { input: { phoneCheck: 'phone-check.html' } },
    },
  }),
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
