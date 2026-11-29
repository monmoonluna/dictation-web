import { Link } from 'react-router-dom'
import { Button } from '@/components/common/Button'
import { EmptyState } from '@/components/common/EmptyState'
import { ROUTES } from '@/routes/paths'

export function NotFoundPage() {
  return (
    <div className="py-12">
      <div className="mb-4 text-center">
        <h1 className="font-display text-5xl font-bold uppercase tracking-wide text-ink">
          Page not found
        </h1>
      </div>
      <EmptyState
        title="This cat wandered off the map"
        description="The page you requested does not exist or has been moved."
        action={
          <Link to={ROUTES.LESSONS}>
            <Button withPaw>Return to Lesson Library</Button>
          </Link>
        }
      />
    </div>
  )
}
