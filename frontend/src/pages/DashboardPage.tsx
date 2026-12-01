import { Card } from '@/components/common/Card'
import { EmptyState } from '@/components/common/EmptyState'

export function DashboardPage() {
  return (
    <div className="space-y-6">
      <div className="border-b border-line pb-5">
        <h1 className="font-display text-4xl font-bold uppercase tracking-wide text-ink sm:text-5xl">
          Progress &amp; Statistics
        </h1>
        <p className="mt-1.5 text-sm text-ink-muted">
          Track your listening accuracy over time, daily practice streak, and tricky vocabulary.
        </p>
      </div>

      <Card
        commentTag="// YOUR ACTIVITY"
        title="Learning Overview"
        description="Complete dictation sessions to build your streak and highlight words that need extra review."
        cornerPin="heart"
      >
        <EmptyState
          title="No practice history yet"
          description="Your completed lessons, accuracy trends, and frequently missed words will appear here once you finish a session."
        />
      </Card>
    </div>
  )
}
