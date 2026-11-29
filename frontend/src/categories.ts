import type { StopCategory } from './api'

export const CATEGORY_COLORS: Record<StopCategory, string> = {
  поломка: '#ff6b45',
  переналадка: '#f2b24a',
  'ожидание сырья': '#78c7b0',
  иное: '#869a8f',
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
