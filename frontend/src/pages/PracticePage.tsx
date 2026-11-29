import { Link, useParams } from 'react-router-dom'
import { CatIllustration } from '@/components/cat/CatIllustration'
import { Badge } from '@/components/common/Badge'
import { Button } from '@/components/common/Button'
import { Card } from '@/components/common/Card'
import { CAT_ASSETS } from '@/config/catAssets'
import { ROUTES } from '@/routes/paths'

export function PracticePage() {
  const { lessonId } = useParams<{ lessonId: string }>()

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-line pb-5">
        <div>
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-display text-4xl font-bold uppercase tracking-wide text-ink sm:text-5xl">
              Practice Player
            </h1>
            {lessonId ? <Badge tone="neutral">Lesson: {lessonId}</Badge> : null}
          </div>
          <p className="mt-1.5 text-sm text-ink-muted">
            Listen sentence by sentence, adjust playback speed, and check word-by-word accuracy.
          </p>
        </div>
        <Link to={ROUTES.LESSONS}>
          <Button variant="outline">Back to Library</Button>
        </Link>
      </div>

      <Card
        commentTag="// DICTATION SESSION"
        title="Listening & Typing Workspace"
        description="Replay individual sentences, slow down difficult phrases, and reveal hints whenever you get stuck."
        cornerPin="paw"
      >
        <div className="grid items-center gap-6 rounded-sm border border-dashed border-ink/25 bg-paper/60 p-6 md:grid-cols-12">
          <div className="flex justify-center md:col-span-4">
            <CatIllustration
              src={CAT_ASSETS.headphones}
              alt="Cat wearing studio headphones"
              className="h-44 w-44"
            />
          </div>
          <div className="space-y-3 md:col-span-8">
            <p className="font-mono text-xs uppercase tracking-widest text-ginger">
              // AUDIO SESSION
            </p>
            <h3 className="font-display text-3xl font-bold uppercase tracking-wide text-ink">
              Lesson &ldquo;{lessonId || 'demo-lesson-1'}&rdquo;
            </h3>
            <p className="text-sm leading-relaxed text-ink-muted">
              Switch between Full Dictation and Cloze Mode, adjust playback from
              0.5x to 1.5x, and review instant color-coded feedback after every
              sentence.
            </p>
          </div>
        </div>
      </Card>
    </div>
  )
}
