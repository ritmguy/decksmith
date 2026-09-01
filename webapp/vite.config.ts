import { defineConfig } from 'vite'
import { svelte } from '@sveltejs/vite-plugin-svelte'

// Build straight into web/dist, where FastAPI serves the SPA -- the same
// frontend-builds-into-backend layout smartclaw uses.
export default defineConfig({
  plugins: [svelte()],
  build: { outDir: '../web/dist', emptyOutDir: true },
  server: { proxy: { '/api': 'http://127.0.0.1:8811', '/static': 'http://127.0.0.1:8811' } },
})
