import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Building2 } from 'lucide-react';
import { platformApi } from '../../services/api';
import { usePlatform } from '../../platform/PlatformContext';
import { Modal } from '../../platform/Modal';
import { StatusBadge } from '../../platform/StatusBadge';
import { FormField, Input, Select } from '../../platform/form';
import { LoadingButton } from '../../platform/loading';
import type { Site } from '../../types';

const SITE_TIMEZONES = [
  { value: 'Africa/Lusaka', label: 'Africa/Lusaka (CAT, UTC+2)' },
  { value: 'Africa/Johannesburg', label: 'Africa/Johannesburg (SAST, UTC+2)' },
  { value: 'UTC', label: 'UTC' },
  { value: 'Australia/Perth', label: 'Australia/Perth (AWST, UTC+8)' },
  { value: 'America/Denver', label: 'America/Denver (MST, UTC-7)' },
  { value: 'America/Toronto', label: 'America/Toronto (EST, UTC-5)' },
  { value: 'America/Santiago', label: 'America/Santiago (CLT, UTC-4)' },
  { value: 'Europe/London', label: 'Europe/London (GMT/BST)' },
];

export function CreateSiteModal({
  isOpen,
  managedSiteId,
  onClose,
  onCreated,
}: {
  isOpen: boolean;
  managedSiteId: number;
  onClose: () => void;
  onCreated: (site: Site) => void;
}) {
  const { organisations = [], selectedSite } = usePlatform();
  const queryClient = useQueryClient();

  const [organisationId, setOrganisationId] = useState<string>(() =>
    String(selectedSite?.organisation ?? organisations[0]?.id ?? ''),
  );
  const [name, setName] = useState('');
  const [code, setCode] = useState('');
  const [industry, setIndustry] = useState('mining');
  const [timezone, setTimezone] = useState(selectedSite?.timezone ?? 'Africa/Lusaka');
  const [validationError, setValidationError] = useState('');

  useEffect(() => {
    if (isOpen) {
      setOrganisationId(String(selectedSite?.organisation ?? organisations[0]?.id ?? ''));
      setName('');
      setCode('');
      setIndustry('mining');
      setTimezone(selectedSite?.timezone ?? 'Africa/Lusaka');
      setValidationError('');
    }
  }, [isOpen, organisations, selectedSite?.organisation, selectedSite?.timezone]);

  const presetsQuery = useQuery({
    queryKey: ['platform-presets'],
    queryFn: ({ signal }) => platformApi.presets(signal),
    enabled: isOpen,
    staleTime: 5 * 60_000,
  });

  const presets = useMemo(() => presetsQuery.data?.presets ?? [], [presetsQuery.data?.presets]);
  const presetOptions = useMemo(() => {
    if (presets.length) return presets.map((p) => ({ value: p.id, label: p.label }));
    return [
      { value: 'mining', label: 'Mining' },
      { value: 'generic', label: 'General GPS-denied environment' },
    ];
  }, [presets]);
  const selectedPreset = presets.find((p) => p.id === industry);

  const mutation = useMutation({
    mutationFn: () =>
      platformApi.createSite(
        {
          organisation: Number(organisationId),
          name: name.trim(),
          code: code.trim(),
          industry: industry.slice(0, 40),
          timezone,
        },
        managedSiteId,
      ),
    onSuccess: (created) => {
      void queryClient.invalidateQueries({ queryKey: ['platform-bootstrap'] });
      onCreated(created);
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
    if (!organisationId || !name.trim() || !code.trim()) {
      setValidationError('Organisation, site name, and site code are required.');
      return;
    }
    if (name.trim().length > 120 || code.trim().length > 32) {
      setValidationError('Site name (max 120) or code (max 32) exceeds field limits.');
      return;
    }
    setValidationError('');
    mutation.mutate();
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={handleClose}
      title="Create Site"
      subtitle="Register a new operational site under an active organisation."
      maxWidth="500px"
    >
      <form onSubmit={handleSubmit} className="grid gap-3">
        <p className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-2 text-xs text-[var(--muted)]">
          Organisations appear here once they have at least one active site. Initial site setup for a brand-new organisation requires Django Admin or CLI.
        </p>

        <FormField label="Organisation" required>
          <Select
            value={organisationId}
            onChange={(e) => setOrganisationId(e.target.value)}
            options={organisations.map((org) => ({ value: org.id, label: org.name }))}
          />
        </FormField>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <FormField label="Site Name" required helperText="Max 120 characters">
            <Input
              required
              maxLength={120}
              value={name}
              placeholder="e.g. East Decline Portal"
              onChange={(e) => {
                setName(e.target.value);
                if (validationError) setValidationError('');
              }}
            />
          </FormField>

          <FormField label="Site Code" required helperText="Unique per organisation (max 32)">
            <Input
              required
              maxLength={32}
              className="font-mono"
              value={code}
              placeholder="e.g. EDP-02"
              onChange={(e) => {
                setCode(e.target.value.toUpperCase());
                if (validationError) setValidationError('');
              }}
            />
          </FormField>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <FormField label="Environment Preset" required>
            <Select
              value={industry}
              disabled={presetsQuery.isLoading}
              onChange={(e) => setIndustry(e.target.value)}
              options={presetOptions}
            />
          </FormField>

          <FormField label="Site Timezone" required>
            <Select
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              options={SITE_TIMEZONES}
            />
          </FormField>
        </div>

        {selectedPreset && (
          <div className="grid gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface-muted)] p-3 text-xs">
            <div className="flex flex-wrap items-center gap-1.5">
              <strong className="text-[var(--text)]">Suggested measurements:</strong>
              {selectedPreset.suggested_measurements.length > 0 ? (
                selectedPreset.suggested_measurements.map((key) => (
                  <StatusBadge key={key} variant="neutral" size="sm">
                    <span className="font-mono">{key}</span>
                  </StatusBadge>
                ))
              ) : (
                <span className="text-[var(--muted)]">None predefined</span>
              )}
            </div>
            {selectedPreset.notice && (
              <p role="note" className="m-0 text-[var(--muted)]">
                {selectedPreset.notice}
              </p>
            )}
          </div>
        )}

        {(validationError || mutation.isError) && (
          <p
            role="alert"
            className="m-0 rounded-md border border-[var(--danger)] bg-[color-mix(in_srgb,var(--danger)_10%,var(--surface))] px-3 py-2 text-xs text-[var(--danger)]"
          >
            {validationError || mutation.error?.message}
          </p>
        )}

        <div className="flex justify-end gap-2 border-t border-[var(--border)] pt-3">
          <button type="button" className="button ghost" onClick={handleClose} disabled={mutation.isPending}>
            Cancel
          </button>
          <LoadingButton
            type="submit"
            className="primary"
            isLoading={mutation.isPending}
            loadingText="Creating..."
            icon={<Building2 size={15} />}
          >
            Create Site
          </LoadingButton>
        </div>
      </form>
    </Modal>
  );
}
