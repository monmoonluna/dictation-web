import { GlobalJobTracker } from './GlobalJobTracker'

/**
 * Floating mount point for Stage 3's GlobalJobTracker (Observer Pattern #13).
 * Mounted inside MainLayout so realtime job notifications persist across route changes.
 */
export function JobTrackerSlot() {
  return (
    <div
      id="global-job-tracker-slot"
      aria-live="polite"
      className="pointer-events-none fixed bottom-18 left-5 z-40 flex flex-col gap-2"
    >
      <GlobalJobTracker />
    </div>
  )
}
