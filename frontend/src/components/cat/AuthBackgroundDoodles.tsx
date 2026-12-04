import {
  FishDoodle,
  HeadphonesDoodle,
  PawPrintFillIcon,
  PawStampIcon,
  VocabCardDoodle,
  YarnBallIcon,
} from '@/components/cat/CatDoodles'

/**
 * Ambient ink-sketched SVG doodles scattered around the Auth screen edges
 * (fish, vocabulary notes, headphones, yarn balls, and cat paw prints).
 */
export function AuthBackgroundDoodles() {
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 z-0 select-none overflow-hidden text-ink"
    >
      {/* Top-Left Cluster: Fish + Paw + Vocabulary */}
      <FishDoodle className="absolute left-[6%] top-[9%] h-14 w-24 -rotate-12 opacity-[0.18]" />
      <PawPrintFillIcon className="absolute left-[18%] top-[18%] h-7 w-7 rotate-24 opacity-[0.14]" />
      <span className="absolute left-[8%] top-[27%] hidden -rotate-6 font-mono text-xs uppercase tracking-[0.22em] opacity-[0.22] md:block">
        [ˈlɪs.ən] • listen
      </span>

      {/* Mid-Left Cluster: Yarn Ball + Headphones */}
      <YarnBallIcon className="absolute left-[5%] top-[44%] hidden h-16 w-16 rotate-12 opacity-[0.18] sm:block" />
      <VocabCardDoodle className="absolute left-[13%] top-[60%] hidden h-14 w-18 -rotate-8 opacity-[0.17] lg:block" />
      <PawStampIcon className="absolute left-[22%] top-[50%] hidden h-8 w-8 -rotate-18 opacity-[0.16] xl:block" />

      {/* Top-Right Cluster: Headphones + Vocab Card + Fish */}
      <HeadphonesDoodle className="absolute right-[8%] top-[10%] h-18 w-18 rotate-12 opacity-[0.18]" />
      <VocabCardDoodle className="absolute right-[20%] top-[16%] hidden h-14 w-18 rotate-6 opacity-[0.17] md:block" />
      <span className="absolute right-[10%] top-[28%] hidden rotate-4 font-mono text-xs uppercase tracking-[0.2em] opacity-[0.22] sm:block">
        dictate • fluency
      </span>

      {/* Mid-Right Cluster: Fish + Paw Trail */}
      <FishDoodle className="absolute right-[6%] top-[44%] hidden h-12 w-22 scale-x-[-1] rotate-14 opacity-[0.17] sm:block" />
      <PawPrintFillIcon className="absolute right-[17%] top-[53%] hidden h-7 w-7 -rotate-16 opacity-[0.14] lg:block" />
      <PawPrintFillIcon className="absolute right-[13%] top-[61%] hidden h-6 w-6 rotate-12 opacity-[0.12] lg:block" />

      {/* Bottom-Right Cluster: Yarn Ball + Vocabulary + Paw */}
      <YarnBallIcon className="absolute bottom-[10%] right-[9%] h-18 w-18 -rotate-16 opacity-[0.19]" />
      <span className="absolute bottom-[24%] right-[16%] hidden -rotate-3 font-mono text-xs uppercase tracking-[0.22em] opacity-[0.21] md:block">
        vocabulary • echo
      </span>
      <HeadphonesDoodle className="absolute bottom-[8%] right-[24%] hidden h-14 w-14 -rotate-12 opacity-[0.15] lg:block" />
      <PawStampIcon className="absolute bottom-[15%] right-[4%] h-8 w-8 rotate-26 opacity-[0.16]" />

      {/* Top-Center Subtle Accent */}
      <PawPrintFillIcon className="absolute left-[42%] top-[5%] hidden h-6 w-6 rotate-12 opacity-[0.11] md:block" />
      <span className="absolute right-[38%] top-[6%] hidden rotate-2 font-mono text-[11px] uppercase tracking-[0.22em] opacity-[0.18] lg:block">
        /ˈpræk.tɪs/
      </span>
    </div>
  )
}
