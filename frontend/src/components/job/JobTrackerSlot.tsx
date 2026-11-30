/**
 * Reserved floating mount point for Stage 3's GlobalJobTracker (Observer Pattern).
 * Keeping this slot mounted inside MainLayout allows realtime job notifications
 * to persist across route changes without restructuring the shell layout.
 */
export function JobTrackerSlot() {
  return (
    <div
      id="global-job-tracker-slot"
      aria-live="polite"
      className="pointer-events-none fixed bottom-18 left-5 z-40 flex flex-col gap-2"
    />
  )
}
