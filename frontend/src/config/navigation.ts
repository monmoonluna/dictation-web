import {
  BarChart3,
  BookOpen,
  Home,
  ShieldCheck,
  type LucideIcon,
} from 'lucide-react'
import { ROUTES } from '@/routes/paths'
import { USER_ROLES, type UserRole } from '@/types'

export interface NavigationItem {
  id: string
  label: string
  shortLabel: string
  to: string
  icon: LucideIcon
  end?: boolean
  description: string
  /** Only shown to signed-in users with this role (the route keeps its own guard). */
  requiredRole?: UserRole
}

export const MAIN_NAVIGATION: NavigationItem[] = [
  {
    id: 'home',
    label: 'Home',
    shortLabel: 'Home',
    to: ROUTES.HOME,
    icon: Home,
    end: true,
    description: 'Welcome studio and daily dictation overview',
  },
  {
    id: 'lessons',
    label: 'Lesson Library',
    shortLabel: 'Library',
    to: ROUTES.LESSONS,
    icon: BookOpen,
    description: 'Browse personal and public dictation lessons',
  },
  {
    id: 'dashboard',
    label: 'Study Journal',
    shortLabel: 'Journal',
    to: ROUTES.DASHBOARD,
    icon: BarChart3,
    description: 'Accuracy trends, streak, and common mistakes',
  },
  {
    id: 'admin',
    label: 'Admin',
    shortLabel: 'Admin',
    to: ROUTES.ADMIN,
    icon: ShieldCheck,
    description: 'Manage users, public lessons, and background jobs',
    requiredRole: USER_ROLES.ADMIN,
  },
]
