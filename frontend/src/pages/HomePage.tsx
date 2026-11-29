import { Link } from 'react-router-dom'
import { CatIllustration } from '@/components/cat/CatIllustration'
import { Button } from '@/components/common/Button'
import { Card } from '@/components/common/Card'
import { CAT_ASSETS } from '@/config/catAssets'
import { ROUTES } from '@/routes/paths'

export function HomePage() {
  return (
    <section className="grid min-h-[calc(100vh-10rem)] items-center gap-10 lg:grid-cols-12">
      {/* Left: Editorial Hero */}
      <div className="space-y-8 lg:col-span-7">
        <div className="font-mono text-[11px] uppercase tracking-[0.18em] text-ink-muted">
          <p>ENGLISH DICTATION STUDIO</p>
          <p>LISTEN • TYPE • MASTER EVERY WORD</p>
          <span className="mt-2.5 block h-0.5 w-8 bg-ink" />
        </div>

        {/* Ultra-tall condensed poster headline + // DAILY REMINDER card beside it */}
        <div className="flex flex-col gap-6 sm:flex-row sm:items-start sm:gap-8">
          <div className="relative inline-block shrink-0">
            <h1
              className="flex flex-col gap-1 font-poster text-[6.25rem] uppercase leading-[0.98] tracking-[0.01em] text-ink sm:text-[8.25rem] lg:text-[10rem]"
              style={{ WebkitTextStroke: '0.022em currentColor' }}
            >
              <span>Curious Ears</span>
              <span>Sharp Writing</span>
            </h1>
          </div>

          <div className="w-full max-w-[230px] sm:mt-6">
            <Card
              variant="note"
              commentTag="// DAILY REMINDER"
              cornerPin="heart"
              className="bg-transparent p-4 shadow-none transition-all duration-200 ease-out hover:-translate-y-1.5 hover:border-ink/50 hover:bg-paper-soft/90 hover:shadow-[0_10px_24px_-8px_rgba(31,27,24,0.22)]"
            >
              <p className="font-mono text-xs uppercase leading-relaxed tracking-wider text-ink">
                LISTEN CLOSELY.
                <br />
                CATCH EVERY WORD.
                <br />
                CHASE FLUENCY.
              </p>
            </Card>
          </div>
        </div>

        <div className="flex items-center gap-3 font-mono text-xs leading-relaxed text-ink-muted">
          <p>
            Turn YouTube videos and audio files into interactive
            <br />
            sentence-by-sentence English dictation lessons.
          </p>
        </div>

        <div className="pt-1">
          <Link to={ROUTES.LESSONS}>
            <Button variant="editorial">Explore Lesson Library</Button>
          </Link>
        </div>
      </div>

      {/* Right: Framed Rectangular White Photo Print on Cardboard */}
      <div className="flex items-center justify-center lg:col-span-5">
        <div className="w-full max-w-sm border border-ink/10 bg-white p-3 pb-8 shadow-[0_14px_30px_-12px_rgba(31,27,24,0.35)]">
          <CatIllustration
            src={CAT_ASSETS.heroStack}
            alt="Chilling cat wearing headphones"
            blendMode="normal"
            className="h-[420px] w-full overflow-hidden sm:h-[460px] lg:h-[500px]"
            imgClassName="h-full w-full object-cover object-center"
          />
        </div>
      </div>
    </section>
  )
}
