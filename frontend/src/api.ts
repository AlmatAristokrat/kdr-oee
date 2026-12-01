// Контракт с бэкендом. Типы генерируются из OpenAPI (`task gen`), руками не пишутся.
// Единственное исключение — WebSocket: он не описывается в OpenAPI, поэтому типы сообщений
// объявлены здесь и должны совпадать с app/api/events.py.

import { client } from './api/gen/client.gen'
import * as sdk from './api/gen'
import type { DecisionRequest, ImportResponse, LiveMetrics } from './api/gen'

export type {
  AiResultOut as AiResult,
  DecisionResponse,
  ImportIssueOut as ImportIssue,
  ImportResponse as ImportResult,
  ImportSourceOut as ImportSource,
  LiveMetrics,
  MachineAnalytics,
  MachineShiftItem,
  ShiftListItem,
  ShiftSummary,
  SlowCyclesResponse as SlowCycles,
  StopCard,
  StopListItem,
  Timeline,
  TimelineInterval,
} from './api/gen'

/** Категории причин — ровно те, что разрешает бэкенд (Literal в DecisionRequest). */
export type StopCategory = DecisionRequest['category']

export const CATEGORIES: StopCategory[] = [
  'поломка',
  'переналадка',
  'ожидание сырья',
  'иное',
]

/** Типы сокета: snapshot при подключении, event на каждое принятое событие. */
export type LiveEvent = {
  type: 'state' | 'cycle' | 'message' | 'note' | 'quality'
  machine_id: string
  shift_id: string
  time: string
  payload: Record<string, unknown>
}

export type SocketMessage =
  | { type: 'snapshot'; live: LiveMetrics }
  | { type: 'event'; event: LiveEvent; live: LiveMetrics }

/**
 * GET /api/health отдаёт свободную схему: поля описаны в backend/app/api/health.py.
 * Тип объявлен здесь, потому что в OpenAPI у ответа нет свойств.
 */
export type HealthInfo = {
  status?: string
  version?: string
  db?: string
  llm_provider?: string | null
  llm_model?: string | null
  llm_ready?: boolean
  embeddings_model?: string | null
  embeddings_ready?: boolean
}

const envBase = import.meta.env.VITE_API_URL as string | undefined
const envApiKey = import.meta.env.VITE_API_KEY as string | undefined
const fallbackBase = `${window.location.protocol}//${window.location.hostname}:8000`

// Пустая строка — тот же origin (nginx проксирует /api и /ws), undefined — локальная разработка.
export const API_BASE =
  envBase !== undefined ? envBase.replace(/\/$/, '') : fallbackBase

/** Адрес для подсказки об ошибке связи: пустой `API_BASE` — это origin самого экрана (nginx). */
export const API_LABEL = API_BASE || window.location.origin

// Заголовок с ключом уходит во все запросы, только если ключ задан при сборке.
// Пустое значение — защита на бэкенде выключена (демо, тесты, жюри) и заголовка нет вовсе.
client.setConfig({
  baseUrl: API_BASE,
  ...(envApiKey ? { headers: { 'X-API-Key': envApiKey } } : {}),
})

export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

type Result<T> = {
  data?: T
  error?: unknown
  response?: Response
}

/** Ответ SDK → данные или ApiError. Без throwOnError клиент не бросает на HTTP-ошибках. */
async function unwrap<T>(pending: Promise<Result<T>>): Promise<T> {
  const unreachable = () =>
    new ApiError(`Нет связи с сервером OEE (${API_LABEL}). Проверьте, что бэкенд запущен.`, 0)
  let result: Result<T>
  try {
    result = await pending
  } catch {
    throw unreachable()
  }
  if (result.error !== undefined) {
    // Клиент не бросает на обрыве сети, а возвращает ошибку без ответа сервера.
    if (!result.response) throw unreachable()
    const detail = (result.error as { detail?: string } | undefined)?.detail
    const status = result.response?.status ?? 0
    throw new ApiError(detail ?? `Ошибка запроса (${status})`, status)
  }
  return result.data as T
}

export const fetchShifts = () => unwrap(sdk.listShifts())

/** Сравнение станков: средние считаются по возвращённой странице смен. */
export const fetchMachineAnalytics = () => unwrap(sdk.getMachineAnalytics())

export const fetchHealth = () => unwrap<HealthInfo>(sdk.getHealth())

export const fetchSummary = (shiftId: string) =>
  unwrap(sdk.getShiftSummary({ path: { shift_id: shiftId } }))

export const fetchTimeline = (shiftId: string) =>
  unwrap(sdk.getShiftTimeline({ path: { shift_id: shiftId } }))

export const fetchStops = (shiftId: string) =>
  unwrap(sdk.listShiftStops({ path: { shift_id: shiftId } }))

export const fetchSlowCycles = (shiftId: string) =>
  unwrap(sdk.getSlowCycles({ path: { shift_id: shiftId } }))

export const importShift = (path: string) =>
  unwrap(sdk.importData({ body: { path } }))

/** Наборы CSV, которые сервер готов загрузить — экран не хардкодит пути. */
export const fetchImportSources = () => unwrap(sdk.listImportSources())

/** Загрузка файлами: у операции два content-type, multipart не попадает в схему — типизируем вручную. */
export const importFiles = (files: File[]) => {
  const form = new FormData()
  files.forEach((file) => form.append('files', file))
  return unwrap<ImportResponse>(
    client.post({ url: '/api/import', body: form }) as Promise<Result<ImportResponse>>,
  )
}

export const fetchStopCard = (recordId: string) =>
  unwrap(sdk.getStop({ path: { record_id: recordId } }))

/** Прогон эмулятора на сервере: кнопка «Play» в шапке. */
export const startSimulation = (shiftId: string, speed = 600) =>
  unwrap(sdk.startSimulation({ query: { shift_id: shiftId, speed } }))

export const fetchSimulationStatus = () => unwrap(sdk.getSimulationStatus())

export const classifyStop = (recordId: string, force = true) =>
  unwrap(sdk.classifyStop({ path: { record_id: recordId }, query: { force } }))

/** Метка автора, если мастер не ввёл имя: сервер пишет её в историю решений и заметок. */
export const DEFAULT_AUTHOR = 'мастер'

/** Ключ localStorage, где экран запоминает имя мастера между открытиями карточки. */
export const AUTHOR_STORAGE_KEY = 'kdr-oee:author'

/** Пустая строка и пробелы — не имя: отправляем метку по умолчанию. */
export const normalizeAuthor = (author?: string): string =>
  author?.trim() || DEFAULT_AUTHOR

export const saveDecision = (
  recordId: string,
  category: StopCategory,
  comment?: string,
  author?: string,
) =>
  unwrap(
    sdk.decideStop({
      path: { record_id: recordId },
      body: {
        category,
        comment: comment?.trim() || undefined,
        author: normalizeAuthor(author),
      },
    }),
  )

/** Заметка мастера с экрана: сервер сам привязывает её к интервалу STOP и пересчитывает ИИ. */
export const saveStopNote = (recordId: string, text: string, author?: string) =>
  unwrap(
    sdk.addStopNote({
      path: { record_id: recordId },
      body: { text: text.trim(), author: normalizeAuthor(author) },
    }),
  )

export function socketUrl(shiftId: string): string {
  const url = new URL(API_BASE, window.location.href)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  url.pathname = `/ws/shifts/${encodeURIComponent(shiftId)}`
  url.search = ''
  return url.toString()
}
