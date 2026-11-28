const PLANT_TIME_ZONE = 'Asia/Almaty'

const integer = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 0 })
const decimal = new Intl.NumberFormat('ru-RU', {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
})
const decimal2 = new Intl.NumberFormat('ru-RU', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})
const digitFormatters = new Map<number, Intl.NumberFormat>()

export const fmtInt = (value: number | null | undefined): string =>
  value === null || value === undefined ? '—' : integer.format(value)

export const fmtNum = (value: number | null | undefined, digits = 1): string => {
  if (value === null || value === undefined) return '—'
  if (digits === 1) return decimal.format(value)
  if (digits === 2) return decimal2.format(value)
  let formatter = digitFormatters.get(digits)
  if (!formatter) {
    formatter = new Intl.NumberFormat('ru-RU', {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    })
    digitFormatters.set(digits, formatter)
  }
  return formatter.format(value)
}

export const fmtPct = (value: number | null | undefined, digits = 1): string =>
  value === null || value === undefined ? '—' : `${fmtNum(value, digits)} %`

export const fmtFractionPct = (value: number | null | undefined, digits = 1): string =>
  value === null || value === undefined ? '—' : fmtPct(value * 100, digits)

export const fmtTime = (iso: string | null | undefined): string => {
  if (!iso) return '—'
  return new Intl.DateTimeFormat('ru-RU', {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone: PLANT_TIME_ZONE,
  }).format(new Date(iso))
}

export const fmtDate = (iso: string): string =>
  new Intl.DateTimeFormat('ru-RU', {
    day: 'numeric',
    month: 'long',
    timeZone: PLANT_TIME_ZONE,
  }).format(new Date(iso))

export const fmtWeekday = (iso: string): string =>
  new Intl.DateTimeFormat('ru-RU', {
    weekday: 'short',
    timeZone: PLANT_TIME_ZONE,
  }).format(new Date(iso))

export const fmtDateTime = (iso: string): string =>
  new Intl.DateTimeFormat('ru-RU', {
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone: PLANT_TIME_ZONE,
  }).format(new Date(iso))

export function fmtDuration(minutes: number | null | undefined): string {
  if (minutes === null || minutes === undefined) return '—'
  if (minutes < 1) return `${Math.round(minutes * 60)} с`
  if (minutes < 60) return `${fmtNum(minutes, Number.isInteger(minutes) ? 0 : 1)} мин`
  const hours = Math.floor(minutes / 60)
  const rest = Math.round(minutes % 60)
  return rest ? `${hours} ч ${rest} мин` : `${hours} ч`
}

export function plural(count: number, one: string, few: string, many: string): string {
  const mod10 = count % 10
  const mod100 = count % 100
  if (mod10 === 1 && mod100 !== 11) return one
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) return few
  return many
}

export const fmtMinutesShort = (minutes: number): string =>
  `${fmtNum(minutes, Number.isInteger(minutes) ? 0 : 1)} мин`

export const stateLabel = (state: string | null | undefined): string => {
  switch (state) {
    case 'RUN':
      return 'Работа'
    case 'STOP':
      return 'Остановка'
    case 'BREAK':
      return 'Перерыв'
    case 'NO_SIGNAL':
      return 'Нет связи'
    case 'END':
      return 'Смена закрыта'
    default:
      return 'Нет данных'
  }
}
