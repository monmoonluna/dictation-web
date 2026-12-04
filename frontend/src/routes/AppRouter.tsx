import { Route, Routes } from 'react-router-dom'
import { AuthLayout } from '@/layouts/AuthLayout'
import { MainLayout } from '@/layouts/MainLayout'
import { AdminPage } from '@/pages/AdminPage'
import { CreateLessonPage } from '@/pages/CreateLessonPage'
import { DashboardPage } from '@/pages/DashboardPage'
import { HomePage } from '@/pages/HomePage'
import { LessonLibraryPage } from '@/pages/LessonLibraryPage'
import { LoginPage } from '@/pages/LoginPage'
import { NotFoundPage } from '@/pages/NotFoundPage'
import { PracticePage } from '@/pages/PracticePage'
import { AdminRouteGuard } from '@/routes/AdminRouteGuard'
import { ROUTES } from '@/routes/paths'

export function AppRouter() {
  return (
    <Routes>
      <Route element={<AuthLayout />}>
        <Route path={ROUTES.LOGIN} element={<LoginPage />} />
      </Route>

      <Route element={<MainLayout />}>
        <Route path={ROUTES.HOME} element={<HomePage />} />
        <Route path={ROUTES.LESSONS} element={<LessonLibraryPage />} />
        <Route path={ROUTES.CREATE_LESSON} element={<CreateLessonPage />} />
        <Route path={ROUTES.PRACTICE_PATTERN} element={<PracticePage />} />
        <Route path={ROUTES.DASHBOARD} element={<DashboardPage />} />
        <Route element={<AdminRouteGuard />}>
          <Route path={ROUTES.ADMIN} element={<AdminPage />} />
        </Route>
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  )
}
