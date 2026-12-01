import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// Тесты экрана смены: поведение проверяем в jsdom через Testing Library.
// Отдельный конфиг, чтобы `vite build` собирал только прод-код и не знал о тестах.
export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    restoreMocks: true,
    clearMocks: true,
    // fetch/WebSocket в тестах подменяются через vi.stubGlobal — после теста возвращаем исходные
    unstubGlobals: true,
  },
})
