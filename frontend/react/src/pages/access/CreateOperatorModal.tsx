import { useEffect, useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { UserPlus } from 'lucide-react';
import { platformApi } from '../../services/api';
import { Modal } from '../../platform/Modal';
import { FormField, Input, Select } from '../../platform/form';
import { LoadingButton } from '../../platform/loading';
import { assignableRoles } from './membershipScope';

export function CreateOperatorModal({
  isOpen,
  siteId,
  isSuperuser,
  initialUsername = '',
  onClose,
  onCreated,
}: {
  isOpen: boolean;
  siteId: number;
  isSuperuser?: boolean;
  initialUsername?: string;
  onClose: () => void;
  onCreated?: (result: { id: number; username: string; message: string }) => void;
}) {
  const queryClient = useQueryClient();
  const [username, setUsername] = useState(initialUsername);
  const [firstName, setFirstName] = useState('');
  const [lastName, setLastName] = useState('');
  const [email, setEmail] = useState('');
  const [role, setRole] = useState('VIEWER');

  useEffect(() => {
    if (isOpen) {
      setUsername(initialUsername);
      setFirstName('');
      setLastName('');
      setEmail('');
      setRole('VIEWER');
    }
  }, [isOpen, initialUsername]);

  const mutation = useMutation({
    mutationFn: () =>
      platformApi.createUser(siteId, {
        username: username.trim(),
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        email: email.trim(),
        role,
      }),
    onSuccess: (created) => {
      const createdUsername = username.trim();
      setUsername('');
      setFirstName('');
      setLastName('');
      setEmail('');
      setRole('VIEWER');
      void queryClient.invalidateQueries({ queryKey: ['admin-users'] });
      void queryClient.invalidateQueries({ queryKey: ['memberships', siteId] });
      void queryClient.invalidateQueries({ queryKey: ['audit', siteId] });
      onCreated?.({ id: created.id, username: createdUsername, message: created.message });
      onClose();
    },
  });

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
      title="Provision New Operator"
      subtitle="Create an authorized operational account on this deployment."
      maxWidth="460px"
    >
      <form onSubmit={handleSubmit} className="grid gap-2">
        <FormField label="Django Username" required helperText="Unique operational username">
          <Input
            required
            value={username}
            placeholder="e.g. jdoe_shift1"
            onChange={(e) => setUsername(e.target.value)}
          />
        </FormField>

        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          <FormField label="First Name">
            <Input
              value={firstName}
              placeholder="e.g. Jane"
              onChange={(e) => setFirstName(e.target.value)}
            />
          </FormField>

          <FormField label="Last Name">
            <Input
              value={lastName}
              placeholder="e.g. Banda"
              onChange={(e) => setLastName(e.target.value)}
            />
          </FormField>
        </div>

        <FormField label="Email Address" helperText="Corporate or shift alert email">
          <Input
            type="email"
            value={email}
            placeholder="operator@mine.internal"
            onChange={(e) => setEmail(e.target.value)}
          />
        </FormField>

        <FormField
          label="Role"
          required
          helperText={isSuperuser ? undefined : 'Organisation administrator grants require a superuser.'}
        >
          <Select
            value={role}
            options={assignableRoles(isSuperuser).map((r) => ({ value: r, label: r }))}
            onChange={(e) => setRole(e.target.value)}
          />
        </FormField>

        {mutation.isError && (
          <div
            role="alert"
            className="rounded-md border border-[var(--danger)] bg-[color-mix(in_srgb,var(--danger)_10%,var(--surface))] px-3 py-2 text-xs text-[var(--danger)]"
          >
            {mutation.error.message}
          </div>
        )}

        <div className="mt-2 flex justify-end gap-2 border-t border-[var(--border)] pt-3">
          <button type="button" className="button ghost" onClick={handleClose} disabled={mutation.isPending}>
            Cancel
          </button>
          <LoadingButton
            type="submit"
            className="primary"
            isLoading={mutation.isPending}
            loadingText="Registering..."
            icon={<UserPlus size={15} />}
          >
            Create Account
          </LoadingButton>
        </div>
      </form>
    </Modal>
  );
}
