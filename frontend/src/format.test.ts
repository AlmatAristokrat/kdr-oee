import { describe, expect, it } from 'vitest'
import {
  fmtDate,
  fmtDateTime,
  fmtDuration,
  fmtFractionPct,
  fmtInt,
  fmtMinutesShort,
  fmtNum,
  fmtPct,
  fmtTime,
  fmtWeekday,
  plural,
  stateLabel,
} from './format'

// ru-RU разделяет разряды неразрывным пробелом: в ожиданиях приводим его к обычному.
const plain = (value: string): string => value.replace(/\u00A0/g, ' ')

describe('числа', () => {
  it('целые — с разрядами, пустое значение — прочерк', () => {
    expect(plain(fmtInt(1500))).toBe('1 500')
    expect(plain(fmtInt(1368))).toBe('1 368')
    expect(fmtInt(0)).toBe('0')
    expect(fmtInt(null)).toBe('—')
    expect(fmtInt(undefined)).toBe('—')
  })

  it('доли — с запятой и нужным числом знаков', () => {
    expect(plain(fmtNum(88.888888888, 2))).toBe('88,89')
    expect(plain(fmtNum(30.5, 1))).toBe('30,5')
    expect(plain(fmtNum(95, 2))).toBe('95,00')
    expect(fmtNum(null)).toBe('—')
  })

  it('проценты отделены пробелом, доли умножаются на 100', () => {
    expect(plain(fmtPct(76, 2))).toBe('76,00 %')
    expect(plain(fmtPct(88.89))).toBe('88,9 %')
    expect(plain(fmtFractionPct(0.8888888888888888, 2))).toBe('88,89 %')
    expect(plain(fmtFractionPct(0.95))).toBe('95,0 %')
    expect(fmtPct(null)).toBe('—')
    expect(fmtFractionPct(undefined)).toBe('—')
  })
})

describe('время', () => {
  it('время смены показывается в часовом поясе завода', () => {
    expect(fmtTime('2026-11-01T09:40:00+05:00')).toBe('09:40')
    // 04:40 UTC — это 09:40 в Алматы (UTC+5), а не 04:40 на машине тестов
    expect(fmtTime('2026-11-01T04:40:00Z')).toBe('09:40')
    expect(fmtTime(null)).toBe('—')
  })

  it('дата, день недели и дата-время — по-русски', () => {
    expect(fmtDate('2026-11-01T08:00:00+05:00')).toBe('1 ноября')
    expect(fmtWeekday('2026-11-01T08:00:00+05:00')).toBe('вс')
    expect(plain(fmtDateTime('2026-11-01T09:40:00+05:00'))).toBe('1 нояб., 09:40')
  })

  it('длительность: секунды, минуты и часы', () => {
    expect(fmtDuration(30)).toBe('30 мин')
    expect(plain(fmtDuration(30.5))).toBe('30,5 мин')
    expect(fmtDuration(0.5)).toBe('30 с')
    expect(fmtDuration(90)).toBe('1 ч 30 мин')
    expect(fmtDuration(120)).toBe('2 ч')
    expect(fmtDuration(null)).toBe('—')
    expect(fmtMinutesShort(20)).toBe('20 мин')
  })

  it('состояния станка названы по-русски', () => {
    expect(stateLabel('RUN')).toBe('Работа')
    expect(stateLabel('STOP')).toBe('Остановка')
    expect(stateLabel('BREAK')).toBe('Перерыв')
    expect(stateLabel('NO_SIGNAL')).toBe('Нет связи')
    expect(stateLabel('END')).toBe('Смена закрыта')
    expect(stateLabel(null)).toBe('Нет данных')
  })
})

describe('plural', () => {
  const stops = (count: number) => plural(count, 'остановка', 'остановки', 'остановок')

  it('выбирает форму по правилам русского языка', () => {
    expect(stops(1)).toBe('остановка')
    expect(stops(21)).toBe('остановка')
    expect(stops(2)).toBe('остановки')
    expect(stops(22)).toBe('остановки')
    expect(stops(5)).toBe('остановок')
    expect(stops(11)).toBe('остановок')
    expect(stops(111)).toBe('остановок')
    expect(stops(0)).toBe('остановок')
  })
})
