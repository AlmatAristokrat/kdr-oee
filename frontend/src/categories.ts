import type { StopCategory } from './api'

export const CATEGORY_COLORS: Record<StopCategory, string> = {
  поломка: '#e2603f',
  переналадка: '#f2a42a',
  'ожидание сырья': '#7fa6b8',
  иное: '#92999c',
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
