import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

const BACKEND = 'http://127.0.0.1:8765'

export default defineConfig({
  plugins: [react()],
  build: {
    // The built UI is committed under web/static so the wheel needs no Node.
    outDir: '../static',
    emptyOutDir: true,
  },
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: './src/test/setup.ts',
  },
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': { target: BACKEND, changeOrigin: true },
      '/health': { target: BACKEND, changeOrigin: true },
    },
  },
})
