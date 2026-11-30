import { Component, type ErrorInfo, type ReactNode } from 'react'

type Props = { children: ReactNode }
type State = { error: Error | null }

/**
 * Барьер ошибок экрана. Без него сбой рендера (или несовпадение контракта с API) даёт
 * белый экран без подсказки — на защите это выглядит как «ничего не работает».
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Сбой экрана смены:', error, info.componentStack)
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children
    return (
      <div className="screen-error" role="alert">
        <span className="eyebrow">Сбой экрана</span>
        <h1>Не удалось показать смену</h1>
        <p>
          Экран упал при отрисовке. Данные в системе не потеряны: перезагрузите страницу, а если
          ошибка повторится — проверьте, что бэкенд отвечает на <code>/api/ready</code>.
        </p>
        <pre>{error.message}</pre>
        <button type="button" className="primary-button" onClick={() => window.location.reload()}>
          Перезагрузить экран
        </button>
      </div>
    )
  }
}
