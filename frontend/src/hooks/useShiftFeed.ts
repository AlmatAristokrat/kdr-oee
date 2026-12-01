import { useCallback, useEffect, useRef, useState } from 'react'
import {
  fetchSlowCycles,
  fetchStops,
  fetchSummary,
  fetchTimeline,
  socketUrl,
  type DecisionResponse,
  type LiveMetrics,
  type ShiftSummary,
  type SlowCycles,
  type SocketMessage,
  type StopListItem,
  type Timeline,
} from '../api'

export type FeedStatus = 'connecting' | 'live' | 'offline' | 'missing'

/** Пока сокет не в строю, тянем данные по REST: экран не должен замирать на устаревших цифрах. */
export const OFFLINE_POLL_MS = 5000

type ShiftData = {
  summary: ShiftSummary
  timeline: Timeline
  stops: StopListItem[]
  slowCycles: SlowCycles | null
}

export function useShiftFeed(shiftId: string | null) {
  const [data, setData] = useState<ShiftData | null>(null)
  const [live, setLive] = useState<LiveMetrics | null>(null)
  const [feedStatus, setFeedStatus] = useState<FeedStatus>('connecting')
  const [loading, setLoading] = useState(true)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [reasonVersion, setReasonVersion] = useState(0)

  const generation = useRef(0)
  const refreshRef = useRef<() => void>(() => {})

  const load = useCallback(
    async (gen: number, silent: boolean, quiet = false) => {
      if (!shiftId) return
      if (!quiet) {
        if (silent) setRefreshing(true)
        else setLoading(true)
      }
      try {
        const [summary, timeline, stops, slowCycles] = await Promise.all([
          fetchSummary(shiftId),
          fetchTimeline(shiftId),
          fetchStops(shiftId),
          fetchSlowCycles(shiftId).catch(() => null),
        ])
        if (gen !== generation.current) return
        setData({ summary, timeline, stops, slowCycles })
        setError(null)
      } catch (err) {
        if (gen !== generation.current) return
        setError(err instanceof Error ? err.message : 'Не удалось загрузить смену')
      } finally {
        if (gen === generation.current && !quiet) {
          setLoading(false)
          setRefreshing(false)
        }
      }
    },
    [shiftId],
  )

  useEffect(() => {
    if (!shiftId) {
      setLoading(false)
      setData(null)
      return
    }
    generation.current += 1
    const gen = generation.current
    setData(null)
    setLive(null)
    setError(null)
    setLoading(true)
    setFeedStatus('connecting')
    void load(gen, false)
    // Фоновая классификация ИИ может завершиться уже после первого чтения.
    const settleFast = window.setTimeout(() => {
      if (gen === generation.current) void load(gen, true, true)
    }, 3000)
    const settleSlow = window.setTimeout(() => {
      if (gen === generation.current) void load(gen, true, true)
    }, 9000)
    return () => {
      window.clearTimeout(settleFast)
      window.clearTimeout(settleSlow)
      generation.current += 1
    }
  }, [shiftId, load])

  const refresh = useCallback(() => {
    void load(generation.current, true)
  }, [load])

  useEffect(() => {
    refreshRef.current = refresh
  }, [refresh])

  useEffect(() => {
    if (!shiftId) return
    let stopped = false
    let socket: WebSocket | null = null
    let retryTimer: number | undefined
    let pollTimer: number | undefined
    let refreshTimer: number | undefined
    let lateRefreshTimer: number | undefined
    let slowRefreshTimer: number | undefined
    let attempt = 0

    const scheduleRefresh = () => {
      window.clearTimeout(refreshTimer)
      window.clearTimeout(lateRefreshTimer)
      window.clearTimeout(slowRefreshTimer)
      refreshTimer = window.setTimeout(() => {
        if (!stopped) refreshRef.current()
      }, 700)
      // Фоновая классификация не присылает событие в WS — добираем её результат.
      lateRefreshTimer = window.setTimeout(() => {
        if (!stopped) refreshRef.current()
      }, 3500)
      slowRefreshTimer = window.setTimeout(() => {
        if (!stopped) refreshRef.current()
      }, 12000)
    }

    /** Опрос по REST вместо мёртвого сокета; идемпотентен, гасится при живом сокете. */
    const startPolling = () => {
      if (pollTimer !== undefined) return
      pollTimer = window.setInterval(() => {
        if (!stopped) refreshRef.current()
      }, OFFLINE_POLL_MS)
    }

    const stopPolling = () => {
      window.clearInterval(pollTimer)
      pollTimer = undefined
    }

    const connect = () => {
      if (stopped) return
      setFeedStatus('connecting')
      // Первый коннект или переподключение — пока сокета нет, держим цифры свежими.
      startPolling()
      try {
        socket = new WebSocket(socketUrl(shiftId))
      } catch {
        setFeedStatus('offline')
        startPolling()
        retryTimer = window.setTimeout(connect, 2000)
        return
      }

      socket.onopen = () => {
        if (stopped) return
        attempt = 0
        stopPolling()
        setFeedStatus('live')
      }

      socket.onmessage = (message) => {
        if (stopped) return
        let payload: SocketMessage
        try {
          payload = JSON.parse(message.data as string) as SocketMessage
        } catch {
          return
        }
        if (payload.type === 'snapshot') {
          setLive(payload.live)
          return
        }
        if (payload.type === 'event') {
          setLive(payload.live)
          if (payload.event.type !== 'cycle') scheduleRefresh()
        }
      }

      socket.onerror = () => {
        socket?.close()
      }

      socket.onclose = (event) => {
        if (stopped) return
        if (event.code === 4404) {
          stopPolling()
          setFeedStatus('missing')
          return
        }
        setFeedStatus('offline')
        // Переподключение может занять до 15 с — это время цифры обновляет опрос.
        startPolling()
        attempt += 1
        retryTimer = window.setTimeout(connect, Math.min(1000 * 2 ** attempt, 15000))
      }
    }

    connect()
    return () => {
      stopped = true
      window.clearTimeout(retryTimer)
      window.clearInterval(pollTimer)
      window.clearTimeout(refreshTimer)
      window.clearTimeout(lateRefreshTimer)
      window.clearTimeout(slowRefreshTimer)
      socket?.close()
    }
  }, [shiftId])

  const applyDecision = useCallback((response: DecisionResponse) => {
    setData((prev) => {
      if (!prev) return prev
      const summary: ShiftSummary = {
        ...prev.summary,
        downtime_min: response.shift.downtime_min,
        oee: response.shift.oee,
        oee_pct: response.shift.oee_pct,
        minutes_by_reason: response.shift.minutes_by_reason,
        unclassified_min: response.shift.unclassified_min,
      }
      const stops = prev.stops.map((stop) =>
        stop.record_id === response.stop.record_id
          ? {
              ...stop,
              ai_category: response.stop.ai?.category ?? stop.ai_category,
              final_category: response.stop.final_category,
              decided_by_master: Boolean(response.stop.master_decision),
              needs_clarification:
                response.stop.ai?.needs_clarification ?? stop.needs_clarification,
            }
          : stop,
      )
      return { ...prev, summary, stops }
    })
    setReasonVersion((version) => version + 1)
  }, [])

  return {
    data,
    live,
    feedStatus,
    loading,
    refreshing,
    error,
    reasonVersion,
    refresh,
    applyDecision,
  }
}
