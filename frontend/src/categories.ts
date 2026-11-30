import type { StopCategory } from './api'

export const CATEGORY_COLORS: Record<StopCategory, string> = {
  поломка: '#b4451f',
  переналадка: '#8a5b06',
  'ожидание сырья': '#2c6b77',
  иное: '#6d766e',
}

export const CATEGORY_HINTS: Record<StopCategory, string> = {
  поломка: 'Неисправность станка или оснастки',
  переналадка: 'Смена формы, настройка, ТО',
  'ожидание сырья': 'Нет гранулы, упаковки или транспорта',
  иное: 'Организационная причина',
}

export const categoryLabel = (category: StopCategory | null | undefined): string => {
  if (!category) return 'Без причины'
  return category.charAt(0).toUpperCase() + category.slice(1)
}
