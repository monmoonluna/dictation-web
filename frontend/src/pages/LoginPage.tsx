import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowLeft, LogIn, UserPlus } from 'lucide-react'
import {
  PawPrintFillIcon,
  ReachingCatPaw,
} from '@/components/cat/CatDoodles'
import { Button } from '@/components/common/Button'
import { StationeryFrame } from '@/components/common/StationeryFrame'
import { ApiError } from '@/patterns/proxy'
import { ROUTES } from '@/routes/paths'
import { authService } from '@/services'
import { TOAST_VARIANTS, useToastStore } from '@/store/toastStore'
import { cn } from '@/utils/cn'

type AuthMode = 'signin' | 'signup'

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const MIN_PASSWORD_LENGTH = 8

export function LoginPage() {
  const navigate = useNavigate()
  const pushToast = useToastStore((state) => state.pushToast)

  const [mode, setMode] = useState<AuthMode>('signin')
  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isSubmitHovered, setIsSubmitHovered] = useState(false)
  const [isSubmitPressed, setIsSubmitPressed] = useState(false)

  const isSignUp = mode === 'signup'

  const handleModeSwitch = (nextMode: AuthMode) => {
    if (isSubmitting) {
      return
    }
    setMode(nextMode)
    setErrorMessage(null)
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (isSubmitting) {
      return
    }
    setErrorMessage(null)

    const trimmedEmail = email.trim()
    if (!trimmedEmail || !password) {
      setErrorMessage('Please enter both your email and password.')
      return
    }

    if (!EMAIL_PATTERN.test(trimmedEmail)) {
      setErrorMessage('Please enter a valid email address.')
      return
    }

    if (isSignUp) {
      if (!fullName.trim()) {
        setErrorMessage('Please enter your name to create an account.')
        return
      }
      if (password.length < MIN_PASSWORD_LENGTH) {
        setErrorMessage(
          `Password must be at least ${MIN_PASSWORD_LENGTH} characters long.`,
        )
        return
      }
      if (password !== confirmPassword) {
        setErrorMessage('Passwords do not match.')
        return
      }
    }

    setIsSubmitting(true)
    try {
      const result = isSignUp
        ? await authService.register(trimmedEmail, password, fullName.trim())
        : await authService.login(trimmedEmail, password)

      pushToast({
        title: isSignUp ? 'Account created' : 'Welcome back',
        description: `Signed in as ${result.user.email}.`,
        variant: TOAST_VARIANTS.SUCCESS,
      })
      navigate(ROUTES.LESSONS)
    } catch (error: unknown) {
      setErrorMessage(
        error instanceof ApiError
          ? error.message
          : 'Unable to sign in right now. Please try again.',
      )
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <StationeryFrame
      className="p-2 shadow-[0_12px_30px_-10px_rgba(36,28,21,0.22)]"
      innerClassName="px-6 py-7 sm:px-8"
    >
      {/* Subtle Stamped Cat Paw Accents */}
      <PawPrintFillIcon className="pointer-events-none absolute right-5 top-5 h-8 w-8 rotate-18 select-none text-ginger-deep opacity-[0.09]" />
      <PawPrintFillIcon className="pointer-events-none absolute bottom-16 left-4 h-7 w-7 -rotate-24 select-none text-ink opacity-[0.07]" />

      {/* Mode Switcher */}
      <div className="relative z-10 mb-6 flex items-center justify-between gap-3">
        <div
          role="tablist"
          aria-label="Authentication mode"
          className="inline-flex rounded-full border border-ink/20 bg-paper p-0.5"
        >
          <button
            type="button"
            role="tab"
            aria-selected={!isSignUp}
            onClick={() => handleModeSwitch('signin')}
            className={cn(
              'rounded-full px-3.5 py-1 font-mono text-[11px] font-bold uppercase tracking-wider transition-colors',
              !isSignUp
                ? 'bg-ink text-paper-soft'
                : 'text-ink-muted hover:text-ink',
            )}
          >
            Sign In
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={isSignUp}
            onClick={() => handleModeSwitch('signup')}
            className={cn(
              'rounded-full px-3.5 py-1 font-mono text-[11px] font-bold uppercase tracking-wider transition-colors',
              isSignUp
                ? 'bg-ink text-paper-soft'
                : 'text-ink-muted hover:text-ink',
            )}
          >
            Sign Up
          </button>
        </div>

        <Link
          to={ROUTES.HOME}
          className="inline-flex items-center gap-1 font-mono text-[11px] uppercase tracking-wider text-ink-muted transition-colors hover:text-ink"
        >
          <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          Home
        </Link>
      </div>

      {/* Heading */}
      <div className="relative z-10 mb-5">
        <h1 className="font-display text-4xl font-bold uppercase tracking-wide text-ink">
          {isSignUp ? 'Create your account' : 'Sign in to Dictation Web'}
        </h1>
        <p className="mt-1 text-sm text-ink-muted">
          {isSignUp
            ? 'Save your personal lessons, practice streak, and listening progress.'
            : 'Pick up your English dictation practice right where you left off.'}
        </p>
      </div>

      {/* Auth Form */}
      <form onSubmit={handleSubmit} noValidate className="relative z-10 space-y-4">
        {isSignUp ? (
          <div>
            <label
              htmlFor="auth-fullname"
              className="mb-1 block font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted"
            >
              Full Name
            </label>
            <input
              id="auth-fullname"
              type="text"
              autoComplete="name"
              value={fullName}
              onChange={(event) => setFullName(event.target.value)}
              placeholder="Your name"
              className="w-full rounded-full border border-ink/25 bg-paper px-4 py-2.5 text-sm text-ink placeholder:text-ink-muted/65 focus:border-ginger focus:outline-none"
            />
          </div>
        ) : null}

        <div>
          <label
            htmlFor="auth-email"
            className="mb-1 block font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted"
          >
            Email
          </label>
          <input
            id="auth-email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="you@example.com"
            className="w-full rounded-full border border-ink/25 bg-paper px-4 py-2.5 text-sm text-ink placeholder:text-ink-muted/65 focus:border-ginger focus:outline-none"
          />
        </div>

        <div>
          <label
            htmlFor="auth-password"
            className="mb-1 block font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted"
          >
            Password
          </label>
          <input
            id="auth-password"
            type="password"
            autoComplete={isSignUp ? 'new-password' : 'current-password'}
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            placeholder="••••••••"
            className="w-full rounded-full border border-ink/25 bg-paper px-4 py-2.5 text-sm text-ink placeholder:text-ink-muted/65 focus:border-ginger focus:outline-none"
          />
        </div>

        {isSignUp ? (
          <div>
            <label
              htmlFor="auth-confirm-password"
              className="mb-1 block font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted"
            >
              Confirm Password
            </label>
            <input
              id="auth-confirm-password"
              type="password"
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(event) => setConfirmPassword(event.target.value)}
              placeholder="••••••••"
              className="w-full rounded-full border border-ink/25 bg-paper px-4 py-2.5 text-sm text-ink placeholder:text-ink-muted/65 focus:border-ginger focus:outline-none"
            />
          </div>
        ) : null}

        {isSignUp ? (
          <div>
            <label
              htmlFor="auth-confirm-password"
              className="mb-1 block font-mono text-[11px] font-bold uppercase tracking-wider text-ink-muted"
            >
              Confirm Password
            </label>
            <input
              id="auth-confirm-password"
              type="password"
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(event) => setConfirmPassword(event.target.value)}
              placeholder="••••••••"
              className="w-full rounded-full border border-ink/25 bg-paper px-4 py-2.5 text-sm text-ink placeholder:text-ink-muted/65 focus:border-ginger focus:outline-none"
            />
          </div>
        ) : null}

        {errorMessage ? (
          <p
            role="alert"
            className="rounded-lg border border-brick/40 bg-brick/10 px-3 py-2 text-xs font-medium text-brick"
          >
            {errorMessage}
          </p>
        ) : null}

        {/* Submit Button with Cat Paw reaching in from the right edge of the card on hover */}
        <div className="relative pt-2">
          <Button
            type="submit"
            size="lg"
            isLoading={isSubmitting}
            className="relative z-10 w-full"
            onMouseEnter={() => setIsSubmitHovered(true)}
            onMouseLeave={() => {
              setIsSubmitHovered(false)
              setIsSubmitPressed(false)
            }}
            onFocus={() => setIsSubmitHovered(true)}
            onBlur={() => setIsSubmitHovered(false)}
            onMouseDown={() => setIsSubmitPressed(true)}
            onMouseUp={() => setIsSubmitPressed(false)}
          >
            {isSignUp ? (
              <>
                <UserPlus className="h-4 w-4" aria-hidden="true" />
                <span>Create Account</span>
              </>
            ) : (
              <>
                <LogIn className="h-4 w-4" aria-hidden="true" />
                <span>Sign In</span>
              </>
            )}
          </Button>

          {/* Cat arm emerges from the exact right edge of the inner card frame and rests over the button */}
          <ReachingCatPaw
            data-testid="reaching-cat-paw"
            className={cn(
              'pointer-events-none absolute -right-6 top-1/2 z-20 h-12 w-28 -translate-y-[42%] transition-transform duration-300 ease-[cubic-bezier(0.34,1.56,0.64,1)] motion-reduce:transition-none sm:-right-8 sm:h-13 sm:w-32',
              isSubmitHovered
                ? isSubmitPressed
                  ? 'translate-x-0 -translate-y-[36%] scale-95'
                  : 'translate-x-0'
                : 'translate-x-[105%]',
            )}
          />
        </div>
      </form>

      <div className="relative z-10 mt-5 border-t border-line/70 pt-4 text-center">
        <Link
          to={ROUTES.LESSONS}
          className="font-mono text-[11px] uppercase tracking-wider text-ink-muted underline decoration-ginger/70 underline-offset-4 transition-colors hover:text-ink"
        >
          {errorMessage}
        </p>
        ) : null}

        {/* Submit Button with Cat Paw reaching in from the right edge of the card on hover */}
        <div className="relative pt-2">
          <Button
            type="submit"
            size="lg"
            className="relative z-10 w-full"
            onMouseEnter={() => setIsSubmitHovered(true)}
            onMouseLeave={() => {
              setIsSubmitHovered(false)
              setIsSubmitPressed(false)
            }}
            onFocus={() => setIsSubmitHovered(true)}
            onBlur={() => setIsSubmitHovered(false)}
            onMouseDown={() => setIsSubmitPressed(true)}
            onMouseUp={() => setIsSubmitPressed(false)}
          >
            {isSignUp ? (
              <>
                <UserPlus className="h-4 w-4" aria-hidden="true" />
                <span>Create Account</span>
              </>
            ) : (
              <>
                <LogIn className="h-4 w-4" aria-hidden="true" />
                <span>Sign In</span>
              </>
            )}
          </Button>

          {/* Cat arm emerges from the exact right edge of the inner card frame and rests over the button */}
          <ReachingCatPaw
            data-testid="reaching-cat-paw"
            className={cn(
              'pointer-events-none absolute -right-6 top-1/2 z-20 h-12 w-28 -translate-y-[42%] transition-transform duration-300 ease-[cubic-bezier(0.34,1.56,0.64,1)] motion-reduce:transition-none sm:-right-8 sm:h-13 sm:w-32',
              isSubmitHovered
                ? isSubmitPressed
                  ? 'translate-x-0 -translate-y-[36%] scale-95'
                  : 'translate-x-0'
                : 'translate-x-[105%]',
            )}
          />
        </div>
      </form>

      <div className="relative z-10 mt-5 border-t border-line/70 pt-4 text-center">
        <Link
          to={ROUTES.LESSONS}
          className="font-mono text-[11px] uppercase tracking-wider text-ink-muted underline decoration-ginger/70 underline-offset-4 transition-colors hover:text-ink"
        >
          Continue as guest to Lesson Library
        </Link>
      </div>
    </StationeryFrame>
  )
}
