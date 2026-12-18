import { useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Plus } from 'lucide-react';
import { platformApi } from '../../services/api';
import { Modal } from '../../platform/Modal';
import { FormField, Input, Textarea } from '../../platform/form';
import { LoadingButton } from '../../platform/loading';
import type { Level, Structure } from '../../types';

export function CreateLevelModal({
  isOpen,
  siteId,
  structure,
  onClose,
  onCreated,
}: {
  isOpen: boolean;
  siteId: number;
  structure: Structure | null;
  onClose: () => void;
  onCreated?: (level: Level) => void;
}) {
  const queryClient = useQueryClient();
  const [name, setName] = useState('');
  const [sortOrder, setSortOrder] = useState('100');
  const [description, setDescription] = useState('');
  const [fieldError, setFieldError] = useState('');

  const mutation = useMutation({
    mutationFn: () => {
      if (!structure) throw new Error('Select a structure first.');
      const parsedOrder = Number.parseInt(sortOrder, 10);
      return platformApi.createLevel(structure.id, siteId, {
        name: name.trim(),
        sort_order: Number.isFinite(parsedOrder) ? parsedOrder : 0,
        description: description.trim(),
      });
    },
    onSuccess: (created) => {
      setName('');
      setSortOrder('100');
      setDescription('');
      setFieldError('');
      if (structure) {
        void queryClient.invalidateQueries({ queryKey: ['structure-levels', siteId, structure.id] });
      }
      void queryClient.invalidateQueries({ queryKey: ['zones', siteId] });
      void queryClient.invalidateQueries({ queryKey: ['twin', siteId] });
      onCreated?.(created);
      onClose();
    },
  });

  const handleClose = () => {
    if (mutation.isPending) return;
    mutation.reset();
    setFieldError('');
    onClose();
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setFieldError('Enter a unique level name for this structure.');
      return;
    }
    if (trimmed.length > 120) {
      setFieldError('Level name cannot exceed 120 characters.');
      return;
    }
    if (!/^-?\d+$/.test(sortOrder.trim())) {
      setFieldError('Sort order must be a whole integer.');
      return;
    }
    setFieldError('');
    mutation.mutate();
  };

  return (
    <Modal
      isOpen={isOpen && Boolean(structure)}
      onClose={handleClose}
      title={structure ? `Add Level · ${structure.name}` : 'Add Level'}
      subtitle="Configure an elevation or horizon used to order Digital Twin map levels."
      maxWidth="480px"
    >
      <form onSubmit={handleSubmit} className="grid gap-3">
        <p className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-2 text-xs text-[var(--muted)]">
          Levels are append-only in this release. Use consistent integer increments (for example: 0 = Surface, 100 = Level 1, 200 = Level 2) so Digital Twin ordering matches physical depth.
        </p>

        <FormField label="Level Name" required error={fieldError || undefined} helperText="Unique within this structure (max 120 characters)">
          <Input
            required
            maxLength={120}
            value={name}
            placeholder="e.g. Level 250 Haulage"
            onChange={(e) => {
              setName(e.target.value);
              if (fieldError) setFieldError('');
            }}
          />
        </FormField>

        <FormField
          label="Depth Sort Order"
          required
          helperText="Lower numbers appear first in Digital Twin menus (0 = Surface, 100 = Level 1, 200 = Level 2)"
        >
          <Input
            type="number"
            step={1}
            required
            className="tabular-nums"
            value={sortOrder}
            onChange={(e) => {
              setSortOrder(e.target.value);
              if (fieldError) setFieldError('');
            }}
          />
        </FormField>

        <FormField label="Description">
          <Textarea
            rows={2}
            value={description}
            placeholder="Optional elevation notes or access directives"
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
          <LoadingButton type="submit" className="primary" isLoading={mutation.isPending} loadingText="Saving..." icon={<Plus size={15} />}>
            Save Level
          </LoadingButton>
        </div>
      </form>
    </Modal>
  );
}
