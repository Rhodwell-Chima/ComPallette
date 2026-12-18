import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  CheckSquare,
  Download,
  Edit2,
  KeyRound,
  Search,
  ShieldPlus,
  Square,
  UserCheck,
  UserMinus,
  UserPlus,
  X,
} from 'lucide-react';
import { useOperatorSession } from '../../components/AuthGate';
import { platformApi } from '../../services/api';
import { usePlatform } from '../../platform/PlatformContext';
import { Modal } from '../../platform/Modal';
import { StatusBadge } from '../../platform/StatusBadge';
import { LoadingButton, SkeletonTable } from '../../platform/loading';
import { Pagination } from '../../platform/pagination';
import { EmptyState, ErrorState, PageHeader, StatusPill, formatTimestamp } from '../../platform/ui';
import type { UserStatus } from '../../types';
import { CreateOperatorModal } from './CreateOperatorModal';
import { GrantMembershipModal } from './GrantMembershipModal';
import { ALL_MEMBERSHIP_ROLES, assignableRoles, indexMembershipsByUser } from './membershipScope';
import { UserDetailDrawer } from './UserDetailDrawer';

function StatusDot({ status }: { status: UserStatus }) {
  const dotColors: Record<UserStatus, string> = {
    ACTIVE: 'var(--success)',
    PENDING: 'var(--warning)',
    SUSPENDED: 'var(--danger)',
    INVITED: 'var(--primary)',
  };
  return (
    <span className="inline-flex items-center gap-1.5 text-xs font-semibold tabular-nums">
      <span
        className="h-2 w-2 rounded-full"
        style={{ backgroundColor: dotColors[status] || 'var(--muted)' }}
        aria-hidden="true"
      />
      {status}
    </span>
  );
}

export function AccessPage() {
  const { selectedSiteId } = usePlatform();
  return <AccessContent key={selectedSiteId ?? 'none'} />;
}

function AccessContent() {
  const { session } = useOperatorSession();
  const { selectedSiteId, selectedSite, can } = usePlatform();
  const queryClient = useQueryClient();

  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);

  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [activeDrawerUserId, setActiveDrawerUserId] = useState<number | null>(null);
  const [focusPasswordOnOpen, setFocusPasswordOnOpen] = useState(false);
  const [showAddUserModal, setShowAddUserModal] = useState(false);
  const [showGrantModal, setShowGrantModal] = useState(false);
  const [prefillUsername, setPrefillUsername] = useState('');
  const [accessNotice, setAccessNotice] = useState('');
  const [createdBanner, setCreatedBanner] = useState<{ id: number; username: string; message: string } | null>(null);

  const [bulkRole, setBulkRole] = useState('VIEWER');
  const [confirmBulkRole, setConfirmBulkRole] = useState(false);

  const usersQuery = useQuery({
    queryKey: ['admin-users', selectedSiteId, page, pageSize, search, roleFilter, statusFilter],
    queryFn: () =>
      platformApi.users({
        site_id: selectedSiteId,
        page,
        page_size: pageSize,
        search,
        role: roleFilter,
        status: statusFilter,
      }),
    enabled: Boolean(selectedSiteId),
  });

  const membershipsQuery = useQuery({
    queryKey: ['memberships', selectedSiteId],
    queryFn: ({ signal }) => platformApi.memberships(selectedSiteId, signal),
    enabled: Boolean(selectedSiteId && can('manage_users')),
  });

  const scopeByUser = useMemo(
    () =>
      selectedSiteId && membershipsQuery.data?.memberships
        ? indexMembershipsByUser(membershipsQuery.data.memberships, selectedSiteId)
        : new Map(),
    [membershipsQuery.data?.memberships, selectedSiteId],
  );

  const bulkMutation = useMutation({
    mutationFn: (vars: { action: 'activate' | 'suspend' | 'change_role'; role?: string }) =>
      platformApi.bulkUserAction(
        vars.action,
        selectedIds,
        selectedSiteId,
        vars.role ? { role: vars.role } : undefined,
      ),
    onSuccess: (res) => {
      setConfirmBulkRole(false);
      setSelectedIds([]);
      setAccessNotice(`${res.message} (${res.updated} updated)`);
      void queryClient.invalidateQueries({ queryKey: ['admin-users'] });
      void queryClient.invalidateQueries({ queryKey: ['memberships', selectedSiteId] });
      void queryClient.invalidateQueries({ queryKey: ['audit', selectedSiteId] });
    },
  });

  const users = usersQuery.data?.users || [];
  const total = usersQuery.data?.total || 0;
  const totalPages = usersQuery.data?.total_pages || 1;

  const selectableUsers = users.filter((u) => !scopeByUser.get(u.id)?.isOrgWideOnly);
  const allSelected =
    selectableUsers.length > 0 &&
    selectableUsers.every((u) => selectedIds.includes(u.id));

  const toggleSelectAll = () => {
    if (allSelected) {
      setSelectedIds([]);
    } else {
      setSelectedIds(selectableUsers.map((u) => u.id));
    }
  };

  const toggleSelectUser = (id: number) => {
    if (scopeByUser.get(id)?.isOrgWideOnly) return;
    setSelectedIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    );
  };

  const exportToCsv = () => {
    if (!users.length) return;
    const exportUsers = selectedIds.length
      ? users.filter((u) => selectedIds.includes(u.id))
      : users;

    const headers = ['ID', 'Username', 'Full Name', 'Email', 'Role', 'Status', 'Site', 'Organisation'];
    const rows = exportUsers.map((u) => [
      u.id,
      u.username,
      `"${u.full_name}"`,
      u.email,
      u.role,
      u.status,
      `"${u.site_name || ''}"`,
      `"${u.organisation_name}"`,
    ]);

    const csvContent =
      'data:text/csv;charset=utf-8,' +
      [headers.join(','), ...rows.map((e) => e.join(','))].join('\n');
    const encodedUri = encodeURI(csvContent);
    const link = document.createElement('a');
    link.setAttribute('href', encodedUri);
    link.setAttribute('download', `compallette_users_${selectedSite?.code || 'export'}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  if (!selectedSiteId) {
    return <EmptyState title="No site selected" detail="Select a permitted site before managing users." />;
  }

  return (
    <>
      <PageHeader
        title="User & Access Administration"
        description="Manage operator accounts, roles, and site memberships."
        actions={
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className="button secondary"
              onClick={exportToCsv}
              disabled={!users.length}
            >
              <Download size={15} aria-hidden="true" /> Export CSV
            </button>
            {can('manage_users') && (
              <>
                <button
                  type="button"
                  className="button secondary"
                  onClick={() => {
                    setPrefillUsername('');
                    setShowGrantModal(true);
                  }}
                >
                  <ShieldPlus size={15} aria-hidden="true" /> Grant Site Access
                </button>
                <button
                  type="button"
                  className="button primary"
                  onClick={() => {
                    setPrefillUsername('');
                    setShowAddUserModal(true);
                  }}
                >
                  <UserPlus size={15} aria-hidden="true" /> Add Operator
                </button>
              </>
            )}
          </div>
        }
      />

      {createdBanner && (
        <div
          role="status"
          className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--primary)] bg-[color-mix(in_srgb,var(--primary)_8%,var(--surface))] px-3.5 py-2.5 text-xs text-[var(--text)]"
        >
          <div>
            <strong>Operator @{createdBanner.username} created.</strong>{' '}
            <span>{createdBanner.message}</span>
            {!session.is_superuser && (
              <span className="text-[var(--muted)]"> Ask a superuser to set the initial password before sign-in.</span>
            )}
          </div>
          <div className="flex items-center gap-2">
            {session.is_superuser && (
              <button
                type="button"
                className="button secondary cp-btn-compact"
                onClick={() => {
                  setFocusPasswordOnOpen(true);
                  setActiveDrawerUserId(createdBanner.id);
                }}
              >
                <KeyRound size={13} aria-hidden="true" /> Set initial password
              </button>
            )}
            <button
              type="button"
              className="icon-button"
              aria-label="Dismiss account creation notice"
              onClick={() => setCreatedBanner(null)}
            >
              <X size={15} />
            </button>
          </div>
        </div>
      )}

      {accessNotice && (
        <div
          role="status"
          className="mb-3 rounded-md border border-[var(--border)] bg-[var(--surface)] px-3.5 py-2.5 text-xs font-medium text-[var(--text)]"
        >
          {accessNotice}
        </div>
      )}

      {membershipsQuery.isError && (
        <div
          role="alert"
          className="mb-3 rounded-md border border-[var(--warning)] bg-[color-mix(in_srgb,var(--warning)_10%,var(--surface))] px-3.5 py-2 text-xs text-[var(--text)]"
        >
          Site membership scope details could not be refreshed. Scope badges are temporarily unavailable.
        </div>
      )}

      {bulkMutation.isError && !confirmBulkRole && (
        <div
          role="alert"
          className="mb-3 rounded-md border border-[var(--danger)] bg-[color-mix(in_srgb,var(--danger)_10%,var(--surface))] px-3.5 py-2 text-xs text-[var(--danger)]"
        >
          {bulkMutation.error.message}
        </div>
      )}

      <GrantMembershipModal
        isOpen={showGrantModal}
        siteId={selectedSiteId}
        siteName={selectedSite?.name ?? `Site #${selectedSiteId}`}
        isSuperuser={session.is_superuser}
        initialUsername={prefillUsername}
        onClose={() => setShowGrantModal(false)}
        onGranted={(grantedUsername, grantedRole) =>
          setAccessNotice(`Granted ${grantedRole} access at this site to @${grantedUsername}.`)
        }
        onSwitchToCreate={(typedUsername) => {
          setPrefillUsername(typedUsername);
          setShowAddUserModal(true);
        }}
      />

      <CreateOperatorModal
        isOpen={showAddUserModal}
        siteId={selectedSiteId}
        isSuperuser={session.is_superuser}
        initialUsername={prefillUsername}
        onClose={() => setShowAddUserModal(false)}
        onCreated={(created) => {
          setAccessNotice('');
          setCreatedBanner(created);
        }}
      />

      <UserDetailDrawer
        userId={activeDrawerUserId}
        scope={activeDrawerUserId !== null ? scopeByUser.get(activeDrawerUserId) : undefined}
        initialFocusPassword={focusPasswordOnOpen}
        onClose={() => {
          setActiveDrawerUserId(null);
          setFocusPasswordOnOpen(false);
        }}
        onSaved={() => {
          setAccessNotice('Operator site membership updated.');
          void queryClient.invalidateQueries({ queryKey: ['admin-users'] });
        }}
        onRequestGrantSiteMembership={(targetUsername) => {
          setPrefillUsername(targetUsername);
          setShowGrantModal(true);
        }}
      />

      <Modal
        isOpen={confirmBulkRole}
        onClose={() => !bulkMutation.isPending && setConfirmBulkRole(false)}
        title="Confirm Bulk Role Change"
        subtitle={`Update site membership role for ${selectedIds.length} selected operator(s)`}
        maxWidth="440px"
      >
        <div className="grid gap-3">
          <p className="m-0 text-xs text-[var(--text)]">
            Assign site role <strong className="font-mono">{bulkRole}</strong> to{' '}
            <strong className="tabular-nums">{selectedIds.length}</strong> selected operator(s) at{' '}
            <strong>{selectedSite?.name ?? `Site #${selectedSiteId}`}</strong>?
          </p>
          {bulkMutation.isError && (
            <p
              role="alert"
              className="m-0 rounded-md border border-[var(--danger)] bg-[color-mix(in_srgb,var(--danger)_10%,var(--surface))] px-3 py-2 text-xs text-[var(--danger)]"
            >
              {bulkMutation.error.message}
            </p>
          )}
          <div className="flex justify-end gap-2 border-t border-[var(--border)] pt-3">
            <button
              type="button"
              className="button secondary"
              disabled={bulkMutation.isPending}
              onClick={() => setConfirmBulkRole(false)}
            >
              Cancel
            </button>
            <LoadingButton
              type="button"
              className="primary"
              isLoading={bulkMutation.isPending}
              loadingText="Updating..."
              onClick={() => bulkMutation.mutate({ action: 'change_role', role: bulkRole })}
            >
              Confirm Role Change
            </LoadingButton>
          </div>
        </div>
      </Modal>

      <section className="panel mb-4 px-4 py-3.5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-1 flex-wrap items-center gap-2.5">
            <div className="registry-search" style={{ minWidth: 'min(280px, 100%)' }}>
              <Search size={16} aria-hidden="true" />
              <input
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(1);
                }}
                placeholder="Filter by name, username, or email..."
                aria-label="Filter users"
              />
            </div>

            <select
              aria-label="Filter by role"
              value={roleFilter}
              onChange={(e) => {
                setRoleFilter(e.target.value);
                setPage(1);
              }}
              className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] px-2.5 py-1.5 text-xs text-[var(--text)]"
            >
              <option value="">All Roles</option>
              {ALL_MEMBERSHIP_ROLES.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>

            <select
              aria-label="Filter by status"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(1);
              }}
              className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] px-2.5 py-1.5 text-xs text-[var(--text)]"
            >
              <option value="">All Statuses</option>
              <option value="ACTIVE">ACTIVE</option>
              <option value="SUSPENDED">SUSPENDED</option>
            </select>

            {(search || roleFilter || statusFilter) && (
              <button
                type="button"
                className="button ghost cp-btn-compact"
                onClick={() => {
                  setSearch('');
                  setRoleFilter('');
                  setStatusFilter('');
                  setPage(1);
                }}
              >
                Clear Filters
              </button>
            )}
          </div>

          {selectedIds.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 rounded-md border border-[var(--primary)] bg-[color-mix(in_srgb,var(--primary)_10%,var(--surface))] px-2.5 py-1">
              <strong className="text-xs tabular-nums">{selectedIds.length} selected</strong>
              <button
                type="button"
                className="button ghost cp-btn-compact"
                disabled={bulkMutation.isPending}
                onClick={() => bulkMutation.mutate({ action: 'activate' })}
              >
                <UserCheck size={13} aria-hidden="true" /> Activate
              </button>
              <button
                type="button"
                className="button ghost cp-btn-compact"
                disabled={bulkMutation.isPending}
                onClick={() => bulkMutation.mutate({ action: 'suspend' })}
              >
                <UserMinus size={13} aria-hidden="true" /> Suspend
              </button>
              <select
                aria-label="Bulk role"
                value={bulkRole}
                onChange={(e) => setBulkRole(e.target.value)}
                className="rounded border border-[var(--border)] bg-[var(--surface)] px-2 py-1 text-xs text-[var(--text)]"
              >
                {assignableRoles(session.is_superuser).map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="button secondary cp-btn-compact"
                disabled={bulkMutation.isPending}
                onClick={() => setConfirmBulkRole(true)}
              >
                Apply role
              </button>
            </div>
          )}
        </div>
      </section>

      <section className="panel overflow-hidden">
        {usersQuery.isLoading ? (
          <div className="p-4">
            <SkeletonTable rows={6} columns={[40, 180, 140, 110, 110, 90, 120, 60]} />
          </div>
        ) : usersQuery.isError ? (
          <ErrorState message="Could not load operator accounts." retry={() => void usersQuery.refetch()} />
        ) : users.length === 0 ? (
          <EmptyState
            title="No operators found"
            detail="No operator accounts matched your query. Adjust your search criteria, grant site access to an existing user, or register a new operator."
          />
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th className="w-10 text-center">
                    <button
                      type="button"
                      className="button ghost icon-only"
                      onClick={toggleSelectAll}
                      disabled={!selectableUsers.length}
                      style={{ padding: 0 }}
                      aria-label="Select all site-scoped rows"
                    >
                      {allSelected ? <CheckSquare size={16} /> : <Square size={16} />}
                    </button>
                  </th>
                  <th>Operator</th>
                  <th>Email</th>
                  <th>Access Scope</th>
                  <th>Role</th>
                  <th>Status</th>
                  <th>Last Active</th>
                  <th className="text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {users.map((u) => {
                  const isSelected = selectedIds.includes(u.id);
                  const scope = scopeByUser.get(u.id);
                  const orgWideOnly = Boolean(scope?.isOrgWideOnly);

                  return (
                    <tr
                      key={u.id}
                      style={{
                        backgroundColor: isSelected
                          ? 'color-mix(in srgb, var(--primary) 8%, transparent)'
                          : undefined,
                      }}
                    >
                      <td className="text-center">
                        <button
                          type="button"
                          className="button ghost icon-only"
                          disabled={orgWideOnly}
                          onClick={() => toggleSelectUser(u.id)}
                          style={{ padding: 0 }}
                          aria-label={`Select ${u.username}`}
                          title={
                            orgWideOnly
                              ? 'Bulk actions require a site-specific membership'
                              : `Select ${u.username}`
                          }
                        >
                          {isSelected ? <CheckSquare size={16} /> : <Square size={16} />}
                        </button>
                      </td>
                      <td>
                        <div className="flex items-center gap-2.5">
                          <div className="grid h-[30px] w-[30px] place-items-center rounded-full bg-[var(--surface-muted)] text-xs font-bold text-[var(--text)]">
                            {u.username.slice(0, 2).toUpperCase()}
                          </div>
                          <div>
                            <strong>{u.full_name}</strong>
                            <small>@{u.username}</small>
                          </div>
                        </div>
                      </td>
                      <td>
                        <span className="text-xs">{u.email || '—'}</span>
                      </td>
                      <td>
                        <div className="flex flex-wrap gap-1">
                          {scope?.orgWide && (
                            <StatusBadge variant="queued" size="sm">
                              Org-wide
                            </StatusBadge>
                          )}
                          {scope?.siteSpecific && (
                            <StatusBadge variant="online" size="sm">
                              Site-specific
                            </StatusBadge>
                          )}
                          {!scope && (
                            <StatusBadge variant="neutral" size="sm">
                              Site-scoped
                            </StatusBadge>
                          )}
                        </div>
                      </td>
                      <td>
                        <div className="flex flex-wrap items-center gap-1">
                          <StatusPill value={u.role} tone="warning" />
                          {scope?.hasDualMembership && scope.siteSpecific && scope.siteSpecific.role !== u.role && (
                            <span className="text-[11px] text-[var(--muted)]">
                              Site: {scope.siteSpecific.role}
                            </span>
                          )}
                        </div>
                      </td>
                      <td>
                        <StatusDot status={u.status} />
                      </td>
                      <td>
                        <span className="muted tabular-nums text-xs">
                          {u.last_active ? formatTimestamp(u.last_active) : 'Never logged in'}
                        </span>
                      </td>
                      <td className="text-right">
                        <div className="inline-flex gap-1">
                          <button
                            type="button"
                            className="button ghost icon-only"
                            onClick={() => {
                              setFocusPasswordOnOpen(false);
                              setActiveDrawerUserId(u.id);
                            }}
                            title="Edit operator"
                            aria-label={`Edit ${u.username}`}
                            style={{ padding: '4px' }}
                          >
                            <Edit2 size={14} />
                          </button>
                          <button
                            type="button"
                            className="button ghost icon-only"
                            onClick={() => {
                              setFocusPasswordOnOpen(true);
                              setActiveDrawerUserId(u.id);
                            }}
                            disabled={!session.is_superuser}
                            title="Reset password"
                            aria-label={`Reset password for ${u.username}`}
                            style={{ padding: '4px' }}
                          >
                            <KeyRound size={14} />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        <div className="px-[18px] pb-[18px]">
          <Pagination
            currentPage={page}
            totalPages={totalPages}
            totalItems={total}
            pageSize={pageSize}
            onPageChange={(p) => setPage(p)}
            onPageSizeChange={(ps) => {
              setPageSize(ps);
              setPage(1);
            }}
          />
        </div>
      </section>
    </>
  );
}
