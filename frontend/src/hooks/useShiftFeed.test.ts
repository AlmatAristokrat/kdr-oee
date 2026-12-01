import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { OFFLINE_POLL_MS, useShiftFeed } from './useShiftFeed'
import { stubApi } from '../test/api'
import * as fx from '../test/fixtures'

/** Фейковый WebSocket: тест сам решает, когда канал открылся и когда оборвался. */
class FakeWebSocket {
  static instances: FakeWebSocket[] = []

  url: string
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  onclose: ((event: { code: number }) => void) | null = null
  closed = false

  constructor(url: string | URL) {
    this.url = String(url)
    FakeWebSocket.instances.push(this)
  }

  close() {
    this.closed = true
  }

  open() {
    this.onopen?.()
  }

  sendSnapshot() {
    this.onmessage?.({
      data: JSON.stringify({ type: 'snapshot', live: fx.liveMetrics() }),
    })
  }

  drop(code = 1006) {
    this.onclose?.({ code })
  }
}

/** Промотка таймеров с дождём микрозадач: промисы сети тоже должны завершиться. */
const tick = async (ms = 0) => {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
  })
}

const summaryCalls = (api: ReturnType<typeof stubApi>) =>
  api.find('GET /api/shifts/:shiftId/summary').length

beforeEach(() => {
  FakeWebSocket.instances = []
  vi.stubGlobal('WebSocket', FakeWebSocket as unknown as typeof WebSocket)
  vi.useFakeTimers()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('useShiftFeed', () => {
  it('читает смену, живёт по сокету и после обрыва честно опрашивает REST', async () => {
    const api = stubApi()
    const { result } = renderHook(() => useShiftFeed('S01'))
    await tick()

    expect(result.current.data?.summary.shift_id).toBe('S01')
    expect(result.current.feedStatus).toBe('connecting')

    const socket = FakeWebSocket.instances[0]
    expect(socket.url).toContain('/ws/shifts/S01')

    await act(async () => {
      socket.open()
    })
    expect(result.current.feedStatus).toBe('live')

    await act(async () => {
      socket.sendSnapshot()
    })
    expect(result.current.live?.produced).toBe(700)

    // тихая догрузка после фоновой классификации уже прошла — считаем дальше от неё
    await tick(3000)
    const before = summaryCalls(api)

    await act(async () => {
      socket.drop()
    })
    await tick()
    expect(result.current.feedStatus).toBe('offline')

    // пока сокет мёртв, цифры обновляет опрос раз в 5 секунд
    await tick(OFFLINE_POLL_MS)
    expect(summaryCalls(api)).toBe(before + 1)
    // к 5-й секунде уже идёт переподключение, но живым канал не считается
    expect(result.current.feedStatus).not.toBe('live')
    expect(FakeWebSocket.instances.length).toBeGreaterThan(1)
  })

  it('на 4404 показывает «Смена не найдена» и не запускает опрос', async () => {
    const api = stubApi()
    const { result } = renderHook(() => useShiftFeed('S01'))
    await tick()

    const socket = FakeWebSocket.instances[0]
    await tick(3000)
    const before = summaryCalls(api)

    await act(async () => {
      socket.drop(4404)
    })
    await tick()
    expect(result.current.feedStatus).toBe('missing')

    // 8-я секунда: тихая догрузка на 9-й ещё не наступила, значит прирост дал бы только опрос
    await tick(OFFLINE_POLL_MS)
    expect(summaryCalls(api)).toBe(before)
    expect(FakeWebSocket.instances).toHaveLength(1)
  })
})
