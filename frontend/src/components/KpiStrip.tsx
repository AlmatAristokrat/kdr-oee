import type { LiveMetrics, ShiftSummary } from '../api'
import { fmtInt, fmtNum, fmtPct, plural } from '../format'
import { IconActivity, IconAlert, IconCheck, IconClock, IconGauge, IconMachine, IconX } from './icons'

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

  return (
    <section className="machine-indicators" aria-label="Показатели смены">
      <div className="indicators-title">
        <span className="eyebrow">Machine indicators</span>
        <strong>Смена под контролем</strong>
      </div>

      <div className="indicator-tile tone-steel">
        <span className="indicator-icon">
          <IconGauge size={17} />
        </span>
        <span className="indicator-copy">
          <span className="indicator-label">План</span>
          <strong className="indicator-value">
            {fmtInt(plan)} <small>шт</small>
          </strong>
          <span className="indicator-foot">
            макс. {fmtInt(summary.theoretical_max)} · {fmtPct(planProgress)} плана
          </span>
        </span>
      </div>

      <div className="indicator-tile tone-green">
        <span className="indicator-icon">
          <IconCheck size={17} />
        </span>
        <span className="indicator-copy">
          <span className="indicator-label">Факт</span>
          <strong className="indicator-value">
            {fmtInt(fact)} <small>шт</small>
          </strong>
          <span className="indicator-foot">
            {estimate ? 'по циклам · ОТК впереди' : `выпущено ${fmtInt(produced)}`}
          </span>
        </span>
      </div>

      <div className="indicator-tile tone-rust">
        <span className="indicator-icon">
          <IconAlert size={17} />
        </span>
        <span className="indicator-copy">
          <span className="indicator-label">Недовыпуск</span>
          <strong className="indicator-value">
            {fmtInt(shortfall)} <small>шт</small>
          </strong>
          <span className="indicator-foot">
            {shortfallEstimate ? 'оценка сверху' : 'до плана годных'}
          </span>
        </span>
      </div>

      <div className="indicator-tile tone-orange">
        <span className="indicator-icon">
          <IconX size={17} />
        </span>
        <span className="indicator-copy">
          <span className="indicator-label">Брак</span>
          <strong className="indicator-value">
            {fmtInt(rejected)} <small>шт</small>
          </strong>
          <span className="indicator-foot">
            {rejectionRate === null ? 'ОТК не закрыт' : `${fmtPct(rejectionRate)} выпуска`}
          </span>
        </span>
      </div>

      <div className="indicator-tile tone-green">
        <span className="indicator-icon">
          <IconMachine size={17} />
        </span>
        <span className="indicator-copy">
          <span className="indicator-label">Работа</span>
          <strong className="indicator-value">
            {fmtInt(Math.round(runMin))} <small>мин</small>
          </strong>
          <span className="indicator-foot">из {fmtInt(Math.round(summary.observed_planned_min))} плановых</span>
        </span>
      </div>

      <div className="indicator-tile tone-amber">
        <span className="indicator-icon">
          <IconClock size={17} />
        </span>
        <span className="indicator-copy">
          <span className="indicator-label">Простой</span>
          <strong className="indicator-value">
            {fmtInt(Math.round(downtimeMin))} <small>мин</small>
          </strong>
          <span className="indicator-foot">
            {stopsCount} {plural(stopsCount, 'остановка', 'остановки', 'остановок')}
          </span>
        </span>
      </div>

      <div className="indicator-tile tone-steel">
        <span className="indicator-icon">
          <IconActivity size={17} />
        </span>
        <span className="indicator-copy">
          <span className="indicator-label">Доступность</span>
          <strong className="indicator-value">
            {fmtPct(
              live?.availability_so_far !== null && live?.availability_so_far !== undefined
                ? live.availability_so_far * 100
                : summary.availability_pct,
            )}
          </strong>
          <span className="indicator-foot">время работы / наблюдаемое</span>
        </span>
      </div>

      <div className="indicator-tile tone-green">
        <span className="indicator-icon">
          <IconGauge size={17} />
        </span>
        <span className="indicator-copy">
          <span className="indicator-label">Цикл</span>
          <strong className="indicator-value">
            {fmtNum(summary.inputs.ideal_cycle_s?.value ?? null, 0)} <small>с</small>
          </strong>
          <span className="indicator-foot">
            {fmtInt(summary.inputs.active_cavities?.value ?? null)}{' '}
            {plural(
              summary.inputs.active_cavities?.value ?? 0,
              'гнездо',
              'гнезда',
              'гнёзд',
            )}
          </span>
        </span>
      </div>
    </section>
  )
}
