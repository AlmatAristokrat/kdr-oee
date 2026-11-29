import { lazy, Suspense, useCallback, useEffect, useState } from 'react'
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
import type { MachineState } from './components/MachineScene'
import { IconAlert, IconCheck, IconInfo, IconRefresh, IconX } from './components/icons'
import { useShiftFeed } from './hooks/useShiftFeed'
import { categoryLabel } from './categories'
import { fmtDuration, fmtInt, fmtNum, fmtPct, fmtTime, stateLabel } from './format'

const initialShift = new URLSearchParams(window.location.search).get('shift')
const MachineScene = lazy(() =>
  import('./components/MachineScene').then((module) => ({ default: module.MachineScene })),
)

function EmptyShifts() {
  return (
    <section className="state-card">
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

  const selectedStop = data?.stops.find((stop) => stop.record_id === selectedStopId) ?? null
  const completed = data?.summary.good !== null && data?.summary.good !== undefined
  const sceneState: MachineState = selectedStopId
    ? 'STOP'
    : ((live?.current_state as MachineState | null) ?? (completed ? 'END' : 'IDLE'))
  const sceneStateLabel = selectedStopId
    ? 'Разбор остановки'
    : sceneState === 'END'
      ? 'Смена закрыта'
      : sceneState === 'IDLE'
        ? 'Ожидание событий'
        : stateLabel(sceneState)
  const sceneDuration = selectedStop
    ? selectedStop.end
      ? selectedStop.duration_min
      : live?.as_of
        ? (new Date(live.as_of).getTime() - new Date(selectedStop.start).getTime()) / 60000
        : selectedStop.duration_min
    : live?.current_state_since && live?.as_of
      ? (new Date(live.as_of).getTime() - new Date(live.current_state_since).getTime()) / 60000
      : null
  const produced = live?.produced ?? data?.summary.produced ?? 0
  const plan = data?.summary.target_good ?? 0
  const good = data?.summary.good ?? produced
  const planProgress = plan > 0 ? Math.min(100, (good / plan) * 100) : 0

  const hasNotices = Boolean(
    data &&
      (!data.summary.data_complete ||
        data.summary.cycles_match_quality === false ||
        Boolean(error)),
  )

  return (
    <div className="cockpit-shell">
      <div className="ambient" aria-hidden="true">
        <span className="ambient-glow glow-one" />
        <span className="ambient-glow glow-two" />
        <span className="ambient-grid" />
        <span className="ambient-noise" />
      </div>

      <div className={`cockpit ${hasNotices ? 'has-notices' : ''}`}>
        <header className="hud-top">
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
            <EmptyShifts />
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
          <>
            <Timeline
              timeline={data.timeline}
              stops={data.stops}
              summary={data.summary}
              live={live}
              selectedStopId={selectedStopId}
              onSelectStop={setSelectedStopId}
            />

            {hasNotices && (
              <div className="hud-notices">
                {!data.summary.data_complete && (
                  <div className="notice is-warning">
                    <IconAlert size={14} />
                    <span>
                      Неполные данные: покрытие{' '}
                      <strong>{fmtPct(data.summary.coverage_pct)}</strong>, нет связи{' '}
                      <strong>{fmtNum(data.summary.no_signal_min)} мин</strong>. Доступность и
                      производительность — по наблюдаемой части.
                    </span>
                  </div>
                )}
                {data.summary.cycles_match_quality === false && (
                  <div className="notice">
                    <IconInfo size={14} />
                    <span>
                      Циклы ({fmtInt(data.summary.cycles_produced ?? 0)}) не совпадают со сводкой
                      ОТК ({fmtInt(data.summary.produced)}). Проверьте журнал циклов.
                    </span>
                  </div>
                )}
                {error && (
                  <div className="notice">
                    <IconAlert size={14} />
                    <span>Не удалось обновить: {error}. Показаны последние данные.</span>
                    <button type="button" className="notice-action" onClick={refresh}>
                      Обновить
                    </button>
                  </div>
                )}
              </div>
            )}

            <main className="hud-main">
              <aside className="hud-left">
                <OeePanel summary={data.summary} live={live} />
                <section className="panel shift-meta-panel">
                  <div className="panel-head">
                    <div>
                      <span className="eyebrow">Контекст</span>
                      <h2>Смена {data.summary.shift_id}</h2>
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

              <section className="scene-viewport" aria-label="3D-модель термопластавтомата">
                <Suspense
                  fallback={
                    <div className="scene-loader">
                      <span className="boot-ring" />
                      <span>Инициализация 3D-модели…</span>
                    </div>
                  }
                >
                  <MachineScene state={sceneState} />
                </Suspense>
                <div className="scene-overlay" aria-hidden="true">
                  <div className="scene-topline">
                    <span className="scene-kicker">Machine view</span>
                    <span className="scene-machine">
                      {data.summary.machine_id} · {data.summary.product}
                    </span>
                  </div>

                  <div className={`scene-state state-${sceneState.toLowerCase()}`}>
                    <span className="scene-state-dot" />
                    <span>{sceneStateLabel}</span>
                    {sceneDuration !== null && <small>{fmtDuration(sceneDuration)}</small>}
                  </div>

                  <div className="scene-callout callout-cycle">
                    <span>Цикл</span>
                    <strong>{fmtNum(data.summary.inputs.ideal_cycle_s?.value ?? null, 0)} с</strong>
                  </div>
                  <div className="scene-callout callout-cavities">
                    <span>Гнёзда</span>
                    <strong>{fmtInt(data.summary.inputs.active_cavities?.value ?? null)}</strong>
                  </div>
                  <div className="scene-callout callout-produced">
                    <span>Выпуск</span>
                    <strong>{fmtInt(produced)}</strong>
                  </div>

                  <div className="scene-progress">
                    <div className="scene-progress-head">
                      <span>План смены</span>
                      <strong>
                        {fmtInt(good)} / {fmtInt(plan)}
                      </strong>
                    </div>
                    <div className="scene-progress-bar">
                      <span style={{ width: `${planProgress}%` }} />
                    </div>
                    <span className="scene-progress-foot">{fmtPct(planProgress)} плана</span>
                  </div>

                  <div className="scene-watermark">
                    <span>TPA</span>
                    <strong>{data.summary.shift_id}</strong>
                  </div>
                </div>
              </section>

              <aside className="hud-right">
                <StopsPanel
                  stops={data.stops}
                  live={live}
                  started={data.timeline.intervals.length > 0}
                  selectedStopId={selectedStopId}
                  onSelect={setSelectedStopId}
                />
                <ReasonsPanel
                  summary={data.summary}
                  live={live}
                  stops={data.stops}
                  reasonVersion={reasonVersion}
                />
              </aside>
            </main>

            <KpiStrip summary={data.summary} live={live} />
          </>
        ) : null}
      </div>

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
