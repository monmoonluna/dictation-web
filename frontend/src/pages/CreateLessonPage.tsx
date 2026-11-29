import { Link } from 'react-router-dom'
import { Button } from '@/components/common/Button'
import { Card } from '@/components/common/Card'
import { EmptyState } from '@/components/common/EmptyState'
import { ROUTES } from '@/routes/paths'

export function CreateLessonPage() {
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-line pb-5">
        <div>
          <h1 className="font-display text-4xl font-bold uppercase tracking-wide text-ink sm:text-5xl">
            Create Dictation Lesson
          </h1>
          <p className="mt-1.5 text-sm text-ink-muted">
            Paste a YouTube link or upload an audio file to automatically transcribe and split sentences.
          </p>
        </div>
        <Link to={ROUTES.LESSONS}>
          <Button variant="outline">Back to Library</Button>
        </Link>
      </div>

      <Card
        commentTag="// NEW LESSON"
        title="Add YouTube URL or Audio File"
        description="Supports MP3, WAV, MP4, M4A uploads and captioned YouTube links with live processing progress."
        cornerPin="spark"
      >
        <EmptyState
          title="Ready to turn audio into practice"
          description="Upload a short clip or paste a video link here. Processing runs in the background so you can keep browsing while your lesson is prepared."
        />
      </Card>
    </div>
  )
}
