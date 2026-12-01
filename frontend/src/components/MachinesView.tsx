import { useEffect, useState } from 'react'
import {
  CATEGORIES,
  fetchMachineAnalytics,
  type MachineAnalytics,
  type MachineShiftItem,
} from '../api'
import { CATEGORY_COLORS, categoryLabel } from '../categories'
import { fmtDate, fmtInt, fmtNum, fmtPct, fmtTime, plural } from '../format'
import { IconAlert, IconArrowRight, IconInfo, IconMachine, IconRefresh } from './icons'

type Props = {
  /** Клик по смене станка открывает её в разделе «Смена». */
  onOpenShift: (shiftId: string) => void
}

/** Доля из API → проценты: в ответе аналитики `avg_*` — доли, `avg_oee_pct` — уже проценты. */
const asPct = (fraction: number | null, pctValue?: number | null): number | null =>
  pctValue ?? (fraction === null ? null : fraction * 100)

const minutesText = (minutes: number): string =>
  `${fmtNum(minutes, Number.isInteger(minutes) ? 0 : 1)} мин`

/** Средние честно подписаны страницей: в ответе не вся история станка. */
function averagesCaption(machine: MachineAnalytics): string {
  const returned = machine.returned_shifts
  const shifts = `${returned} ${plural(
    returned,
    'последней смене',
    'последним сменам',
    'последним сменам',
  )}`
  return `Средние по ${shifts} из ${machine.total_shifts}`
}

function MachineShiftRow({
  shift,
  onOpenShift,
}: {
  shift: MachineShiftItem
  onOpenShift: (shiftId: string) => void
}) {
  const open = () => onOpenShift(shift.shift_id)

  return (
    <tr className={shift.data_complete ? undefined : 'is-incomplete'} onClick={open}>
      <td>
        <button
          type="button"
          className="machine-shift-open"
          onClick={(event) => {
            event.stopPropagation()
            open()
          }}
          aria-label={`Открыть смену ${shift.shift_id} в разделе Смена`}
        >
          <span className="machine-shift-id mono">{shift.shift_id}</span>
          <span className="machine-shift-meta">
            {fmtDate(shift.start)} · {fmtTime(shift.start)} · {shift.product}
            {!shift.data_complete && ` · покрытие ${fmtPct(shift.coverage_pct)}`}
          </span>
        </button>
      </td>
      <td className="machine-shift-num">{fmtPct(shift.oee_pct, 2)}</td>
      <td className="machine-shift-num">
        {fmtInt(shift.good)}
        <span className="machine-shift-plan"> / {fmtInt(shift.target_good)}</span>
      </td>
      <td className="machine-shift-num">{fmtNum(shift.downtime_min, 0)} мин</td>
    </tr>
  )
}

function MachineCard({
  machine,
  onOpenShift,
}: {
  machine: MachineAnalytics
  onOpenShift: (shiftId: string) => void
}) {
  const reasons = CATEGORIES.map((category) => ({
    key: category,
    label: categoryLabel(category),
    minutes: machine.minutes_by_reason[category] ?? 0,
    color: CATEGORY_COLORS[category],
  }))
  const classified = reasons.reduce((sum, reason) => sum + reason.minutes, 0)
  // В схеме нет отдельного поля «не классифицировано»: остаток простоя считаем из total_downtime_min.
  const unclassified = Math.max(0, machine.total_downtime_min - classified)
  const segments =
    unclassified > 0
      ? [...reasons, { key: 'unclassified', label: 'Не классифицировано', minutes: unclassified, color: '#6d766e' }]
      : reasons
  const reasonTotal = Math.max(machine.total_downtime_min, classified + unclassified)
  const visibleReasons = segments.filter((segment) => segment.minutes > 0)

  const averages = [
    { key: 'oee', label: 'OEE', value: asPct(machine.avg_oee, machine.avg_oee_pct) },
    { key: 'availability', label: 'Доступность', value: asPct(machine.avg_availability) },
    { key: 'performance', label: 'Производительность', value: asPct(machine.avg_performance) },
    { key: 'quality', label: 'Качество', value: asPct(machine.avg_quality) },
  ]

  const totals = [
    { key: 'good', label: 'Годные', value: `${fmtInt(machine.total_good)} шт` },
    { key: 'plan', label: 'План', value: `${fmtInt(machine.total_target_good)} шт` },
    { key: 'shortfall', label: 'Недовыпуск', value: `${fmtInt(machine.total_shortfall)} шт` },
    { key: 'downtime', label: 'Простой', value: minutesText(machine.total_downtime_min) },
  ]

  return (
    <section className="panel machine-card" aria-label={`Станок ${machine.machine_id}`}>
      <div className="machine-head">
        <div className="machine-title">
          <span className="eyebrow">Станок</span>
          <h2>
            <IconMachine size={18} />
            {machine.machine_id}
          </h2>
          {machine.products.length > 0 && (
            <p className="machine-products">{machine.products.join(', ')}</p>
          )}
        </div>
        <div className="machine-average">
          <span className="machine-average-value">{fmtPct(averages[0].value, 2)}</span>
          <span className="machine-average-label">средний OEE</span>
        </div>
      </div>

      <p className="machine-caption">
        {averagesCaption(machine)}
        {machine.truncated && ' · в ответе страница смен, не вся история'}
      </p>

      <dl className="machine-averages">
        {averages.slice(1).map((item) => (
          <div className="machine-average-row" key={item.key}>
            <dt>{item.label}</dt>
            <dd>{fmtPct(item.value, 2)}</dd>
          </div>
        ))}
      </dl>

      <div className="machine-totals">
        {totals.map((item) => (
          <div className="machine-total" key={item.key}>
            <span>{item.label}</span>
            <strong>{item.value}</strong>
          </div>
        ))}
      </div>

      <div className="machine-reasons">
        <div className="machine-section-head">
          <h3>Минуты по причинам</h3>
          <span className="panel-badge">{minutesText(machine.total_downtime_min)}</span>
        </div>
        <div className="reason-stack" aria-hidden="true">
          {visibleReasons.length === 0 ? (
            <span className="reason-stack-empty" />
          ) : (
            visibleReasons.map((segment) => (
              <span
                key={segment.key}
                className={`reason-segment${segment.key === 'unclassified' ? ' is-unclassified' : ''}`}
                style={{
                  width: `${(segment.minutes / Math.max(reasonTotal, 0.001)) * 100}%`,
                  background: segment.color,
                }}
                title={`${segment.label}: ${minutesText(segment.minutes)}`}
              />
            ))
          )}
        </div>
        <div className="machine-reason-list">
          {segments.map((segment) => (
            <div
              className={`machine-reason-row${segment.minutes === 0 ? ' is-empty' : ''}`}
              key={segment.key}
            >
              <span
                className={`reason-dot${segment.key === 'unclassified' ? ' is-unclassified' : ''}`}
                style={{ background: segment.color }}
              />
              <span className="reason-name">{segment.label}</span>
              <span className="reason-minutes">
                {fmtNum(segment.minutes, Number.isInteger(segment.minutes) ? 0 : 1)}
                <small>мин</small>
              </span>
              <span className="reason-share">
                {fmtPct(reasonTotal > 0 ? (segment.minutes / reasonTotal) * 100 : 0)}
              </span>
            </div>
          ))}
        </div>
      </div>

      {machine.incomplete_shifts.length > 0 && (
        <div className="machine-note is-warning">
          <IconAlert size={15} />
          <span>
            Неполные смены:{' '}
            {machine.incomplete_shifts
              .map((shiftId) => {
                const shift = machine.shifts.find((item) => item.shift_id === shiftId)
                return shift ? `${shiftId} (${fmtPct(shift.coverage_pct)})` : shiftId
              })
              .join(', ')}
            . Средние — по наблюдаемой части.
          </span>
        </div>
      )}

      <div className="machine-shifts">
        <div className="machine-section-head">
          <h3>Смены станка</h3>
          <span className="panel-badge">
            {machine.returned_shifts} из {machine.total_shifts}
          </span>
        </div>
        <div className="machine-shifts-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Смена</th>
                <th scope="col">OEE</th>
                <th scope="col">Годные / план</th>
                <th scope="col">Простой</th>
              </tr>
            </thead>
            <tbody>
              {machine.shifts.map((shift) => (
                <MachineShiftRow
                  key={`${machine.machine_id}-${shift.shift_id}`}
                  shift={shift}
                  onOpenShift={onOpenShift}
                />
              ))}
            </tbody>
          </table>
        </div>
        <p className="machine-hint">
          <IconArrowRight size={14} />
          Нажмите на смену, чтобы открыть её в разделе «Смена».
        </p>
      </div>
    </section>
  )
}

export function MachinesView({ onOpenShift }: Props) {
  const [machines, setMachines] = useState<MachineAnalytics[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [nonce, setNonce] = useState(0)

  const reload = () => {
    setLoading(true)
    setNonce((value) => value + 1)
  }

  useEffect(() => {
    let cancelled = false
    fetchMachineAnalytics()
      .then((list) => {
        if (cancelled) return
        setMachines(list)
        setError(null)
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Не удалось загрузить аналитику по станкам')
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [nonce])

  if (machines === null && loading) {
    return (
      <main className="state-stage">
        <div className="boot-loader">
          <span className="boot-ring" />
          <span>Сравниваем станки…</span>
        </div>
      </main>
    )
  }

  if (machines === null && error) {
    return (
      <main className="state-stage">
        <section className="state-card">
          <span className="error-icon">
            <IconAlert size={24} />
          </span>
          <h2>Не удалось загрузить станки</h2>
          <p>{error}</p>
          <button type="button" className="primary-button" onClick={reload}>
            <IconRefresh size={16} />
            Повторить
          </button>
        </section>
      </main>
    )
  }

  if (machines === null || machines.length === 0) {
    return (
      <main className="state-stage">
        <section className="state-card">
          <span className="eyebrow">Нет данных</span>
          <h2>Смен пока нет</h2>
          <p>
            Сравнение станков появится после загрузки смен. Средние OEE считаются по последним
            сменам каждого станка.
          </p>
          <button type="button" className="primary-button" onClick={reload}>
            <IconRefresh size={16} />
            Повторить
          </button>
        </section>
      </main>
    )
  }

  return (
    <main className="dashboard machines-view" aria-label="Станки">
      <section className="panel machines-intro">
        <div className="panel-head">
          <div>
            <span className="eyebrow">Аналитика</span>
            <h2>Станки</h2>
          </div>
          <button
            type="button"
            className="ghost-button"
            onClick={reload}
            disabled={loading}
          >
            <IconRefresh size={14} />
            Обновить
          </button>
        </div>
        <p>
          Средние OEE и составляющие, выпуск и минуты по причинам — по последним сменам каждого станка; их число указано рядом со средними.
        </p>
        <div className="panel-note">
          <IconInfo size={14} />
          <span>
            Средние считаются по показанным сменам, а не по всей истории. Решения мастера
            перераспределяют минуты по причинам, простой и OEE не меняются.
          </span>
        </div>
      </section>

      {error && (
        <div className="notice is-warning">
          <IconAlert size={15} />
          <span>Не удалось обновить: {error}. Показаны последние данные.</span>
          <button type="button" className="notice-action" onClick={reload}>
            Повторить
          </button>
        </div>
      )}

      {machines.map((machine) => (
        <MachineCard
          key={machine.machine_id}
          machine={machine}
          onOpenShift={onOpenShift}
        />
      ))}
    </main>
  )
}
