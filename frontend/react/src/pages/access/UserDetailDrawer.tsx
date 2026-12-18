import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { KeyRound, Save, ShieldPlus } from 'lucide-react';
import { useOperatorSession } from '../../components/AuthGate';
import { platformApi } from '../../services/api';
import { usePlatform } from '../../platform/PlatformContext';
import { SlideOverDrawer } from '../../platform/SlideOverDrawer';
import { StatusBadge } from '../../platform/StatusBadge';
import { LoadingButton } from '../../platform/loading';
import { ErrorState, LoadingState, StatusPill } from '../../platform/ui';
import { assignableRoles, type UserMembershipScope } from './membershipScope';

export function UserDetailDrawer({
  userId,
  scope,
  initialFocusPassword = false,
  onClose,
  onSaved,
  onRequestGrantSiteMembership,
}: {
  userId: number | null;
  scope?: UserMembershipScope;
  initialFocusPassword?: boolean;
  onClose: () => void;
  onSaved: () => void;
  onRequestGrantSiteMembership?: (username: string) => void;
}) {
  const { selectedSiteId } = usePlatform();
  const { session } = useOperatorSession();
  const queryClient = useQueryClient();
  const passwordInputRef = useRef<HTMLInputElement>(null);

  const [newPassword, setNewPassword] = useState('');
  const [editForm, setEditForm] = useState<{
    first_name: string;
    last_name: string;
    email: string;
    role: string;
    status: 'ACTIVE' | 'SUSPENDED';
  }>({
    first_name: '',
    last_name: '',
    email: '',
    role: 'VIEWER',
    status: 'ACTIVE',
  });

  const userQuery = useQuery({
    queryKey: ['user-detail', userId, selectedSiteId],
    queryFn: () => platformApi.userDetail(userId!, selectedSiteId),
    enabled: Boolean(userId !== null && selectedSiteId),
  });

  useEffect(() => {
    if (!userQuery.data) return;
    const siteStatus = scope?.siteSpecific
      ? (scope.siteSpecific.active ? 'ACTIVE' : 'SUSPENDED')
      : (userQuery.data.status === 'SUSPENDED' ? 'SUSPENDED' : 'ACTIVE');
    const siteRole = scope?.siteSpecific?.role ?? userQuery.data.role ?? 'VIEWER';

    setEditForm({
      first_name: userQuery.data.first_name || '',
      last_name: userQuery.data.last_name || '',
      email: userQuery.data.email || '',
      role: siteRole,
      status: siteStatus,
    });
  }, [userQuery.data, scope]);

  useEffect(() => {
    if (initialFocusPassword && userQuery.data && session.is_superuser) {
      const frame = requestAnimationFrame(() => passwordInputRef.current?.focus());
      return () => cancelAnimationFrame(frame);
    }
  }, [initialFocusPassword, userQuery.data, session.is_superuser]);

  const updateMutation = useMutation({
    mutationFn: () =>
      platformApi.updateUser(
        userId!,
        session.is_superuser
          ? editForm
          : { role: editForm.role, status: editForm.status },
        selectedSiteId,
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['admin-users'] });
      void queryClient.invalidateQueries({ queryKey: ['memberships', selectedSiteId] });
      void queryClient.invalidateQueries({ queryKey: ['user-detail', userId, selectedSiteId] });
      void queryClient.invalidateQueries({ queryKey: ['audit', selectedSiteId] });
      onSaved();
    },
  });

  const resetMutation = useMutation({
    mutationFn: () => platformApi.resetUserPassword(userId!, newPassword, selectedSiteId),
    onSuccess: () => setNewPassword(''),
  });

  const user = userQuery.data;
  const isOrgWideOnly = Boolean(scope?.isOrgWideOnly);
  const hasDualMembership = Boolean(scope?.hasDualMembership);
  const roleOptions = assignableRoles(session.is_superuser);
  if (editForm.role && !roleOptions.includes(editForm.role)) {
    roleOptions.unshift(editForm.role);
  }
  const siteRoleDisabled =
    isOrgWideOnly || (!session.is_superuser && (scope?.siteSpecific?.role === 'ORG_ADMIN' || user?.role === 'ORG_ADMIN'));

  return (
    <SlideOverDrawer
      isOpen={userId !== null}
      onClose={() => {
        if (updateMutation.isPending || resetMutation.isPending) return;
        updateMutation.reset();
        resetMutation.reset();
        onClose();
      }}
      title={user?.full_name ?? 'Operator Profile'}
      subtitle={user ? `@${user.username} · ID: #${user.id}` : undefined}
      badge={
        user ? (
          <StatusBadge variant={user.status === 'ACTIVE' ? 'online' : 'offline'} size="sm" dot>
            {user.status}
          </StatusBadge>
        ) : undefined
      }
    >
      {userQuery.isLoading ? (
        <LoadingState label="Loading user profile…" />
      ) : userQuery.isError || !user ? (
        <ErrorState
          message="Operator profile could not be loaded."
          retry={() => void userQuery.refetch()}
        />
      ) : (
        <div className="grid gap-4">
          <div className="flex flex-wrap items-center gap-2">
            <StatusPill value={user.role} tone="warning" />
            {scope?.orgWide && (
              <StatusBadge variant="queued" size="sm">
                Org-wide ({scope.orgWide.role})
              </StatusBadge>
            )}
            {scope?.siteSpecific && (
              <StatusBadge variant={scope.siteSpecific.active ? 'online' : 'offline'} size="sm">
                Site-specific ({scope.siteSpecific.role} · {scope.siteSpecific.active ? 'ACTIVE' : 'SUSPENDED'})
              </StatusBadge>
            )}
          </div>

          {hasDualMembership && scope?.orgWide && scope?.siteSpecific && (
            <p className="m-0 rounded-md border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-2 text-xs text-[var(--muted)]">
              This user holds both an <strong>org-wide</strong> membership ({scope.orgWide.role}) and a{' '}
              <strong>site-specific</strong> membership ({scope.siteSpecific.role}). Changes saved here update the site-specific membership only.
            </p>
          )}

          {isOrgWideOnly && (
            <div className="grid gap-2 rounded-md border border-[var(--border)] bg-[var(--surface-muted)] p-3 text-xs text-[var(--muted)]">
              <p className="m-0">
                This operator accesses this site via an <strong>org-wide</strong> membership only. Site-local role or status updates require a site-specific membership row.
              </p>
              {onRequestGrantSiteMembership && (
                <div>
                  <button
                    type="button"
                    className="button secondary cp-btn-compact"
                    onClick={() => {
                      onClose();
                      onRequestGrantSiteMembership(user.username);
                    }}
                  >
                    <ShieldPlus size={14} aria-hidden="true" /> Add site-specific membership
                  </button>
                </div>
              )}
            </div>
          )}

          <form
            onSubmit={(e) => {
              e.preventDefault();
              updateMutation.mutate();
            }}
            className="grid gap-3"
          >
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <label className="field-label" style={{ margin: 0 }}>
                First Name
                <input
                  disabled={!session.is_superuser || isOrgWideOnly}
                  value={editForm.first_name}
                  onChange={(e) => setEditForm({ ...editForm, first_name: e.target.value })}
                />
              </label>
              <label className="field-label" style={{ margin: 0 }}>
                Last Name
                <input
                  disabled={!session.is_superuser || isOrgWideOnly}
                  value={editForm.last_name}
                  onChange={(e) => setEditForm({ ...editForm, last_name: e.target.value })}
                />
              </label>
            </div>

            <label className="field-label" style={{ margin: 0 }}>
              Email Address
              <input
                type="email"
                disabled={!session.is_superuser || isOrgWideOnly}
                value={editForm.email}
                onChange={(e) => setEditForm({ ...editForm, email: e.target.value })}
              />
            </label>

            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              <label className="field-label" style={{ margin: 0 }}>
                Site Role
                <select
                  disabled={siteRoleDisabled}
                  value={editForm.role}
                  onChange={(e) => setEditForm({ ...editForm, role: e.target.value })}
                >
                  {roleOptions.map((r) => (
                    <option key={r} value={r}>
                      {r}
                    </option>
                  ))}
                </select>
              </label>

              <label className="field-label" style={{ margin: 0 }}>
                Site Membership Status
                <select
                  disabled={isOrgWideOnly}
                  value={editForm.status}
                  onChange={(e) =>
                    setEditForm({ ...editForm, status: e.target.value as 'ACTIVE' | 'SUSPENDED' })
                  }
                >
                  <option value="ACTIVE">ACTIVE</option>
                  <option value="SUSPENDED">SUSPENDED</option>
                </select>
              </label>
            </div>

            {updateMutation.isError && (
              <p
                role="alert"
                className="m-0 rounded-md border border-[var(--danger)] bg-[color-mix(in_srgb,var(--danger)_10%,var(--surface))] px-3 py-2 text-xs text-[var(--danger)]"
              >
                {updateMutation.error.message}
              </p>
            )}

            <div className="flex flex-wrap gap-2 pt-1">
              <LoadingButton
                type="submit"
                className="primary"
                disabled={isOrgWideOnly}
                isLoading={updateMutation.isPending}
                loadingText="Updating..."
                icon={<Save size={15} />}
              >
                Save Changes
              </LoadingButton>

              {session.is_superuser && (
                <button
                  type="button"
                  className="button secondary"
                  disabled={!newPassword || resetMutation.isPending}
                  onClick={() => resetMutation.mutate()}
                >
                  <KeyRound size={15} aria-hidden="true" /> Reset Password
                </button>
              )}
            </div>
          </form>

          {session.is_superuser && (
            <label className="field-label" style={{ margin: 0 }}>
              New password
              <input
                ref={passwordInputRef}
                type="password"
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
              />
            </label>
          )}
          {resetMutation.isSuccess && (
            <p role="status" className="m-0 text-xs font-medium text-[var(--success)]">
              Password changed.
            </p>
          )}
          {resetMutation.isError && (
            <p role="alert" className="m-0 text-xs font-medium text-[var(--danger)]">
              {resetMutation.error.message}
            </p>
          )}

          <hr className="border-0 border-t border-[var(--border)]" />

          <div>
            <h3 className="mb-2 mt-0 text-xs font-bold uppercase tracking-wider text-[var(--muted)]">
              Effective capabilities
            </h3>
            <div className="flex flex-wrap gap-1.5">
              {user.capabilities.map((cap) => (
                <StatusPill key={cap} value={cap} tone="success" />
              ))}
            </div>
          </div>

          <div>
            <h3 className="mb-2 mt-0 text-xs font-bold uppercase tracking-wider text-[var(--muted)]">
              Hardware bindings
            </h3>
            <dl className="metadata-list" style={{ padding: 0 }}>
              <div>
                <dt>Personnel Tag</dt>
                <dd>
                  {user.assigned_personnel_id ? (
                    <Link
                      className="font-semibold text-[var(--primary)] underline underline-offset-2"
                      to={`/personnel/${user.assigned_personnel_id}`}
                    >
                      Personnel #{user.assigned_personnel_id}
                    </Link>
                  ) : (
                    'None registered'
                  )}
                </dd>
              </div>
              <div>
                <dt>Assigned Node</dt>
                <dd>
                  {user.assigned_node_id ? (
                    <Link
                      className="font-mono font-semibold text-[var(--primary)] underline underline-offset-2"
                      to={`/devices/${encodeURIComponent(user.assigned_node_id)}`}
                    >
                      {user.assigned_node_id}
                    </Link>
                  ) : (
                    'No hardware paired'
                  )}
                </dd>
              </div>
            </dl>
          </div>
        </div>
      )}
    </SlideOverDrawer>
  );
}
