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
import { ImportDialog } from './components/ImportDialog'
import { IconAlert, IconCheck, IconInfo, IconRefresh, IconUpload, IconX } from './components/icons'
import { useShiftFeed } from './hooks/useShiftFeed'
import { categoryLabel } from './categories'
import { fmtInt, fmtPct, fmtTime } from './format'

const initialShift = new URLSearchParams(window.location.search).get('shift')

function EmptyShifts({ onImport }: { onImport: () => void }) {
  return (
    <section className="state-card">
      <span className="eyebrow">Нет данных</span>
      <h2>Смены ещё не загружены</h2>
      <p>
        Загрузите сменное задание и журналы из папки с CSV. После этого экран смены появится здесь,
        а причины остановок разметит ИИ.
      </p>
      <button type="button" className="primary-button" onClick={onImport}>
        <IconUpload size={16} />
        Загрузить CSV
      </button>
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
  const [importOpen, setImportOpen] = useState(false)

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

  const handleImported = useCallback((importedShifts: string[]) => {
    setShiftsNonce((value) => value + 1)
    if (importedShifts.length > 0) {
      setShiftId(importedShifts[0])
      setSelectedStopId(null)
    }
    setToast(
      importedShifts.length === 1
        ? `Смена ${importedShifts[0]} загружена. Причины остановок размечены.`
        : `Загружено смен: ${importedShifts.length}. Причины остановок размечены.`,
    )
  }, [])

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

  const hasNotices = Boolean(
    data &&
      (!data.summary.data_complete ||
        data.summary.cycles_match_quality === false ||
        Boolean(error)),
  )

  return (
    <div className="app-shell">
      <div className="app">
        <header className="app-header">
          <TopBar
            shifts={shifts}
            shiftId={shiftId}
            onShiftChange={handleShiftChange}
            summary={data?.summary ?? null}
            live={live}
            feedStatus={feedStatus}
            refreshing={refreshing}
            onRefresh={refresh}
            onImport={() => setImportOpen(true)}
            hasDecisions={data?.stops.some((stop) => stop.decided_by_master) ?? false}
          />
        </header>

        {shiftsError ? (
          <main className="state-stage">
            <section className="state-card">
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
          </main>
        ) : shiftsLoading && !data ? (
          <main className="state-stage">
            <div className="boot-loader">
              <span className="boot-ring" />
              <span>Подключение к смене…</span>
            </div>
          </main>
        ) : shifts.length === 0 ? (
          <main className="state-stage">
            <EmptyShifts onImport={() => setImportOpen(true)} />
          </main>
        ) : loading && !data ? (
          <main className="state-stage">
            <div className="boot-loader">
              <span className="boot-ring" />
              <span>Читаем журнал смены…</span>
            </div>
          </main>
        ) : error && !data ? (
          <main className="state-stage">
            <section className="state-card">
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
          </main>
        ) : data ? (
          <main className="dashboard">
            <KpiStrip summary={data.summary} live={live} />

            {hasNotices && (
              <div className="notices">
                {!data.summary.data_complete && (
                  <div className="notice is-warning">
                    <IconAlert size={15} />
                    <span>
                      Неполные данные: покрытие{' '}
                      <strong>{fmtPct(data.summary.coverage_pct)}</strong>, нет связи{' '}
                      <strong>{fmtInt(Math.round(data.summary.no_signal_min))} мин</strong>. Доступность и
                      производительность — по наблюдаемой части.
                    </span>
                  </div>
                )}
                {data.summary.cycles_match_quality === false && (
                  <div className="notice">
                    <IconInfo size={15} />
                    <span>
                      Циклы ({fmtInt(data.summary.cycles_produced ?? 0)}) не совпадают со сводкой
                      ОТК ({fmtInt(data.summary.produced)}). Проверьте журнал циклов.
                    </span>
                  </div>
                )}
                {error && (
                  <div className="notice">
                    <IconAlert size={15} />
                    <span>Не удалось обновить: {error}. Показаны последние данные.</span>
                    <button type="button" className="notice-action" onClick={refresh}>
                      Обновить
                    </button>
                  </div>
                )}
              </div>
            )}

            <Timeline
              timeline={data.timeline}
              stops={data.stops}
              summary={data.summary}
              live={live}
              selectedStopId={selectedStopId}
              onSelectStop={setSelectedStopId}
            />

            <div className="dashboard-grid">
              <div className="dashboard-main">
                <OeePanel summary={data.summary} live={live} slowCycles={data.slowCycles} />
                <ReasonsPanel
                  summary={data.summary}
                  live={live}
                  stops={data.stops}
                  slowCycles={data.slowCycles}
                  reasonVersion={reasonVersion}
                />
              </div>

              <aside className="dashboard-side">
                <StopsPanel
                  stops={data.stops}
                  live={live}
                  started={data.timeline.intervals.length > 0}
                  selectedStopId={selectedStopId}
                  onSelect={setSelectedStopId}
                />

                <section className="panel shift-meta-panel">
                  <div className="panel-head">
                    <div>
                      <span className="eyebrow">Контекст</span>
                      <h2>Параметры смены</h2>
                    </div>
                    <span className="panel-badge">{data.summary.machine_id}</span>
                  </div>
                  <div className="shift-meta-list">
                    <div>
                      <span>Изделие</span>
                      <strong>{data.summary.product}</strong>
                    </div>
                    <div>
                      <span>План</span>
                      <strong>{fmtInt(Math.round(data.summary.observed_planned_min))} мин</strong>
                    </div>
                    <div>
                      <span>Перерыв</span>
                      <strong>{fmtInt(Math.round(data.summary.break_min))} мин</strong>
                    </div>
                    <div>
                      <span>Связь</span>
                      <strong>{fmtPct(data.summary.coverage_pct)}</strong>
                    </div>
                  </div>
                  <div className="shift-meta-foot">
                    <span className={`data-flag ${data.summary.data_complete ? 'is-ok' : 'is-warn'}`}>
                      {data.summary.data_complete ? 'данные полные' : 'неполные данные'}
                    </span>
                    <span className="mono">
                      {fmtTime(data.summary.start)}–{fmtTime(data.summary.end)}
                    </span>
                  </div>
                </section>
              </aside>
            </div>
          </main>
        ) : null}
      </div>

      {importOpen && (
        <ImportDialog onClose={() => setImportOpen(false)} onImported={handleImported} />
      )}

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
