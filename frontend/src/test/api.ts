// Один общий мок сети: подменяем fetch и отвечаем по маршрутам API.
// Тесты проверяют экран через настоящий слой api.ts (unwrap, ApiError, тела запросов),
// а не через мок модуля — так видно и ошибки связи, и 401.
import { vi } from 'vitest'
import type { StopCategory } from '../api'
import * as fx from './fixtures'

export type ApiCall = {
  method: string
  path: string
  body: unknown
}

/** Ответ маршрута: тело уходит как JSON, статус по умолчанию 200. */
export type Reply = { status?: number; body?: unknown }

/** Бросить здесь исключение — значит оборвать сеть (fetch отклоняется). */
export type Handler = (call: ApiCall) => Reply

export type Api = {
  calls: ApiCall[]
  find: (pattern: string) => ApiCall[]
  last: (pattern: string) => ApiCall
  /** Поменять ответ маршрута по ходу теста (например, оживить «упавший» бэкенд). */
  set: (pattern: string, handler: Handler) => void
}

const recordIdOf = (call: ApiCall): string => call.path.split('/')[3] ?? ''

const defaultHandlers: Record<string, Handler> = {
  'GET /api/shifts': () => ({ body: fx.shiftList() }),
  'GET /api/shifts/:shiftId/summary': () => ({ body: fx.shiftSummary() }),
  'GET /api/shifts/:shiftId/timeline': () => ({ body: fx.timeline() }),
  'GET /api/shifts/:shiftId/stops': () => ({ body: fx.stops() }),
  'GET /api/shifts/:shiftId/slow-cycles': () => ({ body: fx.slowCycles() }),
  'GET /api/simulate': () => ({ body: { running: false } }),
  'GET /api/import/sources': () => ({ body: fx.importSources() }),
  'POST /api/import': () => ({ body: fx.importResult() }),
  'GET /api/stops/:recordId': (call) => ({ body: fx.stopCard(recordIdOf(call)) }),
  'POST /api/stops/:recordId/decision': (call) => {
    const body = call.body as { category: StopCategory; comment?: string | null; author?: string }
    return {
      body: fx.decisionResponse(recordIdOf(call), {
        category: body.category,
        comment: body.comment ?? undefined,
        author: body.author,
      }),
    }
  },
  'POST /api/stops/:recordId/note': (call) => {
    const body = call.body as { text: string; author?: string }
    return { body: fx.noteResponse(recordIdOf(call), body.text, body.author) }
  },
  'POST /api/stops/:recordId/classify': (call) => ({ body: fx.stopCard(recordIdOf(call)) }),
}

/** Шаблон маршрута вида `POST /api/stops/:recordId/decision` сверяем с настоящим путём. */
const matches = (pattern: string, call: ApiCall): boolean => {
  const [method, path] = pattern.split(' ')
  if (method !== call.method) return false
  const expected = path.split('/')
  const actual = call.path.split('/')
  if (expected.length !== actual.length) return false
  return expected.every((segment, index) => segment.startsWith(':') || segment === actual[index])
}

const readBody = async (request: Request): Promise<unknown> => {
  const contentType = request.headers.get('Content-Type') ?? ''
  if (!contentType.includes('application/json')) return null
  const text = await request.text()
  return text ? (JSON.parse(text) as unknown) : null
}

/**
 * Подменяет fetch на время теста. Переопределения задаются тем же ключом,
 * что и маршрут по умолчанию; vi.unstubAllGlobals вернёт настоящий fetch.
 */
export function stubApi(overrides: Record<string, Handler> = {}): Api {
  const handlers = { ...defaultHandlers, ...overrides }
  const calls: ApiCall[] = []

  const fakeFetch = vi.fn(async (input: RequestInfo | URL) => {
    const request = input instanceof Request ? input : new Request(input)
    const url = new URL(request.url)
    const call: ApiCall = {
      method: request.method,
      path: url.pathname,
      body: await readBody(request),
    }
    calls.push(call)

    const handler = handlers[Object.keys(handlers).find((key) => matches(key, call)) ?? '']
    if (!handler) throw new Error(`Неожиданный запрос в тесте: ${call.method} ${call.path}`)
    const reply = handler(call)
    return new Response(reply.body === undefined ? null : JSON.stringify(reply.body), {
      status: reply.status ?? 200,
      headers: { 'Content-Type': 'application/json' },
    })
  })

  vi.stubGlobal('fetch', fakeFetch)

  const find = (pattern: string) => calls.filter((call) => matches(pattern, call))

  return {
    calls,
    find,
    last: (pattern: string) => {
      const found = find(pattern)
      if (found.length === 0) throw new Error(`Запрос не отправлен: ${pattern}`)
      return found[found.length - 1]
    },
    set: (pattern, handler) => {
      handlers[pattern] = handler
    },
  }
}
