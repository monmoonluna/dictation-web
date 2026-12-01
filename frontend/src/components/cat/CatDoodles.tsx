import type { SVGProps } from 'react'

type IconProps = SVGProps<SVGSVGElement>

/** Minimalist cat face line-art emblem (matches bottom-left brand icon in reference) */
export function CatLineIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 32 32"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      <path d="M7 13L8.5 6L13.5 10.2C14.3 10 15.1 9.9 16 9.9C16.9 9.9 17.7 10 18.5 10.2L23.5 6L25 13C26.3 14.8 27 17 27 19.3C27 24.4 22.1 27.5 16 27.5C9.9 27.5 5 24.4 5 19.3C5 17 5.7 14.8 7 13Z" />
      <circle cx="12.2" cy="18.2" r="1.2" fill="currentColor" stroke="none" />
      <circle cx="19.8" cy="18.2" r="1.2" fill="currentColor" stroke="none" />
      <path d="M14.7 21.2L16 22.3L17.3 21.2" />
      <path d="M3 18.5H6.5M3.5 21.5H7M29 18.5H25.5M28.5 21.5H25" />
    </svg>
  )
}

/** Playful cat paw print stamp */
export function PawStampIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      <circle cx="6.5" cy="10.5" r="1.8" />
      <circle cx="10.2" cy="7.2" r="1.9" />
      <circle cx="14.2" cy="7.2" r="1.9" />
      <circle cx="17.8" cy="10.5" r="1.8" />
      <path d="M8 16.3C8 14.1 9.8 12.6 12 12.6C14.2 12.6 16 14.1 16 16.3C16 18 14.6 18.9 12 18.5C9.4 18.9 8 18 8 16.3Z" />
    </svg>
  )
}

/** Solid ink-stamped cat paw silhouette for letter stationery accents */
export function PawPrintFillIcon(props: IconProps) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" {...props}>
      <ellipse cx="6.2" cy="10.8" rx="2" ry="2.5" transform="rotate(-18 6.2 10.8)" />
      <ellipse cx="10" cy="7.2" rx="2" ry="2.6" transform="rotate(-6 10 7.2)" />
      <ellipse cx="14.2" cy="7.2" rx="2" ry="2.6" transform="rotate(8 14.2 7.2)" />
      <ellipse cx="18" cy="10.8" rx="1.9" ry="2.4" transform="rotate(20 18 10.8)" />
      <path d="M7.6 16.5C7.6 13.9 9.5 12.1 12 12.1C14.5 12.1 16.4 13.9 16.4 16.5C16.4 18.4 14.8 19.4 12 18.9C9.2 19.4 7.6 18.4 7.6 16.5Z" />
    </svg>
  )
}

/** Playful ginger tabby cat arm & paw reaching in from the right edge of a stationery card */
export function ReachingCatPaw(props: IconProps) {
  return (
    <svg
      viewBox="0 0 132 56"
      fill="none"
      aria-hidden="true"
      {...props}
    >
      {/* Subtle contact shadow under the paw */}
      <ellipse cx="42" cy="46" rx="28" ry="5" fill="#241C15" fillOpacity="0.16" />

      {/* Main forearm extending from the right border */}
      <path
        d="M132 14H42C24 14 14 20 14 29C14 38 24 44 42 44H132V14Z"
        fill="#E9B886"
        stroke="#241C15"
        strokeWidth="2.4"
        strokeLinejoin="round"
      />

      {/* Soft cream paw sock tip */}
      <path
        d="M44 15.2C26.5 15.2 15.5 20.6 15.5 29C15.5 37.4 26.5 42.8 44 42.8C48.5 36.5 48.5 21.5 44 15.2Z"
        fill="#FAF3E6"
      />

      {/* Ginger tabby forearm stripes */}
      <path
        d="M66 15.5C64 21 64 26 67 30"
        stroke="#C96228"
        strokeWidth="4.2"
        strokeLinecap="round"
      />
      <path
        d="M84 15.5C82 22 82 28 85 33"
        stroke="#C96228"
        strokeWidth="4.2"
        strokeLinecap="round"
      />
      <path
        d="M102 15.5C100 21 100 26 103 30"
        stroke="#C96228"
        strokeWidth="4.2"
        strokeLinecap="round"
      />
      <path
        d="M118 15.5C116.5 21.5 116.5 27.5 119 32"
        stroke="#C96228"
        strokeWidth="4.2"
        strokeLinecap="round"
      />

      {/* Cute rounded paw toe lines */}
      <path
        d="M16 24.5C21 24.2 25.5 24.8 29 25.8"
        stroke="#241C15"
        strokeWidth="2"
        strokeLinecap="round"
      />
      <path
        d="M16 33.5C21 33.8 25.5 33.2 29 32.2"
        stroke="#241C15"
        strokeWidth="2"
        strokeLinecap="round"
      />

      {/* Little terracotta toe-bean accent */}
      <ellipse cx="36" cy="29" rx="3.4" ry="4.5" fill="#C96228" fillOpacity="0.32" />
    </svg>
  )
}

/** Hand-drawn yarn ball icon for stats and empty states */
export function YarnBallIcon(props: IconProps) {
  return (
    <svg
      viewBox="0 0 28 28"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      <circle cx="14" cy="14" r="9.5" />
      <path d="M6.5 11.2C10.5 9.2 16.5 9.5 21.5 12.5" />
      <path d="M5.5 15.8C10 13.8 16.8 14.5 22.5 17.5" />
      <path d="M9.5 6C12.2 10.5 13 16.5 11.2 22.8" />
      <path d="M16.2 5.2C18.5 9.5 18.5 16.2 15.5 23.2" />
      <path d="M21 20.5C23 22 24.5 22.5 26 22" />
    </svg>
  )
}

/** Tilted editorial crown doodle perched beside display typography */
export function CrownDoodle(props: IconProps) {
  return (
    <svg
      viewBox="0 0 36 28"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      <path d="M5 23L4 8L13 15L18 5L23 15L32 8L30 23H5Z" />
    </svg>
  )
}

/** Three little expressive whisker / spark strokes */
export function WhiskerMarks(props: IconProps) {
  return (
    <svg
      viewBox="0 0 28 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      aria-hidden="true"
      {...props}
    >
      <path d="M4 7L16 10" />
      <path d="M3 13L18 13" />
      <path d="M5 19L16 16" />
    </svg>
  )
}

/** Organic hand-drawn curved arrow */
export function HandDrawnArrow(props: IconProps) {
  return (
    <svg
      viewBox="0 0 48 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      <path d="M4 16C14 14 28 11 42 11" />
      <path d="M35 6L43 11L36 17" />
    </svg>
  )
}

/** Playful hand-drawn fish doodle for cat-themed study backgrounds */
export function FishDoodle(props: IconProps) {
  return (
    <svg
      viewBox="0 0 64 36"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      <path d="M12 18C18 8 33 6 46 15L57 9L53 18L57 27L46 21C33 30 18 28 12 18Z" />
      <circle cx="21" cy="16.5" r="1.6" fill="currentColor" stroke="none" />
      <path d="M28 13C26.5 16.5 26.5 19.5 28 23" />
      <path d="M34 12.5C32.5 16.5 32.5 19.5 34 23.5" />
      <path d="M39.5 14C38.5 16.8 38.5 19.2 39.5 22" />
    </svg>
  )
}

/** Studio headphones doodle with subtle sound waves */
export function HeadphonesDoodle(props: IconProps) {
  return (
    <svg
      viewBox="0 0 56 56"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      <path d="M11 31V27C11 17.6 18.6 10 28 10C37.4 10 45 17.6 45 27V31" />
      <rect x="7" y="29" width="8" height="15" rx="4" />
      <rect x="41" y="29" width="8" height="15" rx="4" />
      <path d="M22 36C24.2 33.8 26.2 33.8 28 36C29.8 38.2 31.8 38.2 34 36" />
      <path d="M24 41.5C25.5 40.3 26.8 40.3 28 41.5C29.2 42.7 30.5 42.7 32 41.5" />
    </svg>
  )
}

/** Mini vocabulary flashcard doodle with Aa glyph and ruled lines */
export function VocabCardDoodle(props: IconProps) {
  return (
    <svg
      viewBox="0 0 64 48"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      <rect x="6" y="6" width="52" height="36" rx="4" />
      <path d="M6 16H58" />
      <path d="M16 33L20 22L24 33" />
      <path d="M17.3 29.8H22.7" />
      <circle cx="30" cy="30" r="3" />
      <path d="M33 27V33" />
      <path d="M39 25H51" />
      <path d="M39 30H49" />
      <path d="M39 35H46" />
    </svg>
  )
}
