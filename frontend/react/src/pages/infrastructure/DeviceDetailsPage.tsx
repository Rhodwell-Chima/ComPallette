import { useState } from 'react';
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  ArrowLeft,
  BatteryCharging,
  CheckCircle2,
  Cpu,
  Link2,
  Package,
  Radio,
  RefreshCw,
  Server,
  ShieldAlert,
  Thermometer,
  User,
  Watch,
  XCircle,
} from 'lucide-react';
import { ApiError, platformApi } from '../../services/api';
import { usePlatform } from '../../platform/PlatformContext';
import { Modal } from '../../platform/Modal';
import { StatusBadge } from '../../platform/StatusBadge';
import { ErrorState, LoadingState } from '../../platform/ui';
import { DeviceHistory, DeviceSummary } from './DeviceEvidence';
import { SensorCapabilitiesPanel } from './SensorCapabilitiesPanel';
import { TelemetryHistoryPanel } from './TelemetryHistoryPanel';
import { rememberDeviceFocus } from './RegistryPages';
import { deniedDeviceAccess, reportingStatus, roleLabels } from './registry';
import { dashboardTimeFormatter } from '../dashboard/DashboardPanels';
import { monitoringTimeZone, numberValue, validTimestamp } from '../dashboard/dashboardModel';
import type { NodeRole } from '../../types';
import './device-details.css';

type DeviceAction = '' | 'release' | 'transfer' | 'archive';
type Impact = { assignment_ids: number[]; custody_ids: number[] };

const actionTitles: Record<Exclude<DeviceAction, ''>, string> = {
  release: 'Return device',
  transfer: 'Transfer site',
  archive: 'Archive device',
};

function RoleIcon({ role }: { role: NodeRole }) {
  switch (role) {
    case 'WEARABLE':
      return <Watch size={22} aria-hidden="true" />;
    case 'ANCHOR':
      return <Radio size={22} aria-hidden="true" />;
    case 'GATEWAY':
      return <Server size={22} aria-hidden="true" />;
    default:
      return <Cpu size={22} aria-hidden="true" />;
  }
}

function batteryPercent(volts: number): number {
  const minV = 2.8;
  const maxV = 4.2;
  return Math.min(100, Math.max(0, Math.round(((volts - minV) / (maxV - minV)) * 100)));
}

function batteryTone(pct: number): string {
  if (pct < 20) return 'is-danger';
  if (pct < 40) return 'is-warning';
  return 'is-healthy';
}

export function DeviceDetailsPage() {
  const { id = '' } = useParams();
  const { selectedSiteId } = usePlatform();
  return <DeviceDetailsContent key={`${id}:${selectedSiteId}`} id={id} />;
}

function DeviceDetailsContent({ id }: { id: string }) {
  const { selectedSiteId, selectedSite, sites, setSelectedSiteId, can, scopeUnverified } = usePlatform();
  const location = useLocation();
  const navigate = useNavigate();
  const client = useQueryClient();
  const timeZone = monitoringTimeZone(selectedSite?.timezone);
  const format = dashboardTimeFormatter(timeZone);

  const origin = location.state as { registrySearch?: string; registrySite?: number; registryKey?: string } | null;
  const fromRegistry = origin?.registrySite === selectedSiteId && Boolean(origin?.registryKey);
  const backLink = (
    <Link
      className="cp-dd-back-link"
      to={fromRegistry ? `/devices?${origin?.registrySearch ?? ''}` : '/devices'}
      onClick={event => {
        if (
          !fromRegistry ||
          !origin?.registryKey ||
          event.button !== 0 ||
          event.metaKey ||
          event.ctrlKey ||
          event.shiftKey ||
          event.altKey
        ) {
          return;
        }
        event.preventDefault();
        rememberDeviceFocus(origin.registryKey, selectedSiteId, id);
        navigate(-1);
      }}
    >
      <ArrowLeft size={15} aria-hidden="true" />
      Back to devices
    </Link>
  );

  const record = useQuery({
    queryKey: ['entity', 'devices', id, selectedSiteId],
    queryFn: ({ signal }) => platformApi.deviceDetail(id, signal),
    enabled: Boolean(selectedSiteId && id),
  });

  const [action, setAction] = useState<DeviceAction>('');
  const [target, setTarget] = useState('');
  const [reason, setReason] = useState('');
  const [impact, setImpact] = useState<Impact>();
  const [feedback, setFeedback] = useState<{ text: string; isError?: boolean } | null>(null);
  const [uncertainInput, setUncertainInput] = useState<Record<string, unknown>>();

  const mutation = useMutation({
    mutationFn: (input: Record<string, unknown>) => platformApi.entityAction('devices', id, input),
    onSuccess: async () => {
      setAction('');
      setUncertainInput(undefined);
      setFeedback({ text: 'Change saved.' });
      await Promise.all(
        ['entity', 'personnel', 'assets', 'devices', 'dashboard', 'digital-twin', 'twin', 'audit', 'eligible-devices'].map(
          key => client.invalidateQueries({ queryKey: [key] }),
        ),
      );
    },
    onError: async (error: Error, input) => {
      const rejected = error instanceof ApiError && error.status >= 400 && error.status < 500;
      setUncertainInput(rejected ? undefined : input);
      setFeedback({
        text: rejected
          ? `Change rejected: ${error.message}`
          : 'Outcome could not be confirmed. Refreshing the record. A retry will use the same operation ID.',
        isError: true,
      });
      await record.refetch();
    },
  });

  if (record.isLoading) {
    return <LoadingState label="Loading device details…" />;
  }

  const device = record.data;
  if (!device || (record.isError && deniedDeviceAccess(record.error))) {
    return (
      <div className="infra-workspace cp-dd-workspace">
        <div className="cp-dd-topbar">{backLink}</div>
        <ErrorState
          message="Record could not be loaded or is outside your access."
          retry={selectedSiteId ? () => void record.refetch() : undefined}
        />
      </div>
    );
  }

  if (device.site !== selectedSiteId) {
    const accessibleSite = sites.find(site => site.id === device.site);
    return (
      <div className="infra-workspace cp-dd-workspace">
        <div className="cp-dd-topbar">{backLink}</div>
        {accessibleSite ? (
          <section className="panel cp-panel cp-dd-cross-site">
            <h1>Record belongs to another site</h1>
            <p className="page-description">
              Device <span className="cp-dd-mono">{device.node_id}</span> is registered at {accessibleSite.name}. Switch
              sites to inspect its live telemetry and history.
            </p>
            <button type="button" className="button primary" onClick={() => setSelectedSiteId(accessibleSite.id)}>
              Switch to {accessibleSite.name}
            </button>
          </section>
        ) : (
          <ErrorState message="Record could not be loaded or is outside your access." />
        )}
      </div>
    );
  }

  const assignments = device.current_assignments ?? [];
  const alerts = device.device_alerts ?? [];
  const unresolvedAlerts = alerts.filter(item => item.status !== 'RESOLVED');
  const hasCriticalAlert = unresolvedAlerts.some(item => item.severity === 'CRITICAL');
  const hasReport = validTimestamp(device.last_seen_ts) && device.last_seen_ts <= record.dataUpdatedAt;
  const status = reportingStatus(device, record.dataUpdatedAt);
  const sensorHealthEntries = Object.entries(device.sensor_health ?? {});

  const permitted =
    can('manage_devices') &&
    !device.archived &&
    !scopeUnverified &&
    !record.isError &&
    Boolean(device.capabilities?.includes('manage_devices'));

  const batteryKnown = hasReport && numberValue(device.battery_v) && device.battery_v > 0;
  const batteryPct = batteryKnown ? batteryPercent(device.battery_v!) : null;
  const heapKnown = hasReport && Number.isFinite(device.free_heap) && device.free_heap > 0;
  const commissioningLabel = device.archived
    ? 'Archived'
    : device.commissioned === true
      ? 'Commissioned'
      : device.commissioned === false
        ? 'Not commissioned'
        : 'Pending review';

  const open = (next: Exclude<DeviceAction, ''>) => {
    setAction(next);
    setTarget('');
    setReason('');
    setImpact(undefined);
    setFeedback(null);
    setUncertainInput(undefined);
    mutation.reset();
  };

  const submit = () => {
    if (!permitted || !action || mutation.isPending || record.isFetching) return;
    if (uncertainInput) {
      mutation.mutate(uncertainInput);
      return;
    }
    const input: Record<string, unknown> = {
      action,
      operation_id: crypto.randomUUID(),
      expected_version: device.version,
      reason,
    };
    if (action === 'release') input.relationship_id = assignments[0]?.id;
    if (action === 'transfer') {
      input.destination_site = Number(target);
      input.confirmed_relationships = impact;
    }
    if (action === 'archive') {
      input.confirmed_relationships = {
        assignment_ids: assignments.map(item => item.id),
        custody_ids: [],
      };
    }
    mutation.mutate(input);
  };

  return (
    <div className="infra-workspace infra-device-detail cp-dd-workspace">
      <div className="cp-dd-topbar">
        {backLink}
        <span className="cp-dd-context-chip">
          {selectedSite?.name ?? 'Selected site'} · {timeZone}
        </span>
      </div>

      <section className={`panel cp-panel cp-dd-hero is-${status}`} aria-label="Device overview">
        <div className="cp-dd-hero-inner">
          <div className="cp-dd-hero-identity">
            <div className="cp-dd-role-emblem">
              <RoleIcon role={device.role} />
            </div>
            <div className="cp-dd-hero-title-block">
              <p className="cp-dd-eyebrow">Hardware Node Telemetry</p>
              <h1 className="cp-dd-hero-title">{device.node_id}</h1>
              <div className="cp-dd-meta-row">
                <StatusBadge variant="neutral" size="sm">
                  {roleLabels[device.role] ?? device.role}
                </StatusBadge>
                <StatusBadge
                  variant={device.archived ? 'neutral' : device.commissioned ? 'confirmed' : 'stale'}
                  size="sm"
                >
                  {commissioningLabel}
                </StatusBadge>
                {hasReport && device.is_simulated && (
                  <StatusBadge variant="warning" size="sm">
                    Simulated
                  </StatusBadge>
                )}
                {device.hardware_id && (
                  <span className="cp-dd-meta-chip">
                    HW <strong className="cp-dd-mono">{device.hardware_id}</strong>
                  </span>
                )}
                <span className="cp-dd-meta-chip">
                  Record <strong>v{device.version}</strong>
                </span>
                {hasReport && (
                  <span className="cp-dd-meta-chip">
                    Seq <strong>#{device.last_seq}</strong>
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="cp-dd-hero-actions">
            {record.dataUpdatedAt > 0 && (
              <span className="cp-refresh-pill muted">Fetched {format(record.dataUpdatedAt)}</span>
            )}
            <button
              type="button"
              className="button secondary cp-btn-compact"
              disabled={record.isFetching}
              onClick={() => void record.refetch()}
            >
              <RefreshCw size={14} className={record.isFetching ? 'spin' : undefined} aria-hidden="true" />
              {record.isFetching ? 'Refreshing…' : 'Refresh device'}
            </button>
          </div>
        </div>
      </section>

      {record.isError && (
        <p className="infra-notice cp-notice-warning" role="alert">
          Refresh failed. Showing previously loaded device details.
        </p>
      )}
      {feedback && (
        <p className={`cp-dd-feedback${feedback.isError ? ' is-error' : ''}`} role="status">
          {feedback.isError ? (
            <AlertTriangle size={16} aria-hidden="true" />
          ) : (
            <CheckCircle2 size={16} aria-hidden="true" />
          )}
          <span>{feedback.text}</span>
        </p>
      )}

      <div className="cp-dd-kpi-strip" role="region" aria-label="Device telemetry summary">
        <article className="cp-dd-kpi-card">
          <div className="cp-dd-kpi-head">
            <span>Power &amp; memory</span>
            <BatteryCharging size={15} aria-hidden="true" />
          </div>
          <div className="cp-dd-kpi-value-row">
            <strong className="cp-dd-kpi-value">{batteryKnown ? `${device.battery_v!.toFixed(2)} V` : '—'}</strong>
            {batteryPct !== null && <span className="cp-dd-kpi-sub">{batteryPct}% est.</span>}
          </div>
          {batteryPct !== null && (
            <div className="cp-dd-meter" aria-hidden="true">
              <div className={`cp-dd-meter-fill ${batteryTone(batteryPct)}`} style={{ width: `${batteryPct}%` }} />
            </div>
          )}
          <p className="cp-dd-kpi-sub">
            {heapKnown ? `Free heap ${Math.round(device.free_heap / 1024)} KiB` : 'Free heap unavailable'}
          </p>
        </article>

        <article className="cp-dd-kpi-card">
          <div className="cp-dd-kpi-head">
            <span>Environment snapshot</span>
            <Thermometer size={15} aria-hidden="true" />
          </div>
          <div className="cp-dd-env-grid">
            <div className="cp-dd-env-slot">
              <span>CO</span>
              <strong>{hasReport && numberValue(device.latest_co) ? `${device.latest_co.toFixed(1)} ppm` : '—'}</strong>
            </div>
            <div className="cp-dd-env-slot">
              <span>Temp</span>
              <strong>
                {hasReport && numberValue(device.latest_temp) ? `${device.latest_temp.toFixed(1)} °C` : '—'}
              </strong>
            </div>
            <div className="cp-dd-env-slot">
              <span>RH</span>
              <strong>{hasReport && numberValue(device.latest_hum) ? `${device.latest_hum.toFixed(0)} %` : '—'}</strong>
            </div>
            {hasReport && numberValue(device.latest_pressure) && (
              <div className="cp-dd-env-slot">
                <span>Pressure</span>
                <strong className="tabular-nums">{`${Math.round(device.latest_pressure).toLocaleString()} Pa`}</strong>
              </div>
            )}
            {hasReport && numberValue(device.latest_gas_resistance) && (
              <div className="cp-dd-env-slot">
                <span>Gas res.</span>
                <strong className="tabular-nums">{`${Math.round(device.latest_gas_resistance).toLocaleString()} Ω`}</strong>
              </div>
            )}
          </div>
          <p className="cp-dd-kpi-sub">Latest stored sensor readings</p>
        </article>

        <article className="cp-dd-kpi-card">
          <div className="cp-dd-kpi-head">
            <span>Firmware &amp; boot</span>
            <Cpu size={15} aria-hidden="true" />
          </div>
          <strong className="cp-dd-kpi-value cp-dd-mono">
            {device.diagnostics ? `Reset #${device.diagnostics.reset_reason}` : hasReport ? `Seq #${device.last_seq}` : '—'}
          </strong>
          <p className="cp-dd-kpi-sub">
            {device.diagnostics
              ? `Max gap ${device.diagnostics.sample_max_gap_ms} ms · ${device.diagnostics.sample_missed} missed`
              : 'No firmware boot snapshot reported'}
          </p>
        </article>

        <article
          className={`cp-dd-kpi-card${
            hasCriticalAlert ? ' is-danger' : unresolvedAlerts.length > 0 ? ' is-warning' : ''
          }`}
        >
          <div className="cp-dd-kpi-head">
            <span>Incidents &amp; links</span>
            <AlertTriangle size={15} aria-hidden="true" />
          </div>
          <div className="cp-dd-kpi-value-row">
            <strong className="cp-dd-kpi-value">
              {unresolvedAlerts.length > 0 ? `${unresolvedAlerts.length} open` : `${alerts.length} total`}
            </strong>
            <span className="cp-dd-kpi-sub">
              {assignments.length} {assignments.length === 1 ? 'assignment' : 'assignments'}
            </span>
          </div>
          <p className="cp-dd-kpi-sub">
            {unresolvedAlerts.length > 0
              ? 'Active alerts require operator review'
              : 'No unresolved device incidents'}
          </p>
        </article>
      </div>

      <div className="cp-dd-layout">
        <div className="cp-dd-main-col">
          <DeviceSummary device={device} fetchedAt={record.dataUpdatedAt} timeZone={timeZone} />
          <TelemetryHistoryPanel nodeId={device.node_id} siteId={selectedSiteId!} timeZone={timeZone} />
          <DeviceHistory device={device} timeZone={timeZone} showAudit={can('view_audit')} />
        </div>

        <aside className="cp-dd-side-col" aria-label="Device relationships and controls">
          <SensorCapabilitiesPanel device={device} siteId={selectedSiteId!} hasReport={hasReport} />
          <section className="panel cp-panel" aria-labelledby="device-assignments-heading">
            <div className="cp-dd-panel-head">
              <div className="cp-dd-panel-head-title">
                <Link2 size={16} aria-hidden="true" />
                <h2 id="device-assignments-heading">Current assignments</h2>
              </div>
            </div>
            <div className="cp-dd-side-body">
              {assignments.length ? (
                <ul className="cp-dd-assignment-list">
                  {assignments.map(item => (
                    <li key={item.id} className="cp-dd-assignment-card">
                      <div className="cp-dd-assignment-links">
                        {Boolean(item.personnel_id) && (
                          <Link className="cp-dd-entity-link" to={`/personnel/${item.personnel_id}`}>
                            <User size={14} aria-hidden="true" />
                            Personnel #{item.personnel_id}
                          </Link>
                        )}
                        {Boolean(item.asset_id) && (
                          <Link className="cp-dd-entity-link" to={`/assets/${item.asset_id}`}>
                            <Package size={14} aria-hidden="true" />
                            Asset #{item.asset_id}
                          </Link>
                        )}
                      </div>
                      <p className="cp-dd-assignment-time">Started {format(Date.parse(item.started_at))}</p>
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="cp-dd-empty-inline">
                  <Link2 size={15} aria-hidden="true" />
                  <span>No active device assignment.</span>
                </div>
              )}

              {permitted && (
                <div className="cp-dd-actions-section">
                  <p className="cp-dd-actions-label">Lifecycle actions</p>
                  <div className="cp-dd-actions-grid">
                    {assignments.length > 0 && (
                      <button type="button" className="button secondary" onClick={() => open('release')}>
                        Return device
                      </button>
                    )}
                    <button type="button" className="button secondary" onClick={() => open('transfer')}>
                      Transfer site
                    </button>
                    <button type="button" className="button danger" onClick={() => open('archive')}>
                      Archive
                    </button>
                  </div>
                </div>
              )}
            </div>
          </section>

          {sensorHealthEntries.length > 0 && (
            <section className="panel cp-panel" aria-labelledby="device-sensor-health-heading">
              <div className="cp-dd-panel-head">
                <div className="cp-dd-panel-head-title">
                  <ShieldAlert size={16} aria-hidden="true" />
                  <h2 id="device-sensor-health-heading">Sensor subsystems</h2>
                </div>
              </div>
              <div className="cp-dd-side-body">
                <ul className="cp-dd-sensor-list">
                  {sensorHealthEntries.map(([sensor, ok]) => (
                    <li key={sensor} className="cp-dd-sensor-row">
                      <span>{sensor.replace(/_/g, ' ')}</span>
                      <StatusBadge
                        variant={ok ? 'online' : 'offline'}
                        size="sm"
                        icon={ok ? <CheckCircle2 size={12} /> : <XCircle size={12} />}
                      >
                        {ok ? 'Healthy' : 'Fault'}
                      </StatusBadge>
                    </li>
                  ))}
                </ul>
              </div>
            </section>
          )}
        </aside>
      </div>

      <Modal
        isOpen={Boolean(action && permitted)}
        onClose={() => !mutation.isPending && setAction('')}
        title={action ? `${actionTitles[action]} · ${device.node_id}` : ''}
      >
        <form
          className="cp-dd-modal-form"
          onSubmit={event => {
            event.preventDefault();
            submit();
          }}
        >
          <fieldset disabled={mutation.isPending || Boolean(uncertainInput)} className="cp-dd-modal-fieldset">
            {action === 'transfer' && (
              <>
                <label className="cp-dd-modal-field">
                  Destination
                  <select
                    required
                    value={target}
                    onChange={event => {
                      setTarget(event.target.value);
                      setImpact(undefined);
                    }}
                  >
                    <option value="">Select a site</option>
                    {sites
                      .filter(site => site.id !== selectedSiteId && site.organisation === device.organisation)
                      .map(site => (
                        <option key={site.id} value={site.id}>
                          {site.name}
                        </option>
                      ))}
                  </select>
                </label>
                <button
                  type="button"
                  className="button secondary"
                  disabled={!target}
                  onClick={() =>
                    void platformApi
                      .transferPreview('devices', id, Number(target))
                      .then(setImpact)
                      .catch(err => setFeedback({ text: err.message, isError: true }))
                  }
                >
                  Preview affected relationships
                </button>
                {impact && (
                  <p className="cp-dd-callout">
                    Will close assignments: {impact.assignment_ids.join(', ') || 'none'}; custody:{' '}
                    {impact.custody_ids.join(', ') || 'none'}.
                  </p>
                )}
              </>
            )}

            {action === 'archive' && (
              <p className="cp-dd-callout is-danger">
                This archives the record and closes its {assignments.length} device assignments. History is preserved.
              </p>
            )}

            <label className="cp-dd-modal-field">
              Reason
              <textarea
                value={reason}
                required={['release', 'transfer', 'archive'].includes(action)}
                onChange={event => setReason(event.target.value)}
              />
            </label>
          </fieldset>

          {mutation.error && (
            <p className="cp-dd-callout is-danger" role="alert">
              {mutation.error.message}
            </p>
          )}

          <div className="cp-dd-modal-actions">
            <button type="button" className="button secondary" disabled={mutation.isPending} onClick={() => setAction('')}>
              Cancel
            </button>
            <button
              type="submit"
              className={action === 'archive' ? 'button danger' : 'button primary'}
              disabled={mutation.isPending || record.isFetching || (action === 'transfer' && !impact)}
            >
              {mutation.isPending ? 'Saving…' : uncertainInput ? 'Retry same operation' : 'Confirm'}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
