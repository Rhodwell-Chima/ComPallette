import { useQuery } from '@tanstack/react-query';
import {
  Activity,
  AlertTriangle,
  ChevronDown,
  Cpu,
  History,
  Link2,
  MapPin,
  Radio,
  ShieldCheck,
  Thermometer,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import { StatusBadge, type StatusBadgeVariant } from '../../platform/StatusBadge';
import { LocationLabel } from '../../platform/ui';
import { platformApi } from '../../services/api';
import type { DeviceDetail, FirmwareDiagnostics } from '../../types';
import { dashboardTimeFormatter } from '../dashboard/DashboardPanels';
import { numberValue, validTimestamp } from '../dashboard/dashboardModel';
import { ReportingLabel } from './RegistryPages';
import { reportingStatus, roleLabels } from './registry';
import {
  ageLabel,
  currentLocation,
  locationObservation,
  ObservationText,
  observationTimestamp,
  projectionIsCurrent,
} from '../../utils/observation';
import './device-details.css';

function isValidUint32(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 4_294_967_295;
}

function queueNumber(value: unknown): string {
  return isValidUint32(value) ? String(value) : 'Unavailable';
}

function ratioPercent(used: unknown, total: unknown): number | null {
  if (!isValidUint32(used) || !isValidUint32(total) || total <= 0) return null;
  return Math.min(100, Math.max(0, Math.round((used / total) * 100)));
}

function meterTone(pct: number): string {
  if (pct >= 85) return 'is-danger';
  if (pct >= 65) return 'is-warning';
  return 'is-healthy';
}

function alertTone(severity: string): StatusBadgeVariant {
  if (severity === 'CRITICAL') return 'critical';
  if (severity === 'WARNING') return 'warning';
  return 'neutral';
}

function QueueEvidence({ diagnostics }: { diagnostics?: FirmwareDiagnostics | null }) {
  const queue = diagnostics?.queue;
  if (!queue) {
    return (
      <div>
        <dt>Queue diagnostics</dt>
        <dd>
          Not reported
          <small>Loss history unavailable.</small>
        </dd>
      </div>
    );
  }

  const scoped = diagnostics.scope === 'SINCE_BOOT' && /^[0-9a-f]{32}$/.test(diagnostics.boot_nonce);
  const counter = (value: unknown) => (scoped ? queueNumber(value) : 'Unavailable');
  const state =
    queue.storage_full === true
      ? 'Full in last report'
      : queue.storage_degraded === true
        ? 'Degraded in last report'
        : queue.storage_full === false && queue.storage_degraded === false
          ? 'No failure reported'
          : 'Unavailable';

  const storageAccent =
    queue.storage_full === true
      ? 'is-danger'
      : queue.storage_degraded === true
        ? 'is-warning'
        : queue.storage_full === false && queue.storage_degraded === false
          ? 'is-healthy'
          : undefined;

  const priorityPct = ratioPercent(queue.priority_count, queue.priority_capacity);
  const fsPct = ratioPercent(queue.fs_used_bytes, queue.fs_total_bytes);

  return (
    <>
      <div className={storageAccent}>
        <dt>Safety-event storage</dt>
        <dd>
          {state}
          <small>Stored queue snapshot · As of last report</small>
        </dd>
      </div>
      <div>
        <dt>Retained priority events</dt>
        <dd>
          {queueNumber(queue.priority_count)} of {queueNumber(queue.priority_capacity)} slots
          {priorityPct !== null && (
            <div className="cp-dd-meter" aria-hidden="true">
              <div className={`cp-dd-meter-fill ${meterTone(priorityPct)}`} style={{ width: `${priorityPct}%` }} />
            </div>
          )}
          <small>{queueNumber(queue.priority_bytes)} event-record bytes</small>
        </dd>
      </div>
      <div>
        <dt>Filesystem allocation</dt>
        <dd>
          {queueNumber(queue.fs_used_bytes)} bytes used / {queueNumber(queue.fs_total_bytes)} bytes total
          {fsPct !== null && (
            <div className="cp-dd-meter" aria-hidden="true">
              <div className={`cp-dd-meter-fill ${meterTone(fsPct)}`} style={{ width: `${fsPct}%` }} />
            </div>
          )}
          <small>Includes filesystem overhead and other stored files.</small>
        </dd>
      </div>
      <div>
        <dt>Storage recovery diagnostics</dt>
        <dd>
          {queueNumber(queue.temporary_count)} temporary · {queueNumber(queue.corrupt_count)} corruption detections ·{' '}
          {queueNumber(queue.foreign_count)} other-installation
          <small>May include older-boot files; the same file can be detected more than once.</small>
        </dd>
      </div>
      <div>
        <dt>Queue counter scope</dt>
        <dd>
          {scoped ? 'Since this boot' : 'Unavailable'}
          {scoped && <small className="cp-dd-mono">Boot {diagnostics.boot_nonce}</small>}
          <small>Earlier boot loss history is unavailable.</small>
        </dd>
      </div>
      <div>
        <dt>Routine traffic counters</dt>
        <dd>
          {counter(queue.routine_coalesced)} coalesced · {counter(queue.routine_discarded)} discarded ·{' '}
          {counter(queue.routine_rejected)} rejected
          <small>Since this boot in the stored report.</small>
        </dd>
      </div>
      <div>
        <dt>Routine rejection reasons</dt>
        <dd>
          {counter(queue.routine_memory_rejected)} memory budget · {counter(queue.routine_capacity_rejected)} entry
          capacity · {counter(queue.routine_invalid)} invalid
          <small>Since this boot; reasons describe rejected admissions.</small>
        </dd>
      </div>
      <div>
        <dt>Other admission rejections</dt>
        <dd>
          {counter(queue.control_rejected)} control · {counter(queue.priority_rejected)} priority
          <small>Since this boot; a rejected admission is not retained-event eviction.</small>
        </dd>
      </div>
    </>
  );
}

export function DeviceSummary({
  device,
  fetchedAt,
  timeZone,
}: {
  device: DeviceDetail;
  fetchedAt: number;
  timeZone: string;
}) {
  const format = dashboardTimeFormatter(timeZone);
  const configuredZone = device.installation_zone;
  const zones = useQuery({
    queryKey: ['zones', device.site],
    enabled: Boolean(configuredZone && device.site),
    queryFn: () => platformApi.zones(device.site!),
  });
  const zone = zones.data?.zones.find(item => item.id === configuredZone);
  const hasReport = validTimestamp(device.last_seen_ts) && device.last_seen_ts <= fetchedAt;
  const commissioning = device.archived
    ? 'Archived'
    : device.commissioned === true
      ? 'Commissioned'
      : device.commissioned === false
        ? 'Not commissioned'
        : 'Unknown';

  const status = reportingStatus(device, fetchedAt);
  const statusAccent =
    status === 'online'
      ? 'is-healthy'
      : status === 'offline'
        ? 'is-danger'
        : status === 'stale' || status === 'unknown'
          ? 'is-warning'
          : undefined;

  const batteryKnown = hasReport && numberValue(device.battery_v) && device.battery_v > 0;
  const batteryCurrent = projectionIsCurrent(
    device.battery_is_current,
    device.battery_observed_at_ms,
    device.battery_observation_age_ms,
  );
  const sensorOk = hasReport && device.sensor_ok === true;
  const sensorCurrent = projectionIsCurrent(
    device.telemetry_is_current,
    device.telemetry_observed_at_ms,
    device.telemetry_observation_age_ms,
  );

  return (
    <section className="panel cp-panel infra-evidence cp-dd-reporting" aria-labelledby="device-reporting-heading">
      <div className="cp-dd-panel-head">
        <div className="cp-dd-panel-head-title">
          <Activity size={16} aria-hidden="true" />
          <h2 id="device-reporting-heading">Device reporting</h2>
        </div>
        <p className="cp-dd-panel-sub">Verified communication, commissioning, and stored firmware diagnostics</p>
      </div>

      <div className="cp-dd-reporting-body">
        <div className="cp-dd-top-groups">
          <div className="infra-evidence-group cp-dd-group">
            <h3>
              <Radio size={14} aria-hidden="true" />
              Communication
            </h3>
            <dl className="infra-device-facts cp-dd-facts">
              <div className={statusAccent}>
                <dt>Reporting status</dt>
                <dd>
                  <ReportingLabel state={status} />
                </dd>
              </div>
              <div>
                <dt>Last report received</dt>
                <dd>
                  {hasReport ? (
                    <time dateTime={new Date(device.last_seen_ts).toISOString()}>{format(device.last_seen_ts)}</time>
                  ) : (
                    'Unavailable'
                  )}
                </dd>
              </div>
              <div>
                <dt>Communication observation</dt>
                <dd>
                  {observationTimestamp(device.communication_observed_at_ms)
                    ? format(device.communication_observed_at_ms)
                    : 'Capture time unknown'}
                  <small>{ageLabel(device.communication_observation_age_ms)} · As of last refresh</small>
                </dd>
              </div>
              {hasReport && device.is_simulated && (
                <div className="is-warning">
                  <dt>Report source</dt>
                  <dd>Simulated</dd>
                </div>
              )}
            </dl>
          </div>

          <div className="infra-evidence-group cp-dd-group">
            <h3>
              <MapPin size={14} aria-hidden="true" />
              Commissioning and location
            </h3>
            <dl className="infra-device-facts cp-dd-facts">
              <div>
                <dt>Role</dt>
                <dd>{roleLabels[device.role] ?? 'Unknown'}</dd>
              </div>
              <div>
                <dt>Commissioning</dt>
                <dd>{commissioning}</dd>
              </div>
              <div>
                <dt>Installation zone</dt>
                <dd>
                  {zone
                    ? `${zone.name} (${zone.code})`
                    : configuredZone
                      ? `Zone #${configuredZone}${zones.isError ? ' · Name unavailable' : ''}`
                      : 'Unassigned'}
                </dd>
              </div>
              <div>
                <dt>Recorded zone</dt>
                <dd>
                  <LocationLabel
                    evidence={device.location_evidence ?? 'UNKNOWN'}
                    zone={device.zone_name || device.current_zone}
                    isCurrent={currentLocation(device)}
                  />
                  <small>
                    {observationTimestamp(locationObservation(device).captured_at_ms)
                      ? `Captured ${format(locationObservation(device).captured_at_ms)}`
                      : 'Capture time unknown'}
                  </small>
                  <small>{ageLabel(device.location_observation_age_ms)} · As of last refresh</small>
                </dd>
              </div>
            </dl>
          </div>
        </div>

        <div className="infra-evidence-group cp-dd-group cp-dd-group--full">
          <h3>
            <Cpu size={14} aria-hidden="true" />
            Stored diagnostics
          </h3>
          <dl className="infra-device-facts cp-dd-facts">
            <div className={batteryKnown && batteryCurrent ? 'is-healthy' : undefined}>
              <dt>Stored battery voltage</dt>
              <dd>
                {batteryKnown ? `${device.battery_v!.toFixed(2)} V` : 'Not reported'}
                <small>
                  {batteryCurrent ? 'Current battery observation' : 'Historical battery observation'} ·{' '}
                  {ageLabel(device.battery_observation_age_ms)} · As of last refresh
                </small>
              </dd>
            </div>
            <div className={sensorOk && sensorCurrent ? 'is-healthy' : undefined}>
              <dt>Stored sensor flag</dt>
              <dd>
                {sensorOk ? 'OK in stored report' : 'Unconfirmed'}
                <small>
                  {sensorCurrent ? 'Current sensor observation' : 'Historical sensor observation'} ·{' '}
                  {ageLabel(device.telemetry_observation_age_ms)} · As of last refresh
                </small>
              </dd>
            </div>
            {device.diagnostics && (
              <>
                <div>
                  <dt>Stored boot diagnostics</dt>
                  <dd>
                    Reset reason {device.diagnostics.reset_reason}
                    <small className="cp-dd-mono">Boot {device.diagnostics.boot_nonce}</small>
                    <small>
                      {validTimestamp(device.diagnostics.received_at_ms)
                        ? `Received ${format(device.diagnostics.received_at_ms)}`
                        : 'Receipt time unavailable'}
                    </small>
                  </dd>
                </div>
                <div
                  className={
                    device.diagnostics.watchdog_registered && device.diagnostics.watchdog_error === 0
                      ? 'is-healthy'
                      : 'is-warning'
                  }
                >
                  <dt>Sensor task watchdog</dt>
                  <dd>
                    {device.diagnostics.watchdog_registered && device.diagnostics.watchdog_error === 0
                      ? 'Registered in last report'
                      : 'Degraded in last report'}
                    <small>{device.diagnostics.watchdog_failures} API failures since this boot</small>
                  </dd>
                </div>
                <div className={device.diagnostics.sample_missed > 0 ? 'is-warning' : undefined}>
                  <dt>Sampling gaps since this boot</dt>
                  <dd>
                    Maximum {device.diagnostics.sample_max_gap_ms} ms
                    <small>
                      {device.diagnostics.sample_missed} missed deadlines · {device.diagnostics.event_overflows}{' '}
                      notification overflows
                    </small>
                  </dd>
                </div>
                <div className={device.diagnostics.persistence_degraded ? 'is-warning' : 'is-healthy'}>
                  <dt>Local alarm state storage</dt>
                  <dd>
                    {device.diagnostics.persistence_degraded
                      ? 'Degraded in last report'
                      : 'No failure reported for this boot'}
                  </dd>
                </div>
              </>
            )}
            <QueueEvidence diagnostics={device.diagnostics} />
          </dl>
        </div>
      </div>
    </section>
  );
}

export function DeviceHistory({
  device,
  timeZone,
  showAudit,
}: {
  device: DeviceDetail;
  timeZone: string;
  showAudit: boolean;
}) {
  const format = dashboardTimeFormatter(timeZone);
  const evidence = (device.location_observations ?? []).filter(item => item.site_id === device.site);
  const lists = [
    {
      label: 'Assignment history',
      icon: <Link2 size={15} aria-hidden="true" />,
      entries: (device.assignment_history ?? []).map(item => ({
        id: item.id,
        content: (
          <>
            {item.personnel_id ? `Personnel #${item.personnel_id}` : item.asset_id ? `Asset #${item.asset_id}` : 'Assignment'}
            {' · '}
            {format(Date.parse(item.started_at))} → {item.ended_at ? format(Date.parse(item.ended_at)) : 'Current'}
          </>
        ),
      })),
    },
    {
      label: 'Device incidents',
      icon: <AlertTriangle size={15} aria-hidden="true" />,
      entries: (device.device_alerts ?? []).map(item => ({
        id: item.id,
        content: (
          <>
            <Link to={`/alerts?alert=${item.id}&review=1`}>{item.alert_code}</Link>
            {' · '}
            <StatusBadge variant={alertTone(item.severity)} size="sm">
              {item.status.replace(/_/g, ' ')}
            </StatusBadge>
            {' · '}
            {format(item.created_at)}
          </>
        ),
      })),
    },
    {
      label: 'Recent measurements',
      icon: <Thermometer size={15} aria-hidden="true" />,
      entries: (device.measurements ?? []).map(item => ({
        id: item.id,
        content: (
          <>
            {item.measurement_key} · {numberValue(item.value) ? `${item.value} ${item.unit}` : 'Not reported'} · Received{' '}
            {format(item.received_at)} · <ObservationText observation={item} formatTime={format} />
          </>
        ),
      })),
    },
    {
      label: 'Location evidence',
      icon: <MapPin size={15} aria-hidden="true" />,
      entries: evidence.map(item => ({
        id: item.id,
        content: (
          <>
            {item.reported_zone || 'Unassigned'} · {item.source} · {item.quality}
            {' · '}Received {format(item.received_at)}
            {' · '}
            <ObservationText observation={item} maximumAge={45_000} formatTime={format} />
          </>
        ),
      })),
    },
  ];

  if (showAudit) {
    lists.push({
      label: 'Audit history',
      icon: <ShieldCheck size={15} aria-hidden="true" />,
      entries: (device.audit ?? []).map(item => ({
        id: item.id,
        content: (
          <>
            {item.action} · {item.actor} · {format(item.timestamp)}
          </>
        ),
      })),
    });
  }

  return (
    <section className="panel cp-panel infra-evidence cp-dd-history" aria-labelledby="device-history-heading">
      <div className="cp-dd-panel-head">
        <div className="cp-dd-panel-head-title">
          <History size={16} aria-hidden="true" />
          <h2 id="device-history-heading">Device history</h2>
        </div>
        <p className="cp-dd-panel-sub">Assignments, safety incidents, measurements, and location observations</p>
      </div>

      <div className="cp-dd-history-body">
        {lists.map(({ label, icon, entries }) => (
          <details
            className="infra-history cp-dd-accordion"
            key={label}
            open={label === 'Device incidents' || undefined}
          >
            <summary>
              <span className="cp-dd-summary-left">
                {icon}
                <span>{label}</span>
              </span>
              <span className="cp-dd-summary-right">
                <span className="cp-dd-count-pill">({entries.length})</span>
                <ChevronDown size={15} className="cp-dd-chevron" aria-hidden="true" />
              </span>
            </summary>
            <div className="cp-dd-accordion-panel">
              {label === 'Device incidents' && entries.length > 0 && (
                <p className="muted cp-dd-accordion-note">These incidents are associated with this device.</p>
              )}
              {entries.length ? (
                <ul className="cp-dd-timeline-list">
                  {entries.map(item => (
                    <li key={item.id} className="cp-dd-timeline-row">
                      {item.content}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="muted cp-dd-accordion-note">No records returned.</p>
              )}
            </div>
          </details>
        ))}
      </div>
    </section>
  );
}
