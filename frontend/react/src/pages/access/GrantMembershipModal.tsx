import { useEffect, useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { ShieldPlus } from 'lucide-react';
import { ApiError, platformApi } from '../../services/api';
import { Modal } from '../../platform/Modal';
import { FormField, Input, Select } from '../../platform/form';
import { LoadingButton } from '../../platform/loading';
import { assignableRoles } from './membershipScope';

export function GrantMembershipModal({
  isOpen,
  siteId,
  siteName,
  isSuperuser,
  initialUsername = '',
  onClose,
  onGranted,
  onSwitchToCreate,
}: {
  isOpen: boolean;
  siteId: number;
  siteName: string;
  isSuperuser?: boolean;
  initialUsername?: string;
  onClose: () => void;
  onGranted?: (username: string, role: string) => void;
  onSwitchToCreate?: (username: string) => void;
}) {
  const queryClient = useQueryClient();
  const [username, setUsername] = useState(initialUsername);
  const [role, setRole] = useState('VIEWER');

  useEffect(() => {
    if (isOpen) {
      setUsername(initialUsername);
      setRole('VIEWER');
    }
  }, [isOpen, initialUsername]);

  const mutation = useMutation({
    mutationFn: () => platformApi.assignMembership(siteId, username.trim(), role),
    onSuccess: (membership) => {
      void queryClient.invalidateQueries({ queryKey: ['admin-users'] });
      void queryClient.invalidateQueries({ queryKey: ['memberships', siteId] });
      void queryClient.invalidateQueries({ queryKey: ['audit', siteId] });
      onGranted?.(membership.username || username.trim(), membership.role);
      onClose();
    },
  });

  const isNotFound = mutation.error instanceof ApiError && mutation.error.status === 404;

  const handleClose = () => {
    if (mutation.isPending) return;
    mutation.reset();
    onClose();
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!username.trim()) return;
    mutation.mutate();
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={handleClose}
      title="Grant Site Access"
      subtitle={`Assign an existing operator account to ${siteName}.`}
      maxWidth="460px"
    >
      <form onSubmit={handleSubmit} className="grid gap-3">
        <p className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-2 text-xs text-[var(--muted)]">
          Enter the exact Django username. If the operator already holds a suspended membership at this site, assigning access reactivates it with the selected role.
        </p>

        <FormField label="Existing Username" required helperText="Exact account username">
          <Input
            required
            value={username}
            placeholder="e.g. jdoe_shift1"
            onChange={(e) => {
              setUsername(e.target.value);
              if (mutation.isError) mutation.reset();
            }}
          />
        </FormField>

        <FormField label="Site Role" required helperText={isSuperuser ? undefined : 'Organisation administrator grants require a superuser.'}>
          <Select
            value={role}
            options={assignableRoles(isSuperuser).map((r) => ({ value: r, label: r }))}
            onChange={(e) => setRole(e.target.value)}
          />
        </FormField>

        {mutation.isError && (
          <div
            role="alert"
            className="grid gap-2 rounded-md border border-[var(--danger)] bg-[color-mix(in_srgb,var(--danger)_10%,var(--surface))] px-3 py-2 text-xs text-[var(--danger)]"
          >
            <p className="m-0">
              {isNotFound
                ? `No existing operator account matches "${username.trim()}".`
                : mutation.error.message}
            </p>
            {isNotFound && onSwitchToCreate && (
              <div>
                <button
                  type="button"
                  className="button secondary cp-btn-compact"
                  onClick={() => {
                    const typed = username.trim();
                    mutation.reset();
                    onClose();
                    onSwitchToCreate(typed);
                  }}
                >
                  Create new operator instead
                </button>
              </div>
            )}
          </div>
        )}

        <div className="flex justify-end gap-2 border-t border-[var(--border)] pt-3">
          <button type="button" className="button ghost" onClick={handleClose} disabled={mutation.isPending}>
            Cancel
          </button>
          <LoadingButton
            type="submit"
            className="primary"
            isLoading={mutation.isPending}
            loadingText="Assigning..."
            icon={<ShieldPlus size={15} />}
          >
            Grant Access
          </LoadingButton>
        </div>
      </form>
    </Modal>
  );
}
