import { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  Check,
  Info,
  Lock,
  PowerOff,
} from 'lucide-react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { usePlatform } from '../../platform/PlatformContext';
import { platformApi } from '../../services/api';
import { Modal } from '../../platform/Modal';
import { StatusBadge } from '../../platform/StatusBadge';
import { FormField, Input, Select } from '../../platform/form';
import { LoadingButton } from '../../platform/loading';

const COMMON_TIMEZONES = [
  { value: 'Africa/Lusaka', label: 'Africa/Lusaka (CAT, UTC+2 - Zambia Central)' },
  { value: 'Africa/Johannesburg', label: 'Africa/Johannesburg (SAST, UTC+2)' },
  { value: 'UTC', label: 'UTC (Universal Coordinated Time)' },
  { value: 'Australia/Perth', label: 'Australia/Perth (AWST, UTC+8 - Pilbara Mining)' },
  { value: 'America/Denver', label: 'America/Denver (MST, UTC-7)' },
  { value: 'America/Toronto', label: 'America/Toronto (EST, UTC-5)' },
  { value: 'America/Santiago', label: 'America/Santiago (CLT, UTC-4 - Atacama Mining)' },
  { value: 'Europe/London', label: 'Europe/London (GMT/BST)' },
];

export function SiteProfileTab({
  onDirtyChange,
}: {
  onDirtyChange?: (isDirty: boolean) => void;
}) {
  const { selectedSite, can } = usePlatform();
  const queryClient = useQueryClient();
  const hasSitePermission = can('manage_sites');
  const siteId = selectedSite?.id;

  const siteDetailQuery = useQuery({
    queryKey: ['site-detail', siteId],
    queryFn: ({ signal }) => platformApi.siteDetail(siteId!, signal),
    enabled: Boolean(siteId),
    staleTime: 30_000,
  });

  const presetsQuery = useQuery({
    queryKey: ['platform-presets'],
    queryFn: ({ signal }) => platformApi.presets(signal),
    staleTime: 5 * 60_000,
  });

  const authoritativeSite = siteDetailQuery.data ?? selectedSite;

  const [siteName, setSiteName] = useState(authoritativeSite?.name ?? '');
  const [industry, setIndustry] = useState(authoritativeSite?.industry ?? 'generic');
  const [timezone, setTimezone] = useState(authoritativeSite?.timezone ?? 'Africa/Lusaka');
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [confirmDeactivate, setConfirmDeactivate] = useState(false);
  const [nameError, setNameError] = useState('');

  useEffect(() => {
    if (authoritativeSite) {
      setSiteName(authoritativeSite.name);
      setIndustry(authoritativeSite.industry || 'generic');
      setTimezone(authoritativeSite.timezone || 'Africa/Lusaka');
    }
  }, [authoritativeSite]);

  const isDirty = Boolean(
    authoritativeSite &&
      (siteName.trim() !== authoritativeSite.name ||
        industry !== authoritativeSite.industry ||
        timezone !== authoritativeSite.timezone),
  );

  useEffect(() => {
    onDirtyChange?.(isDirty);
  }, [isDirty, onDirtyChange]);

  const presets = useMemo(() => presetsQuery.data?.presets ?? [], [presetsQuery.data?.presets]);

  const presetOptions = useMemo(() => {
    const base = presets.map((p) => ({ value: p.id, label: p.label }));
    const savedIndustry = authoritativeSite?.industry;
    if (savedIndustry && !base.some((opt) => opt.value === savedIndustry)) {
      base.unshift({
        value: savedIndustry,
        label: `Current value: ${savedIndustry}`,
      });
    }
    if (base.length === 0) {
      base.push({ value: industry || 'generic', label: industry || 'generic' });
    }
    return base;
  }, [presets, authoritativeSite?.industry, industry]);

  const timezoneOptions = useMemo(() => {
    const opts = [...COMMON_TIMEZONES];
    if (timezone && !opts.some((opt) => opt.value === timezone)) {
      opts.unshift({ value: timezone, label: timezone });
    }
    return opts;
  }, [timezone]);

  const selectedPreset = presets.find((p) => p.id === industry);

  const updateMutation = useMutation({
    mutationFn: (override?: { active: boolean }) => {
      if (!authoritativeSite) throw new Error('No site selected');
      const payload = override
        ? { active: override.active }
        : {
            name: siteName.trim(),
            industry: industry.slice(0, 40),
            timezone,
          };
      return platformApi.updateSite(authoritativeSite.id, payload);
    },
    onSuccess: (updated) => {
      setConfirmDeactivate(false);
      void queryClient.invalidateQueries({ queryKey: ['platform-bootstrap'] });
      void queryClient.invalidateQueries({ queryKey: ['site-detail', updated.id] });
      void queryClient.invalidateQueries({ queryKey: ['sites'] });
      void queryClient.invalidateQueries({ queryKey: ['dashboard'] });
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    },
  });

  const handleSave = () => {
    if (!siteName.trim()) {
      setNameError('Display name is required.');
      return;
    }
    if (siteName.trim().length > 120) {
      setNameError('Display name cannot exceed 120 characters.');
      return;
    }
    if (industry.length > 40) {
      return;
    }
    setNameError('');
    updateMutation.mutate(undefined);
  };

  return (
    <div className="settings-tab-content">
      <div className="settings-section-header">
        <div>
          <h2 className="settings-section-title">Site Profile &amp; Localization</h2>
          <p className="settings-section-desc">
            Persistent site identity, operating preset, and site timezone stored in the Django backend.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {!hasSitePermission && (
            <span className="status-pill warning inline-flex gap-1">
              <Lock size={12} aria-hidden="true" /> Read-Only Mode
            </span>
          )}
          {isDirty && <span className="status-pill warning">Unsaved Changes</span>}
        </div>
      </div>

      <div className="callout-muted">
        <Info size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
        <span>
          Changes here persist to{' '}
          <strong>{authoritativeSite?.name ?? 'the selected site'}</strong>{' '}
          (<code className="font-mono">{authoritativeSite?.code ?? 'N/A'}</code>) in Django and apply for all permitted operators.
        </span>
      </div>

      <section className="settings-divider-section" aria-labelledby="site-identity-heading">
        <div className="settings-divider-section-header">
          <h3 id="site-identity-heading">Site Identity &amp; Active Scope</h3>
          <p>Enterprise ownership, persistent display identity, and active operational status.</p>
        </div>

        <div className="settings-grid-2">
          <FormField label="Parent Organization" helperText="Governed by parent enterprise tenancy">
            <Input value={authoritativeSite?.organisation_name ?? 'Unavailable'} disabled readOnly />
          </FormField>

          <FormField label="Site Code (Immutable Identifier)" helperText="Unique hardware telemetry routing prefix">
            <Input
              value={authoritativeSite?.code ?? ''}
              disabled
              readOnly
              className="font-mono"
            />
          </FormField>

          <FormField
            label="Display Name"
            required
            error={nameError || undefined}
            helperText="Human-readable site title displayed on consoles (max 120 characters)"
          >
            <Input
              maxLength={120}
              value={siteName}
              onChange={(e) => {
                setSiteName(e.target.value);
                if (nameError) setNameError('');
              }}
              disabled={!hasSitePermission}
              placeholder="e.g. Copperbelt Horizon Alpha"
            />
          </FormField>

          <div className="grid gap-1.5 content-start">
            <span className="text-[0.82rem] font-semibold text-[var(--text)]">
              Operational Scope Status
            </span>
            <div className="flex min-h-[38px] items-center justify-between gap-2 rounded-[7px] border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-1.5">
              <StatusBadge variant={authoritativeSite?.active ? 'online' : 'offline'} size="sm" dot>
                {authoritativeSite?.active ? 'Active in Cockpit' : 'Inactive'}
              </StatusBadge>
            </div>
            <span className="text-xs text-[var(--muted)]">
              {authoritativeSite?.active ? 'Included in permitted operator site switchers.' : 'Inactive in cockpit scope.'}
            </span>
          </div>
        </div>
      </section>

      <section className="settings-divider-section" aria-labelledby="site-preset-heading">
        <div className="settings-divider-section-header">
          <h3 id="site-preset-heading">Operating Environment Preset</h3>
          <p>Backend-supported site classification presets (max 40 characters).</p>
        </div>

        <FormField label="Environment Preset">
          <Select
            value={industry}
            onChange={(e) => setIndustry(e.target.value)}
            disabled={!hasSitePermission || presetsQuery.isLoading}
            options={presetOptions}
          />
        </FormField>

        {presetsQuery.isError && (
          <p role="alert" className="m-0 text-xs text-[var(--danger)]">
            Could not load backend presets. Showing saved site value.
          </p>
        )}

        {selectedPreset && (
          <div className="grid gap-2 rounded-md border border-[var(--border)] bg-[var(--surface-muted)] p-3 text-xs">
            <div>
              <strong className="text-[var(--text)]">Suggested measurement keys</strong>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {selectedPreset.suggested_measurements.length > 0 ? (
                  selectedPreset.suggested_measurements.map((key) => (
                    <StatusBadge key={key} variant="neutral" size="sm">
                      <span className="font-mono">{key}</span>
                    </StatusBadge>
                  ))
                ) : (
                  <span className="text-[var(--muted)]">None predefined for this preset</span>
                )}
              </div>
            </div>
            {selectedPreset.notice && (
              <p role="note" className="m-0 text-[var(--muted)]">
                {selectedPreset.notice}
              </p>
            )}
          </div>
        )}
      </section>

      <section className="settings-divider-section" aria-labelledby="site-localization-heading">
        <div className="settings-divider-section-header">
          <h3 id="site-localization-heading">Localization</h3>
          <p>Site clock alignment for dashboard charts, timestamps, and reporting views.</p>
        </div>

        <FormField
          label="Site Timezone (IANA)"
          helperText="All monitoring timelines and audit timestamps render in this timezone"
        >
          <Select
            value={timezone}
            onChange={(e) => setTimezone(e.target.value)}
            disabled={!hasSitePermission}
            options={timezoneOptions}
          />
        </FormField>
      </section>

      {hasSitePermission && authoritativeSite?.active && (
        <section className="settings-divider-section" aria-labelledby="site-danger-heading">
          <div className="settings-danger-strip">
            <div>
              <h3 id="site-danger-heading" className="m-0 text-[0.9rem] font-semibold text-[var(--text)]">
                Deactivate Site
              </h3>
              <p className="m-0 mt-0.5 text-xs text-[var(--muted)]">
                Removes {authoritativeSite.code} from active cockpit scope and halts incoming gateway uplinks.
              </p>
            </div>
            <button
              type="button"
              className="button danger cp-btn-compact"
              onClick={() => setConfirmDeactivate(true)}
            >
              <PowerOff size={13} aria-hidden="true" /> Deactivate site…
            </button>
          </div>
        </section>
      )}

      <Modal
        isOpen={confirmDeactivate}
        onClose={() => !updateMutation.isPending && setConfirmDeactivate(false)}
        title={`Deactivate ${authoritativeSite?.name ?? 'site'}?`}
        subtitle="Confirm irreversible cockpit removal"
        maxWidth="460px"
      >
        <div className="grid gap-3">
          <div
            role="alert"
            className="flex items-start gap-2 rounded-md border border-[var(--danger)] bg-[color-mix(in_srgb,var(--danger)_10%,var(--surface))] p-3 text-xs text-[var(--text)]"
          >
            <AlertTriangle size={16} className="mt-0.5 shrink-0 text-[var(--danger)]" aria-hidden="true" />
            <div>
              <strong>This action immediately removes the site from active cockpit access.</strong>
              <p className="mb-0 mt-1 text-[var(--muted)]">
                Deactivating <strong>{authoritativeSite?.code}</strong> sets <code className="font-mono">active = false</code>, removes it from all operator permitted-site lists, and rejects incoming gateway uplinks until reactivated in Django Admin.
              </p>
            </div>
          </div>
          {updateMutation.isError && (
            <p
              role="alert"
              className="m-0 rounded-md border border-[var(--danger)] bg-[color-mix(in_srgb,var(--danger)_10%,var(--surface))] px-3 py-2 text-xs text-[var(--danger)]"
            >
              {updateMutation.error.message}
            </p>
          )}
          <div className="flex justify-end gap-2 border-t border-[var(--border)] pt-3">
            <button
              type="button"
              className="button secondary"
              disabled={updateMutation.isPending}
              onClick={() => setConfirmDeactivate(false)}
            >
              Cancel
            </button>
            <LoadingButton
              type="button"
              className="danger"
              isLoading={updateMutation.isPending}
              loadingText="Deactivating..."
              onClick={() => updateMutation.mutate({ active: false })}
            >
              Confirm Deactivation
            </LoadingButton>
          </div>
        </div>
      </Modal>

      <div className="settings-action-bar">
        {saveSuccess && (
          <span role="status" className="save-feedback-message">
            <Check size={14} aria-hidden="true" /> Site configuration persisted to backend database.
          </span>
        )}
        {updateMutation.isError && !confirmDeactivate && (
          <span role="alert" className="save-error-message">
            {updateMutation.error.message}
          </span>
        )}
        <LoadingButton
          className="button primary"
          onClick={handleSave}
          isLoading={updateMutation.isPending}
          disabled={!isDirty || !hasSitePermission}
        >
          Save Site Profile
        </LoadingButton>
      </div>
    </div>
  );
}
