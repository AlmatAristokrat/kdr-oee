import type { LiveMetrics, ShiftSummary } from '../api'
import { fmtInt, fmtNum, fmtPct, plural } from '../format'

type Props = {
  summary: ShiftSummary
  live: LiveMetrics | null
}

export function KpiStrip({ summary, live }: Props) {
  const plan = summary.target_good
  const produced = live?.produced ?? summary.produced
  const good = summary.good
  const fact = good ?? produced
  const estimate = good === null && produced !== null
  const planProgress = fact === null ? 0 : Math.min(100, (fact / plan) * 100)
  const shortfall =
    summary.shortfall ?? (produced === null ? null : Math.max(0, plan - produced))
  const shortfallEstimate = summary.shortfall === null && produced !== null
  const rejected = summary.rejected
  const rejectionRate =
    rejected !== null && produced !== null && produced > 0 ? (rejected / produced) * 100 : null
  const runMin = live?.run_min ?? summary.run_min
  const downtimeMin = live?.downtime_min ?? summary.downtime_min
  const stopsCount = live?.stops_count ?? summary.stops_count
  const availability =
    live?.availability_so_far !== null && live?.availability_so_far !== undefined
      ? live.availability_so_far * 100
      : summary.availability_pct

  return (
    <section className="kpi-strip" aria-label="Показатели смены">
      <div className="kpi">
        <span className="kpi-label">План</span>
        <strong className="kpi-value">
          {fmtInt(plan)} <small>шт</small>
        </strong>
        <span className="kpi-foot">
          макс. {fmtInt(summary.theoretical_max)} · {fmtPct(planProgress)} плана
        </span>
      </div>

      <div className="kpi">
        <span className="kpi-label">Факт</span>
        <strong className="kpi-value">
          {fmtInt(fact)} <small>шт</small>
        </strong>
        <span className="kpi-foot">
          {estimate ? 'по циклам · ОТК впереди' : `выпущено ${fmtInt(produced)}`}
        </span>
      </div>

      <div className="kpi is-risk">
        <span className="kpi-label">Недовыпуск</span>
        <strong className="kpi-value">
          {fmtInt(shortfall)} <small>шт</small>
        </strong>
        <span className="kpi-foot">
          {shortfallEstimate ? 'оценка сверху' : 'до плана годных'}
        </span>
      </div>

      <div className="kpi is-risk">
        <span className="kpi-label">Брак</span>
        <strong className="kpi-value">
          {fmtInt(rejected)} <small>шт</small>
        </strong>
        <span className="kpi-foot">
          {rejectionRate === null ? 'ОТК не закрыт' : `${fmtPct(rejectionRate)} выпуска`}
        </span>
      </div>

      <div className="kpi">
        <span className="kpi-label">Работа</span>
        <strong className="kpi-value">
          {fmtInt(Math.round(runMin))} <small>мин</small>
        </strong>
        <span className="kpi-foot">
          из {fmtInt(Math.round(summary.observed_planned_min))} плановых
        </span>
      </div>

      <div className="kpi">
        <span className="kpi-label">Простой</span>
        <strong className="kpi-value">
          {fmtInt(Math.round(downtimeMin))} <small>мин</small>
        </strong>
        <span className="kpi-foot">
          {stopsCount} {plural(stopsCount, 'остановка', 'остановки', 'остановок')}
        </span>
      </div>

      <div className="kpi">
        <span className="kpi-label">Доступность</span>
        <strong className="kpi-value">{fmtPct(availability, 2)}</strong>
        <span className="kpi-foot">работа / наблюдаемое</span>
      </div>

      <div className="kpi">
        <span className="kpi-label">Цикл</span>
        <strong className="kpi-value">
          {fmtNum(summary.inputs.ideal_cycle_s?.value ?? null, 0)} <small>с</small>
        </strong>
        <span className="kpi-foot">
          {fmtInt(summary.inputs.active_cavities?.value ?? null)}{' '}
          {plural(
            summary.inputs.active_cavities?.value ?? 0,
            'гнездо',
            'гнезда',
            'гнёзд',
          )}
        </span>
      </div>
    </section>
  )
}
