import { useEffect, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, Save, ShieldAlert } from 'lucide-react';
import { platformApi } from '../../services/api';
import { SlideOverDrawer } from '../../platform/SlideOverDrawer';
import { StatusBadge } from '../../platform/StatusBadge';
import { FormField, Input, Select, Textarea } from '../../platform/form';
import { LoadingButton } from '../../platform/loading';
import type { FacilityLayout, Level, Structure, Zone } from '../../types';
import { ANCHOR_ZONE_CODE_MAX_BYTES, findZoneImpact, utf8ByteLength } from './zoneSafety';

export function ZoneEditorDrawer({
  zone,
  siteId,
  canEdit,
  structures,
  levelsByStructure,
  layout,
  onClose,
  onSaved,
}: {
  zone: Zone | null;
  siteId: number;
  canEdit: boolean;
  structures: Structure[];
  levelsByStructure: Map<number, Level[]>;
  layout?: FacilityLayout;
  onClose: () => void;
  onSaved: (updated: Zone) => void;
}) {
  const queryClient = useQueryClient();
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [zoneType, setZoneType] = useState('OPERATIONAL');
  const [levelId, setLevelId] = useState('');
  const [description, setDescription] = useState('');
  const [isRestricted, setIsRestricted] = useState(false);
  const [isHazardous, setIsHazardous] = useState(false);
  const [active, setActive] = useState(true);
  const [impactConfirmed, setImpactConfirmed] = useState(false);
  const [validationError, setValidationError] = useState('');

  useEffect(() => {
    if (!zone) return;
    setCode(zone.code);
    setName(zone.name);
    setZoneType(zone.zone_type);
    setLevelId(zone.level != null ? String(zone.level) : '');
    setDescription(zone.description ?? '');
    setIsRestricted(zone.is_restricted);
    setIsHazardous(zone.is_hazardous);
    setActive(zone.active);
    setImpactConfirmed(false);
    setValidationError('');
  }, [zone]);

  const devicesQuery = useQuery({
    queryKey: ['devices', siteId],
    queryFn: ({ signal }) => platformApi.devices(siteId, undefined, signal),
    enabled: Boolean(zone && siteId),
    staleTime: 15_000,
  });

  const mutation = useMutation({
    mutationFn: () => {
      if (!zone) throw new Error('No zone selected.');
      return platformApi.updateZone(
        zone.id,
        {
          code: code.trim(),
          name: name.trim(),
          zone_type: zoneType.trim() || 'OPERATIONAL',
          level: levelId ? Number(levelId) : null,
          description: description.trim(),
          is_restricted: isRestricted,
          is_hazardous: isHazardous,
          active,
        },
        siteId,
      );
    },
    onSuccess: (updated) => {
      void queryClient.invalidateQueries({ queryKey: ['zones', siteId] });
      void queryClient.invalidateQueries({ queryKey: ['twin', siteId] });
      void queryClient.invalidateQueries({ queryKey: ['digital-twin', siteId] });
      void queryClient.invalidateQueries({ queryKey: ['layout', siteId] });
      onSaved(updated);
      onClose();
    },
  });

  if (!zone) return null;

  const trimmedCode = code.trim();
  const codeChanged = trimmedCode !== zone.code;
  const deactivating = zone.active && !active;
  const impact = findZoneImpact(zone, devicesQuery.data?.nodes, layout);
  const requiresSafetyConfirmation =
    canEdit && (deactivating || (codeChanged && impact.hasImpact));
  const codeBytes = utf8ByteLength(trimmedCode);
  const exceedsFirmwareLimit = codeBytes > ANCHOR_ZONE_CODE_MAX_BYTES;

  const isDirty =
    trimmedCode !== zone.code ||
    name.trim() !== zone.name ||
    (zoneType.trim() || 'OPERATIONAL') !== zone.zone_type ||
    (levelId ? Number(levelId) : null) !== zone.level ||
    description.trim() !== (zone.description ?? '') ||
    isRestricted !== zone.is_restricted ||
    isHazardous !== zone.is_hazardous ||
    active !== zone.active;

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!canEdit) return;
    if (!trimmedCode || !name.trim()) {
      setValidationError('Zone code and zone name are required.');
      return;
    }
    if (requiresSafetyConfirmation && !impactConfirmed) {
      setValidationError('Confirm the live location and layout impact before saving this change.');
      return;
    }
    setValidationError('');
    mutation.mutate();
  };

  return (
    <SlideOverDrawer
      isOpen={Boolean(zone)}
      onClose={() => !mutation.isPending && onClose()}
      title={zone.name}
      subtitle={<span className="font-mono">{zone.code} · {zone.zone_type}</span>}
      badge={
        <StatusBadge variant={zone.active ? 'online' : 'neutral'} size="sm" dot>
          {zone.active ? 'Active' : 'Inactive'}
        </StatusBadge>
      }
      footer={
        canEdit ? (
          <div className="flex w-full justify-end gap-2">
            <button type="button" className="button ghost" onClick={onClose} disabled={mutation.isPending}>
              Cancel
            </button>
            <LoadingButton
              type="submit"
              form="zone-editor-form"
              className="primary"
              isLoading={mutation.isPending}
              loadingText="Saving..."
              disabled={!isDirty || (requiresSafetyConfirmation && !impactConfirmed)}
              icon={<Save size={15} />}
            >
              Save Zone Changes
            </LoadingButton>
          </div>
        ) : undefined
      }
    >
      <form id="zone-editor-form" onSubmit={handleSubmit} className="grid gap-3">
        {!canEdit && (
          <p className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-2 text-xs text-[var(--muted)]">
            Read-only view. Site management permission is required to modify zones.
          </p>
        )}

        <FormField label="Zone Code" required helperText="Unique identifier (max 64 chars; anchor firmware limit 23 UTF-8 bytes)">
          <Input
            required
            maxLength={64}
            disabled={!canEdit}
            className="font-mono"
            value={code}
            onChange={(e) => {
              setCode(e.target.value.toUpperCase());
              setImpactConfirmed(false);
              if (validationError) setValidationError('');
            }}
          />
        </FormField>

        <div className="-mt-2 flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="tabular-nums text-[var(--muted)]">
            Firmware byte length: <strong>{codeBytes}</strong> / {ANCHOR_ZONE_CODE_MAX_BYTES} bytes
          </span>
          {exceedsFirmwareLimit && (
            <StatusBadge variant="warning" size="sm">
              Exceeds 23-byte anchor limit
            </StatusBadge>
          )}
        </div>

        <FormField label="Zone Name" required>
          <Input
            required
            maxLength={120}
            disabled={!canEdit}
            value={name}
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
              disabled={!canEdit}
              value={zoneType}
              onChange={(e) => setZoneType(e.target.value)}
            />
          </FormField>

          <FormField label="Structure Level">
            <Select disabled={!canEdit} value={levelId} onChange={(e) => setLevelId(e.target.value)}>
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
            rows={3}
            disabled={!canEdit}
            value={description}
            placeholder="Operational boundaries or safety notes"
            onChange={(e) => setDescription(e.target.value)}
          />
        </FormField>

        <div className="grid gap-2 rounded-md border border-[var(--border)] bg-[var(--surface-muted)] p-3 text-xs">
          <label className="flex cursor-pointer items-center gap-2 text-[var(--text)]">
            <input
              type="checkbox"
              disabled={!canEdit}
              checked={isRestricted}
              onChange={(e) => setIsRestricted(e.target.checked)}
            />
            <span>Restricted Access (Authorized personnel only)</span>
          </label>

          <label className="flex cursor-pointer items-center gap-2 text-[var(--text)]">
            <input
              type="checkbox"
              disabled={!canEdit}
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
              disabled={!canEdit}
              checked={active}
              onChange={(e) => {
                setActive(e.target.checked);
                setImpactConfirmed(false);
                if (validationError) setValidationError('');
              }}
            />
            <span>Zone Active (Required for anchor location evidence &amp; commissioning)</span>
          </label>
        </div>

        {requiresSafetyConfirmation && (
          <div
            role="alert"
            className="grid gap-2 rounded-md border border-[var(--warning)] bg-[color-mix(in_srgb,var(--warning)_10%,var(--surface))] p-3 text-xs text-[var(--text)]"
          >
            <div className="flex items-start gap-2 font-semibold text-[var(--warning)]">
              <AlertTriangle size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
              <span>Live location evidence &amp; layout impact review required</span>
            </div>
            <p className="m-0 leading-relaxed text-[var(--text)]">
              {deactivating
                ? 'Deactivating this zone excludes it from new anchor commissioning and immediately invalidates active location qualification.'
                : 'Renaming this zone code while anchors remain provisioned with the previous code immediately invalidates live location qualification until anchors are recommissioned.'}
            </p>
            {impact.affectedAnchors.length > 0 && (
              <p className="m-0 font-mono text-[var(--text)]">
                Commissioned infrastructure referencing this zone:{' '}
                <strong>{impact.affectedAnchors.map((a) => a.node_id).join(', ')}</strong>. Live wearable evidence through these nodes will downgrade to LAST_KNOWN / UNKNOWN and provisioning retries will be blocked.
              </p>
            )}
            {impact.affectedLayoutFeatureIds.length > 0 && (
              <p className="m-0 text-[var(--muted)]">
                Facility layout features referencing this zone ({impact.affectedLayoutFeatureIds.length}):{' '}
                <span className="font-mono">{impact.affectedLayoutFeatureIds.join(', ')}</span>.
                {deactivating && ' Future layout saves will fail until those features are updated or removed.'}
              </p>
            )}
            {devicesQuery.isLoading && (
              <p className="m-0 text-[var(--muted)]">Checking commissioned site anchors…</p>
            )}
            <label className="mt-1 flex cursor-pointer items-start gap-2 font-semibold text-[var(--text)]">
              <input
                type="checkbox"
                checked={impactConfirmed}
                onChange={(e) => {
                  setImpactConfirmed(e.target.checked);
                  if (validationError) setValidationError('');
                }}
              />
              <span>I understand the live location and layout impact and confirm this update.</span>
            </label>
          </div>
        )}

        {(isHazardous !== zone.is_hazardous || deactivating) && (
          <p className="flex items-start gap-1.5 text-[11px] text-[var(--muted)]">
            <ShieldAlert size={13} className="mt-0.5 shrink-0" aria-hidden="true" />
            <span>Note: Zone attribute changes are saved directly without generating an audit log entry in this release.</span>
          </p>
        )}

        {(validationError || mutation.isError) && (
          <div
            role="alert"
            className="rounded-md border border-[var(--danger)] bg-[color-mix(in_srgb,var(--danger)_10%,var(--surface))] px-3 py-2 text-xs text-[var(--danger)]"
          >
            {validationError || mutation.error?.message}
          </div>
        )}
      </form>
    </SlideOverDrawer>
  );
}
