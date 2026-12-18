import { useEffect, useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Plus } from 'lucide-react';
import { platformApi } from '../../services/api';
import { Modal } from '../../platform/Modal';
import { FormField, Input, Select, Textarea } from '../../platform/form';
import { LoadingButton } from '../../platform/loading';
import { StatusBadge } from '../../platform/StatusBadge';
import type { Level, Structure, Zone } from '../../types';
import { ANCHOR_ZONE_CODE_MAX_BYTES, utf8ByteLength } from './zoneSafety';

export function CreateZoneModal({
  isOpen,
  siteId,
  structures,
  levelsByStructure,
  initialLevelId,
  onClose,
  onCreated,
}: {
  isOpen: boolean;
  siteId: number;
  structures: Structure[];
  levelsByStructure: Map<number, Level[]>;
  initialLevelId?: number | null;
  onClose: () => void;
  onCreated?: (zone: Zone) => void;
}) {
  const queryClient = useQueryClient();
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [zoneType, setZoneType] = useState('OPERATIONAL');
  const [levelId, setLevelId] = useState<string>(initialLevelId ? String(initialLevelId) : '');

  useEffect(() => {
    if (isOpen) {
      setLevelId(initialLevelId ? String(initialLevelId) : '');
    }
  }, [isOpen, initialLevelId]);
  const [description, setDescription] = useState('');
  const [isRestricted, setIsRestricted] = useState(false);
  const [isHazardous, setIsHazardous] = useState(false);
  const [active, setActive] = useState(true);
  const [validationError, setValidationError] = useState('');

  const codeBytes = utf8ByteLength(code.trim());
  const exceedsFirmwareLimit = codeBytes > ANCHOR_ZONE_CODE_MAX_BYTES;

  const mutation = useMutation({
    mutationFn: () =>
      platformApi.createZone(siteId, {
        code: code.trim(),
        name: name.trim(),
        zone_type: zoneType.trim() || 'OPERATIONAL',
        description: description.trim(),
        is_restricted: isRestricted,
        is_hazardous: isHazardous,
        level: levelId ? Number(levelId) : null,
        active,
      }),
    onSuccess: (created) => {
      setCode('');
      setName('');
      setZoneType('OPERATIONAL');
      setLevelId('');
      setDescription('');
      setIsRestricted(false);
      setIsHazardous(false);
      setActive(true);
      setValidationError('');
      void queryClient.invalidateQueries({ queryKey: ['zones', siteId] });
      void queryClient.invalidateQueries({ queryKey: ['twin', siteId] });
      void queryClient.invalidateQueries({ queryKey: ['digital-twin', siteId] });
      onCreated?.(created);
      onClose();
    },
  });

  const handleClose = () => {
    if (mutation.isPending) return;
    mutation.reset();
    setValidationError('');
    onClose();
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!code.trim() || !name.trim()) {
      setValidationError('Zone code and zone name are required.');
      return;
    }
    setValidationError('');
    mutation.mutate();
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={handleClose}
      title="Add Managed Zone"
      subtitle="Configure physical sectors, boundaries, level association, or hazardous operational zones."
      maxWidth="500px"
    >
      <form onSubmit={handleSubmit} className="grid gap-2">
        <FormField
          label="Zone Code"
          required
          error={validationError && !code.trim() ? 'Zone code is required.' : undefined}
          helperText="Unique identifier for spatial telemetry (max 64 chars; anchor firmware limit 23 UTF-8 bytes)"
        >
          <Input
            required
            maxLength={64}
            className="font-mono"
            value={code}
            placeholder="e.g. ZONE-SEC-04"
            onChange={(e) => {
              setCode(e.target.value.toUpperCase());
              if (validationError) setValidationError('');
            }}
          />
        </FormField>

        <div className="-mt-2 mb-1 flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="tabular-nums text-[var(--muted)]">
            Firmware byte length: <strong>{codeBytes}</strong> / {ANCHOR_ZONE_CODE_MAX_BYTES} bytes
          </span>
          {exceedsFirmwareLimit && (
            <StatusBadge variant="warning" size="sm">
              Exceeds anchor firmware 23-byte limit
            </StatusBadge>
          )}
        </div>

        <FormField
          label="Zone Name"
          required
          error={validationError && !name.trim() ? 'Zone name is required.' : undefined}
          helperText="Descriptive sector name (max 120 characters)"
        >
          <Input
            required
            maxLength={120}
            value={name}
            placeholder="e.g. Level 3 Extraction Shaft"
            onChange={(e) => {
              setName(e.target.value);
              if (validationError) setValidationError('');
            }}
          />
        </FormField>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <FormField label="Zone Type">
            <Input
              maxLength={40}
              value={zoneType}
              placeholder="OPERATIONAL, REFUGE, WORKSHOP"
              onChange={(e) => setZoneType(e.target.value)}
            />
          </FormField>

          <FormField label="Structure Level">
            <Select value={levelId} onChange={(e) => setLevelId(e.target.value)}>
              <option value="">Unassigned to level</option>
              {structures.map((structure) => {
                const levels = levelsByStructure.get(structure.id) ?? [];
                if (!levels.length) return null;
                return (
                  <optgroup key={structure.id} label={structure.name}>
                    {levels.map((level) => (
                      <option key={level.id} value={level.id}>
                        {level.name} (order {level.sort_order})
                      </option>
                    ))}
                  </optgroup>
                );
              })}
            </Select>
          </FormField>
        </div>

        <FormField label="Description">
          <Textarea
            rows={2}
            value={description}
            placeholder="Optional notes or safety directives"
            onChange={(e) => setDescription(e.target.value)}
          />
        </FormField>

        <div className="grid gap-2 rounded-md border border-[var(--border)] bg-[var(--surface-muted)] p-3 text-xs">
          <label className="flex cursor-pointer items-center gap-2 text-[var(--text)]">
            <input
              type="checkbox"
              checked={isRestricted}
              onChange={(e) => setIsRestricted(e.target.checked)}
            />
            <span>Restricted Access (Authorized personnel only)</span>
          </label>

          <label className="flex cursor-pointer items-center gap-2 text-[var(--text)]">
            <input
              type="checkbox"
              checked={isHazardous}
              onChange={(e) => setIsHazardous(e.target.checked)}
            />
            <span className={isHazardous ? 'font-semibold text-[var(--danger)]' : undefined}>
              Hazard Area (Atmospheric or geotechnical risk)
            </span>
          </label>

          <label className="flex cursor-pointer items-center gap-2 text-[var(--text)]">
            <input
              type="checkbox"
              checked={active}
              onChange={(e) => setActive(e.target.checked)}
            />
            <span>Active for commissioning and layout mapping</span>
          </label>
        </div>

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
          <LoadingButton type="submit" className="primary" isLoading={mutation.isPending} loadingText="Saving..." icon={<Plus size={16} />}>
            Save Zone
          </LoadingButton>
        </div>
      </form>
    </Modal>
  );
}
