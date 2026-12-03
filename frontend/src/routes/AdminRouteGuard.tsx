import { Outlet } from 'react-router-dom'
import { Lock, ShieldAlert } from 'lucide-react'
import { Badge } from '@/components/common/Badge'
import { ButtonLink } from '@/components/common/ButtonLink'
import { Card } from '@/components/common/Card'
import { ROUTES } from '@/routes/paths'
import { useAuthStore } from '@/store/authStore'
import { USER_ROLES } from '@/types'

/**
 * RBAC route guard protecting `/admin` routes (`docs/api-contract.md` §4.4).
 * Prevents guest and non-admin sessions from mounting `AdminPage` or firing
 * `/admin/*` requests while keeping the 4-item navigation layout intact.
 */
export function AdminRouteGuard() {
  const isAuthenticated = useAuthStore((state) => state.isAuthenticated)
  const user = useAuthStore((state) => state.user)

  if (!isAuthenticated || !user) {
    return (
      <div className="mx-auto max-w-xl py-8">
        <Card
          commentTag="// 401 authentication"
          title="Admin Sign-In Required"
          description="Sign in with an administrator account to access user management, lesson review, and job monitoring."
        >
          <div className="flex flex-wrap items-center justify-between gap-4 border-t border-line pt-4">
            <div className="flex items-center gap-2 font-mono text-xs text-ink-muted">
              <Lock className="h-4 w-4 text-ginger" aria-hidden="true" />
              <span>Protected console route</span>
            </div>
            <ButtonLink to={ROUTES.LOGIN} variant="primary" size="sm">
              Sign in
            </ButtonLink>
          </div>
        </Card>
      </div>
    )
  }

  if (user.role !== USER_ROLES.ADMIN) {
    return (
      <div className="mx-auto max-w-xl py-8">
        <Card
          commentTag="// rbac guard"
          title="Admin Access Restricted"
          description="Your account does not have administrator privileges to open the Admin Console."
          actions={<Badge tone="brick">403 FORBIDDEN</Badge>}
        >
          <div className="space-y-4">
            <div className="flex items-start gap-2.5 rounded-sm border border-brick/30 bg-brick/8 px-3.5 py-2.5 text-sm text-ink">
              <ShieldAlert
                className="mt-0.5 h-4 w-4 shrink-0 text-brick"
                aria-hidden="true"
              />
              <p>
                Signed in as <strong className="font-mono text-xs">{user.email}</strong>{' '}
                (role: <span className="font-mono text-xs uppercase">{user.role}</span>).
                Only accounts with the <span className="font-mono text-xs uppercase">admin</span>{' '}
                role can manage users or approve public lessons.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2.5 border-t border-line pt-4">
              <ButtonLink to={ROUTES.LESSONS} variant="primary" size="sm">
                Back to Library
              </ButtonLink>
              <ButtonLink to={ROUTES.DASHBOARD} variant="outline" size="sm">
                Open Journal
              </ButtonLink>
            </div>
          </div>
        </Card>
      </div>
    )
  }

  return <Outlet />
}
