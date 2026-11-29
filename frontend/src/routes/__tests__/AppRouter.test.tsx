import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it } from 'vitest'
import { ToastViewport } from '@/components/common/ToastViewport'
import { AppRouter } from '@/routes/AppRouter'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useToastStore } from '@/store/toastStore'

function renderAtRoute(initialRoute: string) {
  return render(
    <MemoryRouter initialEntries={[initialRoute]}>
      <AppRouter />
      <ToastViewport />
    </MemoryRouter>,
  )
}

describe('AppRouter', () => {
  beforeEach(() => {
    useAppConfigStore.getState().resetConfig()
    useToastStore.getState().clearToasts()
  })

  it('renders a dedicated Home page and simplified 4-item bottom menu', () => {
    renderAtRoute('/')
    expect(
      screen.getByRole('heading', { name: /curious ears/i }),
    ).toBeInTheDocument()
    expect(screen.queryByText(/import media/i)).not.toBeInTheDocument()
    expect(screen.queryByText(/boops:/i)).not.toBeInTheDocument()

    // Bottom navigation only includes Home, Library, Journal, Admin
    const nav = screen.getByRole('navigation', { name: /main navigation/i })
    expect(nav).toHaveTextContent(/home/i)
    expect(nav).toHaveTextContent(/library/i)
    expect(nav).toHaveTextContent(/journal/i)
    expect(nav).toHaveTextContent(/admin/i)
    expect(nav).not.toHaveTextContent(/create/i)
    expect(nav).not.toHaveTextContent(/practice/i)

    const homeLink = screen.getByRole('link', { name: /^home$/i })
    expect(homeLink.className).toContain('font-bold')
    expect(homeLink.className).toContain('text-ginger-deep')
  })

  it('renders Library with 2-col grid and collapses to 1-col when advanced search sidebar opens', async () => {
    const user = userEvent.setup()
    renderAtRoute('/lessons')

    expect(
      screen.getByRole('heading', { name: /lesson library/i }),
    ).toBeInTheDocument()

    const grid = screen.getByTestId('library-card-grid')
    expect(grid.className).toContain('sm:grid-cols-2')

    const toggleButton = screen.getByRole('button', {
      name: /toggle advanced search/i,
    })
    await user.click(toggleButton)

    expect(
      screen.getByRole('complementary', { name: /advanced lesson search/i }),
    ).toBeInTheDocument()
    const collapsedGrid = screen.getByTestId('library-card-grid')
    expect(collapsedGrid.className).toContain('grid-cols-1')
    expect(collapsedGrid.className).not.toContain('sm:grid-cols-2')

    // Filter by keyword inside the sidebar
    const searchInput = screen.getByLabelText(/keyword or tag/i)
    await user.type(searchInput, 'London')
    expect(
      screen.getByText(/ordering coffee like a local in london/i),
    ).toBeInTheDocument()
    expect(screen.getByText(/showing 1 of 9 lessons/i)).toBeInTheDocument()
  })

  it('keeps Library nav item active on Practice Player and Create Lesson subroutes', () => {
    renderAtRoute('/practice/demo-lesson-42')
    expect(
      screen.getByRole('heading', { name: /practice player/i }),
    ).toBeInTheDocument()
    expect(screen.getByText(/lesson: demo-lesson-42/i)).toBeInTheDocument()
    const libraryLink = screen.getByRole('link', { name: /^library$/i })
    expect(libraryLink.className).toContain('font-bold')
    expect(libraryLink.className).toContain('text-ginger-deep')
  })

  it('renders the Login / Sign Up stationery card with reaching cat paw interaction', async () => {
    const user = userEvent.setup()
    renderAtRoute('/login')
    expect(
      screen.getByRole('heading', { name: /sign in to dictation web/i }),
    ).toBeInTheDocument()

    const paw = screen.getByTestId('reaching-cat-paw')
    expect(paw.getAttribute('class')).toContain('translate-x-[105%]')

    const submitButton = screen.getByRole('button', { name: /^sign in$/i })
    await user.hover(submitButton)
    expect(paw.getAttribute('class')).toContain('translate-x-0')

    await user.click(screen.getByRole('tab', { name: /sign up/i }))
    expect(
      screen.getByRole('heading', { name: /create your account/i }),
    ).toBeInTheDocument()
  })

  it('renders the 404 fallback page for unknown routes', () => {
    renderAtRoute('/does-not-exist')
    expect(
      screen.getByRole('heading', { name: /page not found/i }),
    ).toBeInTheDocument()
  })

  it('exposes Mock mode, Paw cursor, and Focus mode inside the settings gear dropdown', async () => {
    const user = userEvent.setup()
    renderAtRoute('/')

    const boopButton = screen.getByRole('button', {
      name: /boop the cat for a dictation tip/i,
    })
    await user.click(boopButton)
    expect(screen.getByText(/\/\/ cat tip/i)).toBeInTheDocument()

    const settingsButton = screen.getByRole('button', {
      name: /open settings/i,
    })
    await user.click(settingsButton)

    const apiToggle = screen.getByRole('menuitem', {
      name: /toggle api mode/i,
    })
    expect(apiToggle).toHaveTextContent(/mock mode/i)
    await user.click(apiToggle)
    expect(apiToggle).toHaveTextContent(/real api/i)
    expect(
      screen.getByText(/switched to real backend mode/i),
    ).toBeInTheDocument()

    const pawToggle = screen.getByRole('menuitem', {
      name: /toggle paw cursor/i,
    })
    expect(document.documentElement.dataset.pawCursor).toBe('on')
    await user.click(pawToggle)
    expect(document.documentElement.dataset.pawCursor).toBe('off')

    const focusToggle = screen.getByRole('menuitem', {
      name: /toggle focus mode/i,
    })
    await user.click(focusToggle)
    expect(
      screen.queryByRole('button', {
        name: /boop the cat for a dictation tip/i,
      }),
    ).not.toBeInTheDocument()
  })
})
