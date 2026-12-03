import { useState } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { ConfirmDialog } from '../ConfirmDialog'

describe('ConfirmDialog', () => {
  it('focuses cancel on open, keeps focus stable across parent re-renders, traps Tab, and restores focus on close', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn()

    function DialogHarness() {
      const [open, setOpen] = useState(false)
      const [tick, setTick] = useState(0)
      return (
        <div>
          <button type="button" onClick={() => setOpen(true)}>
            Open Dialog
          </button>
          <button type="button" onClick={() => setTick((n) => n + 1)}>
            Tick {tick}
          </button>
          <ConfirmDialog
            open={open}
            title="Restart lesson?"
            description={`Clears scored progress (tick ${tick}).`}
            cancelLabel="Keep Progress"
            confirmLabel="Restart Lesson"
            onCancel={() => setOpen(false)}
            onConfirm={() => {
              onConfirm()
              setOpen(false)
            }}
          />
        </div>
      )
    }

    render(<DialogHarness />)
    const triggerBtn = screen.getByRole('button', { name: /open dialog/i })
    await user.click(triggerBtn)

    const cancelBtn = screen.getByRole('button', { name: /keep progress/i })
    const confirmBtn = screen.getByRole('button', { name: /restart lesson/i })
    expect(document.activeElement).toBe(cancelBtn)

    // Tab moves focus to Confirm; parent re-render with fresh inline onCancel must NOT yank focus back
    await user.tab()
    expect(document.activeElement).toBe(confirmBtn)
    fireEvent.click(screen.getByRole('button', { name: /tick 0/i }))
    expect(document.activeElement).toBe(confirmBtn)

    // Tab past last button wraps cleanly back to Cancel; Shift+Tab wraps back to Confirm
    await user.tab()
    expect(document.activeElement).toBe(cancelBtn)
    await user.tab({ shift: true })
    expect(document.activeElement).toBe(confirmBtn)

    // Escape closes dialog and restores focus to the triggering button
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(document.activeElement).toBe(triggerBtn)
    expect(onConfirm).not.toHaveBeenCalled()
  })

  it('closes when clicking the backdrop overlay', () => {
    const onCancel = vi.fn()
    render(
      <ConfirmDialog
        open={true}
        title="Confirm action"
        description="Proceed?"
        onCancel={onCancel}
        onConfirm={vi.fn()}
      />,
    )

    const dialog = screen.getByRole('dialog')
    fireEvent.mouseDown(dialog.parentElement!)
    expect(onCancel).toHaveBeenCalledTimes(1)
  })

  it('restores focus to an explicit returnFocusTo element even when the original menu item unmounts on open', async () => {
    const user = userEvent.setup()

    function UnmountingMenuHarness() {
      const [menuOpen, setMenuOpen] = useState(false)
      const [confirmOpen, setConfirmOpen] = useState(false)
      const [triggerEl, setTriggerEl] = useState<HTMLButtonElement | null>(null)

      return (
        <div>
          <button
            ref={setTriggerEl}
            type="button"
            onClick={() => setMenuOpen((prev) => !prev)}
          >
            Dock Trigger
          </button>
          {menuOpen ? (
            <button
              type="button"
              onClick={() => {
                setMenuOpen(false)
                setConfirmOpen(true)
              }}
            >
              Transient Menu Item
            </button>
          ) : null}
          <ConfirmDialog
            open={confirmOpen}
            title="Restart?"
            description="Clears progress."
            returnFocusTo={triggerEl}
            onCancel={() => setConfirmOpen(false)}
            onConfirm={() => setConfirmOpen(false)}
          />
        </div>
      )
    }

    render(<UnmountingMenuHarness />)
    const dockTrigger = screen.getByRole('button', { name: /dock trigger/i })
    await user.click(dockTrigger)
    await user.click(
      screen.getByRole('button', { name: /transient menu item/i }),
    )

    expect(screen.getByRole('dialog')).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(document.activeElement).toBe(dockTrigger)
  })
})
