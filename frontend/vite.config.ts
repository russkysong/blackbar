import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    port: 23195,
    strictPort: true,
    proxy: {
      // Dev workflow: `vite dev` on :23195 talks to the FastAPI server on :23175.
      '/api': 'http://127.0.0.1:23175',
    },
  },
})
