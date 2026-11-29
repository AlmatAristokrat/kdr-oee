import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    host: true,
  },
  build: {
    // three.js + drei живут в отдельном lazy-чанке сцены
    chunkSizeWarningLimit: 1100,
  },
})
