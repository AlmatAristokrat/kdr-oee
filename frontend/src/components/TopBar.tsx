import { useEffect, useState } from 'react'
import {
  ApiError,
  fetchSimulationStatus,
  startSimulation,
  type LiveMetrics,
  type ShiftListItem,
  type ShiftSummary,
} from '../api'
import type { FeedStatus } from '../hooks/useShiftFeed'
import { OFFLINE_POLL_MS } from '../hooks/useShiftFeed'
import { fmtDate, fmtInt, fmtPct, fmtTime, fmtWeekday, plural } from '../format'
import {
  IconAlert,
  IconChevronDown,
  IconClock,
  IconInfo,
  IconRefresh,
  IconUpload,
  IconWifi,
} from './icons'

export type AppView = 'shift' | 'machines'

type Props = {
  view: AppView
  onViewChange: (view: AppView) => void
  onSystem: () => void
  shifts: ShiftListItem[]
  shiftId: string | null
  onShiftChange: (shiftId: string) => void
  summary: ShiftSummary | null
  live: LiveMetrics | null
  feedStatus: FeedStatus
  refreshing: boolean
  onRefresh: () => void
  onImport: () => void
  /** Есть ли уже решения мастера: прогон переигрывает факты, но решения сохраняются — предупреждаем об этом */
  hasDecisions?: boolean
}

const feedCopy: Record<FeedStatus, string> = {
  connecting: 'Подключение',
  live: 'Live',
  offline: 'Нет связи · данные с задержкой',
  missing: 'Смена не найдена',
}

const feedTitle: Record<FeedStatus, string> = {
  connecting: 'Подключаемся к WebSocket смены',
  live: 'WebSocket подключён, события эмулятора приходят в реальном времени',
  offline: `WebSocket недоступен — данные обновляются по опросу каждые ${OFFLINE_POLL_MS / 1000} с`,
  missing: 'Живой режим недоступен — данные можно обновить вручную',
}

/** Метка смены в пикере: неполные данные видны сразу, а не только в цифрах смены. */
const shiftOptionLabel = (shift: ShiftListItem): string => {
  const base = `${shift.shift_id} · ${shift.machine_id} · ${shift.product}`
  return shift.data_complete
    ? base
    : `${base} · неполные данные, покрытие ${fmtPct(shift.coverage_pct)}`
}

/** Скорость прогона эмулятора: 600× — смена (8 ч) проигрывается за ~48 с. */
const SIMULATION_SPEED = 600
const SIMULATION_POLL_MS = 2000

/** GET /api/simulate отвечает свободной схемой — читаем только нужный флаг. */
type SimulationStatus = { running?: boolean; exit_code?: number | null }

const isRunning = (status: SimulationStatus) => status.running === true

export function TopBar({
  view,
  onViewChange,
  onSystem,
  shifts,
  shiftId,
  onShiftChange,
  summary,
  live,
  feedStatus,
  refreshing,
  onRefresh,
  onImport,
  hasDecisions = false,
}: Props) {
  const asOf = live?.as_of ?? summary?.end
  // Смена закончилась, а сокет жив: «LIVE» рядом с «Смена закрыта» читается как противоречие.
  // Но обрыв сокета важнее: пока идёт опрос, экран обязан сказать об этом.
  const isClosed = feedStatus === 'live' && live !== null && live.current_state === null
  // Закрытая смена — нейтральный статус, красный оставляем только для настоящей проблемы.
  const pillTone = isClosed ? null : feedStatus === 'offline' ? 'missing' : feedStatus
  const statusLabel = isClosed
    ? `Смена закрыта${asOf ? ` · данные на ${fmtTime(asOf)}` : ''}`
    : feedCopy[feedStatus]
  const statusTitle = isClosed
    ? 'Смена закрыта: поток событий закончился, экран показывает итог'
    : feedTitle[feedStatus]

  const [simRunning, setSimRunning] = useState(false)
  const [simStarting, setSimStarting] = useState(false)
  const [simError, setSimError] = useState<string | null>(null)

  // Прогон мог быть запущен до перезагрузки экрана — подхватываем его состояние.
  useEffect(() => {
    let cancelled = false
    fetchSimulationStatus()
      .then((status) => {
        if (!cancelled) setSimRunning(isRunning(status as SimulationStatus))
      })
      .catch(() => {
        // Статус недоступен — оставляем кнопку в покое, клик всё равно покажет ошибку.
      })
    return () => {
      cancelled = true
    }
  }, [])

  // Пока идёт прогон — опрашиваем статус, пока эмулятор не остановится.
  useEffect(() => {
    if (!simRunning) return
    let cancelled = false
    const timer = window.setInterval(() => {
      fetchSimulationStatus()
        .then((status) => {
          if (!cancelled && !isRunning(status as SimulationStatus)) setSimRunning(false)
        })
        .catch(() => {
          if (!cancelled) setSimRunning(false)
        })
    }, SIMULATION_POLL_MS)
    return () => {
      cancelled = true
      window.clearInterval(timer)
    }
  }, [simRunning])

  const handleSimulate = async () => {
    if (!shiftId || simRunning || simStarting) return
    if (
      hasDecisions &&
      !window.confirm(
        'Прогон переигрывает факты журнала с нуля (состояния, циклы, сообщения). Решения мастера и заметки, добавленные с экрана, сохраняются и снова привязываются к тем же остановкам. Продолжить?',
      )
    )
      return
    setSimStarting(true)
    setSimError(null)
    try {
      await startSimulation(shiftId, SIMULATION_SPEED)
      setSimRunning(true)
    } catch (error) {
      // 409 — прогон уже идёт: это не ошибка, просто переключаемся в режим прогона.
      if (error instanceof ApiError && error.status === 409) {
        setSimRunning(true)
      } else {
        setSimError(
          error instanceof Error ? error.message : 'Не удалось запустить прогон смены',
        )
      }
    } finally {
      setSimStarting(false)
    }
  }

  return (
    <header className="topbar">
      <div className="brand">
        <span className="brand-mark" aria-hidden="true">
          <svg viewBox="0 0 32 32" fill="none">
            <path d="M16 2.8 28 9.4v13.2L16 29.2 4 22.6V9.4L16 2.8Z" stroke="currentColor" />
            <path d="M10 21V11h3.2v4.1l4.2-4.1h4.1l-4.9 4.7L22 21h-4.2l-3.4-4.2-1.2 1.1V21H10Z" fill="currentColor" stroke="none" />
          </svg>
        </span>
        <span className="brand-text">
          <span className="brand-name">KDR<span>OEE</span></span>
          <span className="brand-sub">ТПА · Радуга</span>
        </span>
      </div>

      <div className="shift-heading">
        <div className="shift-heading-top">
          <span className="eyebrow">Смена</span>
          <h1>
            {summary?.shift_id ?? shiftId ?? '—'}
            <span className="machine-tag">{summary?.machine_id ?? '—'}</span>
          </h1>
        </div>
        <p className="shift-meta">
          <span>{summary?.product ?? 'Загрузка смены'}</span>
          {summary && (
            <>
              <span className="meta-divider" />
              <span>
                {fmtInt(summary.inputs.active_cavities?.value ?? null)}{' '}
                {plural(
                  summary.inputs.active_cavities?.value ?? 0,
                  'гнездо',
                  'гнезда',
                  'гнёзд',
                )}{' '}
                × {fmtInt(summary.inputs.ideal_cycle_s?.value ?? null)} с
              </span>
              <span className="meta-divider" />
              <span>перерыв {fmtInt(Math.round(summary.break_min))} мин</span>
              <span className="meta-divider" />
              <span>
                {fmtDate(summary.start)}, {fmtWeekday(summary.start)}
                {' · '}
                <span className="mono">
                  {fmtTime(summary.start)}–{fmtTime(summary.end)}
                </span>
              </span>
            </>
          )}
        </p>
      </div>

      <div className="topbar-actions">
        <div className="view-switch" role="group" aria-label="Раздел экрана">
          <button
            type="button"
            className={view === 'shift' ? 'is-active' : undefined}
            aria-pressed={view === 'shift'}
            onClick={() => onViewChange('shift')}
          >
            Смена
          </button>
          <button
            type="button"
            className={view === 'machines' ? 'is-active' : undefined}
            aria-pressed={view === 'machines'}
            onClick={() => onViewChange('machines')}
          >
            Станки
          </button>
        </div>

        <div className="shift-picker">
          <select
            aria-label="Выбрать смену"
            value={shiftId ?? ''}
            onChange={(event) => onShiftChange(event.target.value)}
          >
            {shifts.map((shift) => (
              <option key={`${shift.machine_id}-${shift.shift_id}`} value={shift.shift_id}>
                {shiftOptionLabel(shift)}
              </option>
            ))}
          </select>
          <IconChevronDown size={14} />
        </div>

        <div className={`live-pill${pillTone ? ` live-${pillTone}` : ''}`} title={statusTitle}>
          <span className="live-dot" />
          <span className="live-text">{statusLabel}</span>
          {feedStatus === 'live' && !isClosed ? (
            <IconWifi size={13} />
          ) : (
            <IconClock size={13} />
          )}
        </div>

        <button
          type="button"
          className="ghost-button topbar-import"
          onClick={onImport}
          title="Загрузить CSV смены"
        >
          <IconUpload size={15} />
          <span>Импорт</span>
        </button>

        <button
          type="button"
          className="ghost-button topbar-system"
          onClick={onSystem}
          aria-label="Система"
          title="Состояние системы: база, модель, документация API"
        >
          <IconInfo size={15} />
          <span>Система</span>
        </button>

        <button
          type="button"
          className={`topbar-sim${simRunning ? ' is-running' : ''}`}
          onClick={handleSimulate}
          disabled={simRunning || simStarting}
          title={
            simRunning
              ? 'Эмулятор уже прогоняет смену на сервере'
              : `Прогнать смену ${shiftId ?? ''} на сервере (эмулятор, ×${SIMULATION_SPEED})`
          }
        >
          {simRunning ? (
            <span className="live-dot" />
          ) : (
            <span className="sim-play" aria-hidden="true" />
          )}
          <span>{simRunning ? 'Идёт прогон…' : 'Прогон смены'}</span>
        </button>

        {simError && (
          <span className="action-error" role="alert">
            <IconAlert size={14} />
            {simError}
          </span>
        )}

        <button
          type="button"
          className={`icon-button ${refreshing ? 'is-spinning' : ''}`}
          onClick={onRefresh}
          aria-label="Обновить данные смены"
          title="Обновить данные"
        >
          <IconRefresh size={17} />
        </button>
      </div>
    </header>
  )
}
