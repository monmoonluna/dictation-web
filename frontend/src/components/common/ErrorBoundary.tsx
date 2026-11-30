import { Component, Fragment, type ErrorInfo, type ReactNode } from 'react'
import { AlertTriangle } from 'lucide-react'
import { Button } from './Button'
import { StationeryFrame } from './StationeryFrame'

interface ErrorBoundaryProps {
  children: ReactNode
}

interface ErrorBoundaryState {
  hasError: boolean
  errorMessage: string
  resetKey: number
}

export class ErrorBoundary extends Component<
  ErrorBoundaryProps,
  ErrorBoundaryState
> {
  public state: ErrorBoundaryState = {
    hasError: false,
    errorMessage: '',
    resetKey: 0,
  }

  public static getDerivedStateFromError(
    error: Error,
  ): Partial<ErrorBoundaryState> {
    return {
      hasError: true,
      errorMessage: error.message || 'An unexpected rendering error occurred.',
    }
  }

  public componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error('Unhandled React error:', error, info)
  }

  private handleReset = (): void => {
    this.setState((prev) => ({
      hasError: false,
      errorMessage: '',
      resetKey: prev.resetKey + 1,
    }))
  }

  public render(): ReactNode {
    if (this.state.hasError) {
      return (
        <div className="flex min-h-screen items-center justify-center p-6">
          <StationeryFrame
            className="w-full max-w-md shadow-[0_12px_30px_-10px_rgba(36,28,21,0.24)]"
            innerClassName="p-6 text-center"
          >
            <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full border border-brick/40 bg-brick/10 text-brick">
              <AlertTriangle className="h-6 w-6" aria-hidden="true" />
            </div>
            <h1 className="font-display text-2xl font-bold uppercase tracking-wide text-ink">
              Something went wrong
            </h1>
            <p className="mt-2 text-sm text-ink-muted">
              {this.state.errorMessage}
            </p>
            <div className="mt-5 flex justify-center gap-2">
              <Button variant="outline" onClick={this.handleReset}>
                Try again
              </Button>
              <Button onClick={() => window.location.assign('/')}>
                Reload studio
              </Button>
            </div>
          </StationeryFrame>
        </div>
      )
    }

    return <Fragment key={this.state.resetKey}>{this.props.children}</Fragment>
  }
}
