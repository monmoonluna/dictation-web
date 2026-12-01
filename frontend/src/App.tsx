import { BrowserRouter } from 'react-router-dom'
import { ErrorBoundary } from '@/components/common/ErrorBoundary'
import { ToastViewport } from '@/components/common/ToastViewport'
import { AppRouter } from '@/routes/AppRouter'

export function App() {
  return (
    <ErrorBoundary>
      <BrowserRouter>
        <AppRouter />
        <ToastViewport />
      </BrowserRouter>
    </ErrorBoundary>
  )
}

export default App
