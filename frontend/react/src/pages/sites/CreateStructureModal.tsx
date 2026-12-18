import { useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Plus } from 'lucide-react';
import { platformApi } from '../../services/api';
import { Modal } from '../../platform/Modal';
import { FormField, Input, Select, Textarea } from '../../platform/form';
import { LoadingButton } from '../../platform/loading';
import type { Structure } from '../../types';

const STRUCTURE_TYPE_OPTIONS = [
  { value: 'FACILITY', label: 'Facility' },
  { value: 'SHAFT', label: 'Shaft' },
  { value: 'DECLINE', label: 'Decline / Ramp' },
  { value: 'PORTAL', label: 'Portal / Surface' },
  { value: 'PLANT', label: 'Processing Plant' },
  { value: 'TUNNEL', label: 'Tunnel / Bore' },
];

export function CreateStructureModal({
  isOpen,
  siteId,
  onClose,
  onCreated,
}: {
  isOpen: boolean;
  siteId: number;
  onClose: () => void;
  onCreated?: (structure: Structure) => void;
}) {
  const queryClient = useQueryClient();
  const [name, setName] = useState('');
  const [structureType, setStructureType] = useState('FACILITY');
  const [description, setDescription] = useState('');
  const [nameError, setNameError] = useState('');

  const mutation = useMutation({
    mutationFn: () =>
      platformApi.createStructure(siteId, {
        name: name.trim(),
        structure_type: structureType.trim() || 'FACILITY',
        description: description.trim(),
      }),
    onSuccess: (created) => {
      setName('');
      setStructureType('FACILITY');
      setDescription('');
      setNameError('');
      void queryClient.invalidateQueries({ queryKey: ['structures', siteId] });
      onCreated?.(created);
      onClose();
    },
  });

  const handleClose = () => {
    if (mutation.isPending) return;
    mutation.reset();
    setNameError('');
    onClose();
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setNameError('Enter a unique structure name for this site.');
      return;
    }
    if (trimmed.length > 120) {
      setNameError('Structure name cannot exceed 120 characters.');
      return;
    }
    setNameError('');
    mutation.mutate();
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={handleClose}
      title="Add Site Structure"
      subtitle="Define a physical shaft, decline, tunnel, or surface facility for organising depth levels."
      maxWidth="480px"
    >
      <form onSubmit={handleSubmit} className="grid gap-3">
        <p className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-2 text-xs text-[var(--muted)]">
          Structures and levels are append-only in this release and cannot be renamed or deleted from the cockpit after creation.
        </p>

        <FormField label="Structure Name" required error={nameError} helperText="Unique within this site (max 120 characters)">
          <Input
            required
            maxLength={120}
            value={name}
            placeholder="e.g. Main Production Shaft"
            onChange={(e) => {
              setName(e.target.value);
              if (nameError) setNameError('');
            }}
            onBlur={() => {
              if (!name.trim()) setNameError('Enter a unique structure name for this site.');
            }}
          />
        </FormField>

        <FormField label="Structure Type" helperText="Categorises physical topology">
          <Select
            value={structureType}
            options={STRUCTURE_TYPE_OPTIONS}
            onChange={(e) => setStructureType(e.target.value)}
          />
        </FormField>

        <FormField label="Description">
          <Textarea
            rows={2}
            value={description}
            placeholder="Optional structural notes or elevation bounds"
            onChange={(e) => setDescription(e.target.value)}
          />
        </FormField>

        {mutation.isError && (
          <p
            role="alert"
            className="rounded-md border border-[var(--danger)] bg-[color-mix(in_srgb,var(--danger)_10%,var(--surface))] px-3 py-2 text-xs text-[var(--danger)]"
          >
            {mutation.error.message}
          </p>
        )}

        <div className="flex justify-end gap-2 border-t border-[var(--border)] pt-3">
          <button type="button" className="button ghost" onClick={handleClose} disabled={mutation.isPending}>
            Cancel
          </button>
          <LoadingButton type="submit" className="primary" isLoading={mutation.isPending} loadingText="Creating..." icon={<Plus size={15} />}>
            Save Structure
          </LoadingButton>
        </div>
      </form>
    </Modal>
  );
}
