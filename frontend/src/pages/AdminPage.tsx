import { Card } from '@/components/common/Card'
import { EmptyState } from '@/components/common/EmptyState'

export function AdminPage() {
  return (
    <div className="space-y-5">
      <div className="flex shrink-0 flex-wrap items-end justify-between gap-4 border-b border-line pb-4">
        <div>
          <h1 className="font-display text-4xl font-bold uppercase tracking-wide text-ink sm:text-5xl">
            Admin Console
          </h1>
          <p className="mt-1 text-sm text-ink-muted">
            Manage learner accounts, review public lessons, and monitor transcription activity.
          </p>
        </div>
      </div>

      <Card
        title="Management Console"
        description="Review submitted public lessons, account statuses, and active media processing queues."
      >
        <EmptyState
          title="Everything is quiet"
          description="User records, public lesson approvals, and background job logs will appear in this console."
        />
      </Card>
    </div>
  )
}
