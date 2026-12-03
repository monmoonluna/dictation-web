import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it } from 'vitest'
import { ToastViewport } from '@/components/common/ToastViewport'
import { LessonCard } from '@/features/library/LessonCard'
import { LessonLibraryPage } from '@/pages/LessonLibraryPage'
import { apiClient, resetMockHttpClient } from '@/patterns/proxy'
import { useAppConfigStore } from '@/store/appConfigStore'
import { useAuthStore } from '@/store/authStore'
import { useToastStore } from '@/store/toastStore'
import { LESSON_STATUS, LESSON_VISIBILITY, MEDIA_SOURCE_KINDS } from '@/types'

function renderLibrary() {
  return render(
    <MemoryRouter initialEntries={['/lessons']}>
      <LessonLibraryPage />
      <ToastViewport />
    </MemoryRouter>,
  )
}

describe('LessonLibraryPage CRUD & visibility actions', () => {
  beforeEach(() => {
    useAppConfigStore.getState().resetConfig()
    useAuthStore.getState().clearSession()
    useToastStore.getState().clearToasts()
    resetMockHttpClient()
    apiClient.invalidateCache()
  })

  it('never nests <button> inside <a> and shows management controls only on owned lessons', async () => {
    const { container } = renderLibrary()
    await screen.findByTestId('library-card-grid')
    expect(container.querySelectorAll('a button')).toHaveLength(0)

    const owned = screen
      .getByText(/engineering standup & sprint demo phrases/i)
      .closest('article')!
    expect(within(owned).getByRole('button', { name: /edit lesson/i })).toBeInTheDocument()

    const publicOther = screen
      .getByText(/ordering coffee like a local in london/i)
      .closest('article')!
    expect(within(publicOther).queryByRole('button', { name: /edit lesson/i })).not.toBeInTheDocument()
  })

  it('edits metadata, submits a ready private lesson for review, and deletes with ConfirmDialog', async () => {
    const user = userEvent.setup()
    renderLibrary()
    await screen.findByTestId('library-card-grid')

    const owned = screen
      .getByText(/engineering standup & sprint demo phrases/i)
      .closest('article')!
    await user.click(within(owned).getByRole('button', { name: /edit lesson/i }))
    const dialog = screen.getByRole('dialog', { name: /edit lesson/i })
    const titleInput = within(dialog).getByLabelText(/lesson title/i)
    await user.clear(titleInput)
    await user.type(titleInput, 'Daily Standup Phrases')
    await user.selectOptions(within(dialog).getByLabelText(/cefr level/i), 'B2')
    await user.click(within(dialog).getByRole('button', { name: /save changes/i }))
    expect(await screen.findByText('Daily Standup Phrases')).toBeInTheDocument()

    const updatedCard = screen.getByText('Daily Standup Phrases').closest('article')!
    await user.click(within(updatedCard).getByRole('button', { name: /submit for review/i }))
    expect(await within(updatedCard).findByText(/pending review/i)).toBeInTheDocument()

    await user.click(within(updatedCard).getByRole('button', { name: /delete lesson/i }))
    const confirmDialog = screen.getByRole('dialog')
    await user.click(within(confirmDialog).getByRole('button', { name: /^delete$/i }))
    expect(screen.queryByText('Daily Standup Phrases')).not.toBeInTheDocument()
  })

  it('disables Submit for review when lesson status is not ready', () => {
    render(
      <MemoryRouter>
        <LessonCard
          lesson={{
            id: 'draft-1',
            title: 'Draft Clip',
            sourceKind: MEDIA_SOURCE_KINDS.LOCAL_FILE,
            language: 'en',
            level: null,
            visibility: LESSON_VISIBILITY.PRIVATE,
            status: LESSON_STATUS.DRAFT,
            tags: [],
            durationSeconds: 0,
            sentenceCount: 0,
            ownerId: 'me',
          }}
          canManage
          onEdit={() => {}}
          onToggleVisibility={() => {}}
          onDelete={() => {}}
        />
      </MemoryRouter>,
    )
    expect(screen.getByRole('button', { name: /submit for review/i })).toBeDisabled()
  })

  it('closes EditLessonDialog on Escape and supports switching pending review back to private', async () => {
    const user = userEvent.setup()
    renderLibrary()
    await screen.findByTestId('library-card-grid')

    const pendingCard = screen
      .getByText(/answering behavioral questions with the star method/i)
      .closest('article')!
    await user.click(within(pendingCard).getByRole('button', { name: /edit lesson/i }))
    expect(screen.getByRole('dialog', { name: /edit lesson/i })).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog', { name: /edit lesson/i })).not.toBeInTheDocument()

    await user.click(within(pendingCard).getByRole('button', { name: /make private/i }))
    expect(await within(pendingCard).findByText(/personal/i)).toBeInTheDocument()
  })
})
