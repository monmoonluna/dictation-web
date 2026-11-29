/**
 * Central manifest for cat illustrations in `frontend/public/cats/`.
 * To customize artwork, replace any image file in `public/cats/` using the
 * same filename — no component edits required.
 */
export const CAT_ASSETS = {
  logo: '/cats/cat-logo.png',
  heroStack: '/cats/cat-chilling.jpg',
  headphones: '/cats/cat-headphones.png',
  sleeping: '/cats/cat-sleeping.png',
} as const

export const CAT_DICTATION_TIPS = [
  'Listen to the full sentence twice before typing a single word.',
  'Watch for contractions like "they\'re", "couldn\'t", and "I\'ve".',
  'Slow down to 0.75x when speakers link consonants across words.',
  'Pay close attention to silent plural -s and past-tense -ed endings.',
  'Try Cloze Mode first on tough podcasts, then switch to Full Dictation.',
  'Short 10-minute daily sessions build better listening memory than cramming.',
] as const
