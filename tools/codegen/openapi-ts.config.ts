import { defineConfig } from '@hey-api/openapi-ts'

// Вход — схема, выгруженная бэкендом: `python -m app.cli.openapi`.
// Выход — frontend/src/api/gen: типы, SDK по operationId и fetch-клиент. Руками не править.
export default defineConfig({
  input: '../../openapi.json',
  output: {
    path: '../../frontend/src/api/gen',
    clean: true,
  },
  plugins: ['@hey-api/typescript', '@hey-api/sdk', '@hey-api/client-fetch'],
})
