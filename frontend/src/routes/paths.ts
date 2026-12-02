export const ROUTES = {
  HOME: '/',
  LESSONS: '/lessons',
  CREATE_LESSON: '/lessons/new',
  PRACTICE_PATTERN: '/practice/:lessonId',
  practiceById: (lessonId: string) => `/practice/${encodeURIComponent(lessonId)}`,
  DASHBOARD: '/dashboard',
  ADMIN: '/admin',
  LOGIN: '/login',
} as const
