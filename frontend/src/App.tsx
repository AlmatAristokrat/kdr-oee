import { useCallback, useEffect, useState } from 'react'
import {
  API_BASE,
  fetchShifts,
  type DecisionResponse,
  type ShiftListItem,
} from './api'
import { TopBar } from './components/TopBar'
import { KpiStrip } from './components/KpiStrip'
import { OeePanel } from './components/OeePanel'
import { ReasonsPanel } from './components/ReasonsPanel'
import { Timeline } from './components/Timeline'
import { StopsPanel } from './components/StopsPanel'
import { StopDrawer } from './components/StopDrawer'
import { IconAlert, IconCheck, IconInfo, IconRefresh, IconX } from './components/icons'
import { useShiftFeed } from './hooks/useShiftFeed'
import { categoryLabel } from './categories'
import { fmtInt, fmtNum, fmtPct } from './format'

const initialShift = new URLSearchParams(window.location.search).get('shift')

function DashboardSkeleton() {
  return (
    <div className="dashboard-skeleton" aria-label="Загрузка экрана смены">
      <div className="skeleton-kpis">
        {[0, 1, 2, 3].map((item) => (
          <span className="skeleton-card" key={item} />
        ))}
      </div>
      <div className="skeleton-main">
        <span className="skeleton-card tall" />
        <span className="skeleton-card tall" />
      </div>
      <div className="skeleton-bottom">
        <span className="skeleton-card" />
        <span className="skeleton-card" />
      </div>
    </div>
  )
}

function EmptyShifts() {
  return (
    <section className="empty-state panel">
      <span className="eyebrow">Нет данных</span>
      <h2>Смены ещё не загружены</h2>
      <p>
        Загрузите сменное задание и журналы через импорт CSV. После этого экран смены появится
        здесь, а причины остановок разметит ИИ.
      </p>
      <pre>
        <code>
          curl -X POST {API_BASE}/api/import \{'\n'}
          {'  '}-H "Content-Type: application/json" \{'\n'}
          {'  '}-d {'\'{"path": "data/basic/S01"}\''}
        </code>
      </pre>
      <span className="empty-hint">
        <IconInfo size={14} />
        Бэкенд OEE: {API_BASE}
      </span>
    </section>
  )
}

function App() {
  const [shifts, setShifts] = useState<ShiftListItem[]>([])
  const [shiftsLoading, setShiftsLoading] = useState(true)
  const [shiftsError, setShiftsError] = useState<string | null>(null)
  const [shiftsNonce, setShiftsNonce] = useState(0)
  const [shiftId, setShiftId] = useState<string | null>(initialShift)
  const [selectedStopId, setSelectedStopId] = useState<string | null>(null)
  const [toast, setToast] = useState<string | null>(null)

  const feed = useShiftFeed(shiftId)
  const { data, live, feedStatus, loading, refreshing, error, reasonVersion, refresh, applyDecision } =
    feed

  useEffect(() => {
    let cancelled = false
    setShiftsLoading(true)
    fetchShifts()
      .then((list) => {
        if (cancelled) return
        setShifts(list)
        setShiftsError(null)
        setShiftId((current) =>
          current && list.some((shift) => shift.shift_id === current)
            ? current
            : (list[0]?.shift_id ?? null),
        )
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setShiftsError(err instanceof Error ? err.message : 'Не удалось загрузить список смен')
        }
      })
      .finally(() => {
        if (!cancelled) setShiftsLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [shiftsNonce])

  useEffect(() => {
    if (!toast) return
    const timer = window.setTimeout(() => setToast(null), 6000)
    return () => window.clearTimeout(timer)
  }, [toast])

  useEffect(() => {
    if (!shiftId) return
    const url = new URL(window.location.href)
    url.searchParams.set('shift', shiftId)
    window.history.replaceState(null, '', url)
  }, [shiftId])

  useEffect(() => {
    const title = data?.summary
      ? `${data.summary.shift_id} · ${data.summary.machine_id} — OEE`
      : 'OEE смены'
    document.title = title
  }, [data?.summary])

  const handleShiftChange = (nextShiftId: string) => {
    setShiftId(nextShiftId)
    setSelectedStopId(null)
  }

  const handleDecided = useCallback(
    (response: DecisionResponse) => {
      applyDecision(response)
      const decided = response.stop.master_decision
      setToast(
        decided
          ? `Причина «${categoryLabel(decided.category)}» сохранена. Минуты по причинам пересчитаны.`
          : 'Решение сохранено. Минуты по причинам пересчитаны.',
      )
    },
    [applyDecision],
  )

  return (
    <div className="app-shell">
      <div className="ambient" aria-hidden="true">
        <span className="ambient-glow glow-one" />
        <span className="ambient-glow glow-two" />
        <span className="ambient-grid" />
        <span className="ambient-noise" />
      </div>

      <TopBar
        shifts={shifts}
        shiftId={shiftId}
        onShiftChange={handleShiftChange}
        summary={data?.summary ?? null}
        live={live}
        feedStatus={feedStatus}
        refreshing={refreshing}
        onRefresh={refresh}
      />

      <main className="dashboard">
        {shiftsError ? (
          <section className="error-state panel">
            <span className="error-icon">
              <IconAlert size={24} />
            </span>
            <h2>Бэкенд не отвечает</h2>
            <p>{shiftsError}</p>
            <p className="error-hint">
              Экран обращается к <span className="mono">{API_BASE}</span>. Запустите FastAPI:
              <code> uvicorn app.main:app --port 8000</code>
            </p>
            <button
              type="button"
              className="primary-button"
              onClick={() => setShiftsNonce((value) => value + 1)}
            >
              <IconRefresh size={16} />
              Повторить
            </button>
          </section>
        ) : shiftsLoading && !data ? (
          <DashboardSkeleton />
        ) : shifts.length === 0 ? (
          <EmptyShifts />
        ) : loading && !data ? (
          <DashboardSkeleton />
        ) : error && !data ? (
          <section className="error-state panel">
            <span className="error-icon">
              <IconAlert size={24} />
            </span>
            <h2>Не удалось загрузить смену</h2>
            <p>{error}</p>
            <button type="button" className="primary-button" onClick={refresh}>
              <IconRefresh size={16} />
              Повторить
            </button>
          </section>
        ) : data ? (
          <>
            {(!data.summary.data_complete || data.summary.cycles_match_quality === false || error) && (
              <div className="notices">
                {!data.summary.data_complete && (
                  <div className="notice is-warning">
                    <IconAlert size={15} />
                    <span>
                      Неполные данные: покрытие{' '}
                      <strong>{fmtPct(data.summary.coverage_pct)}</strong>, нет связи{' '}
                      <strong>{fmtNum(data.summary.no_signal_min)} мин</strong>. Доступность и
                      производительность считаются по наблюдаемой части смены.
                    </span>
                  </div>
                )}
                {data.summary.cycles_match_quality === false && (
                  <div className="notice">
                    <IconInfo size={15} />
                    <span>
                      Сумма циклов ({fmtInt(data.summary.cycles_produced ?? 0)} шт) не совпадает
                      со сводкой ОТК ({fmtInt(data.summary.produced)} шт). Это признак ошибки в
                      данных — проверьте журнал циклов.
                    </span>
                  </div>
                )}
                {error && (
                  <div className="notice">
                    <IconAlert size={15} />
                    <span>Не удалось обновить данные: {error}. Показаны последние загруженные.</span>
                    <button type="button" className="notice-action" onClick={refresh}>
                      Обновить
                    </button>
                  </div>
                )}
              </div>
            )}

            <KpiStrip summary={data.summary} live={live} />

            <div className="main-grid">
              <OeePanel summary={data.summary} live={live} />
              <ReasonsPanel
                summary={data.summary}
                live={live}
                reasonVersion={reasonVersion}
              />
            </div>

            <div className="bottom-grid">
              <Timeline
                timeline={data.timeline}
                stops={data.stops}
                summary={data.summary}
                live={live}
                selectedStopId={selectedStopId}
                onSelectStop={setSelectedStopId}
              />
              <StopsPanel
                stops={data.stops}
                live={live}
                started={data.timeline.intervals.length > 0}
                selectedStopId={selectedStopId}
                onSelect={setSelectedStopId}
              />
            </div>

            <footer className="app-footer">
              <span>
                OEE = доступность × производительность × качество
              </span>
              <span className="footer-dot" />
              <span>{data.summary.machine_id} · смена {data.summary.shift_id}</span>
              <span className="footer-dot" />
              <span className="mono">{API_BASE}</span>
            </footer>
          </>
        ) : null}
      </main>

      {selectedStopId && (
        <StopDrawer
          recordId={selectedStopId}
          asOf={live?.as_of ?? null}
          onClose={() => setSelectedStopId(null)}
          onDecided={handleDecided}
        />
      )}

      {toast && (
        <div className="toast" role="status">
          <span className="toast-icon">
            <IconCheck size={16} />
          </span>
          <span>{toast}</span>
          <button type="button" onClick={() => setToast(null)} aria-label="Закрыть уведомление">
            <IconX size={15} />
          </button>
        </div>
      )}
    </div>
  )
}

export default App
