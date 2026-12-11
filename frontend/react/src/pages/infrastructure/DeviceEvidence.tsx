import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { LocationLabel } from '../../platform/ui';
import { platformApi } from '../../services/api';
import type { DeviceDetail, FirmwareDiagnostics } from '../../types';
import { dashboardTimeFormatter } from '../dashboard/DashboardPanels';
import { numberValue, validTimestamp } from '../dashboard/dashboardModel';
import { ReportingLabel } from './RegistryPages';
import { reportingStatus, roleLabels } from './registry';
import { ageLabel, currentLocation, locationObservation, ObservationText, observationTimestamp, projectionIsCurrent } from '../../utils/observation';

function queueNumber(value: unknown): string {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 4_294_967_295
    ? String(value) : 'Unavailable';
}

function QueueEvidence({ diagnostics }: { diagnostics?: FirmwareDiagnostics | null }) {
  const queue = diagnostics?.queue;
  if (!queue) return <div><dt>Queue diagnostics</dt><dd>Not reported
    <small>Loss history unavailable.</small></dd></div>;
  const scoped = diagnostics.scope === 'SINCE_BOOT' && /^[0-9a-f]{32}$/.test(diagnostics.boot_nonce);
  const counter = (value: unknown) => scoped ? queueNumber(value) : 'Unavailable';
  const state = queue.storage_full === true ? 'Full in last report'
    : queue.storage_degraded === true ? 'Degraded in last report'
    : queue.storage_full === false && queue.storage_degraded === false ? 'No failure reported' : 'Unavailable';
  return <>
    <div><dt>Safety-event storage</dt><dd>{state}
      <small>Stored queue snapshot · As of last report</small></dd></div>
    <div><dt>Retained priority events</dt><dd>{queueNumber(queue.priority_count)} of {queueNumber(queue.priority_capacity)} slots
      <small>{queueNumber(queue.priority_bytes)} event-record bytes</small></dd></div>
    <div><dt>Filesystem allocation</dt><dd>{queueNumber(queue.fs_used_bytes)} bytes used / {queueNumber(queue.fs_total_bytes)} bytes total
      <small>Includes filesystem overhead and other stored files.</small></dd></div>
    <div><dt>Storage recovery diagnostics</dt><dd>{queueNumber(queue.temporary_count)} temporary · {queueNumber(queue.corrupt_count)} corruption detections · {queueNumber(queue.foreign_count)} other-installation
      <small>May include older-boot files; the same file can be detected more than once.</small></dd></div>
    <div><dt>Queue counter scope</dt><dd>{scoped ? 'Since this boot' : 'Unavailable'}
      {scoped && <small>Boot {diagnostics.boot_nonce}</small>}
      <small>Earlier boot loss history is unavailable.</small></dd></div>
    <div><dt>Routine traffic counters</dt><dd>{counter(queue.routine_coalesced)} coalesced · {counter(queue.routine_discarded)} discarded · {counter(queue.routine_rejected)} rejected
      <small>Since this boot in the stored report.</small></dd></div>
    <div><dt>Routine rejection reasons</dt><dd>{counter(queue.routine_memory_rejected)} memory budget · {counter(queue.routine_capacity_rejected)} entry capacity · {counter(queue.routine_invalid)} invalid
      <small>Since this boot; reasons describe rejected admissions.</small></dd></div>
    <div><dt>Other admission rejections</dt><dd>{counter(queue.control_rejected)} control · {counter(queue.priority_rejected)} priority
      <small>Since this boot; a rejected admission is not retained-event eviction.</small></dd></div>
  </>;
}

export function DeviceSummary({ device, fetchedAt, timeZone }: { device: DeviceDetail; fetchedAt: number; timeZone: string }) {
  const format = dashboardTimeFormatter(timeZone);
  const configuredZone = device.installation_zone;
  const zones = useQuery({
    queryKey: ['zones', device.site],
    enabled: Boolean(configuredZone && device.site),
    queryFn: () => platformApi.zones(device.site!),
  });
  const zone = zones.data?.zones.find(item => item.id === configuredZone);
  const hasReport = validTimestamp(device.last_seen_ts) && device.last_seen_ts <= fetchedAt;
  const commissioning = device.archived ? 'Archived' : device.commissioned === true ? 'Commissioned'
    : device.commissioned === false ? 'Not commissioned' : 'Unknown';
  return <section className="panel infra-evidence" aria-labelledby="device-reporting-heading">
    <h2 id="device-reporting-heading">Device reporting</h2>
    <div className="infra-evidence-group">
      <h3>Communication</h3>
      <dl className="infra-device-facts">
        <div><dt>Reporting status</dt><dd><ReportingLabel state={reportingStatus(device, fetchedAt)} /></dd></div>
        <div><dt>Last report received</dt><dd>{hasReport
          ? <time dateTime={new Date(device.last_seen_ts).toISOString()}>{format(device.last_seen_ts)}</time>
          : 'Unavailable'}</dd></div>
        <div><dt>Communication observation</dt><dd>{observationTimestamp(device.communication_observed_at_ms)
          ? format(device.communication_observed_at_ms) : 'Capture time unknown'}
          <small>{ageLabel(device.communication_observation_age_ms)} · As of last refresh</small></dd></div>
        {hasReport && device.is_simulated && <div><dt>Report source</dt><dd>Simulated</dd></div>}
      </dl>
    </div>
    <div className="infra-evidence-group">
      <h3>Commissioning and location</h3>
      <dl className="infra-device-facts">
        <div><dt>Role</dt><dd>{roleLabels[device.role] ?? 'Unknown'}</dd></div>
        <div><dt>Commissioning</dt><dd>{commissioning}</dd></div>
        <div><dt>Installation zone</dt><dd>{zone ? `${zone.name} (${zone.code})`
          : configuredZone ? `Zone #${configuredZone}${zones.isError ? ' · Name unavailable' : ''}` : 'Unassigned'}</dd></div>
        <div><dt>Recorded zone</dt><dd><LocationLabel evidence={device.location_evidence ?? 'UNKNOWN'} zone={device.zone_name || device.current_zone} isCurrent={currentLocation(device)} />
          <small>{observationTimestamp(locationObservation(device).captured_at_ms)
            ? `Captured ${format(locationObservation(device).captured_at_ms)}` : 'Capture time unknown'}</small>
          <small>{ageLabel(device.location_observation_age_ms)} · As of last refresh</small></dd></div>
      </dl>
    </div>
    <div className="infra-evidence-group">
      <h3>Stored diagnostics</h3>
      <dl className="infra-device-facts">
        <div><dt>Stored battery voltage</dt><dd>{hasReport && numberValue(device.battery_v) && device.battery_v > 0
          ? `${device.battery_v.toFixed(2)} V` : 'Not reported'}
          <small>{projectionIsCurrent(device.battery_is_current, device.battery_observed_at_ms, device.battery_observation_age_ms) ? 'Current battery observation' : 'Historical battery observation'} · {ageLabel(device.battery_observation_age_ms)} · As of last refresh</small></dd></div>
        <div><dt>Stored sensor flag</dt><dd>{hasReport && device.sensor_ok === true ? 'OK in stored report' : 'Unconfirmed'}
          <small>{projectionIsCurrent(device.telemetry_is_current, device.telemetry_observed_at_ms, device.telemetry_observation_age_ms) ? 'Current sensor observation' : 'Historical sensor observation'} · {ageLabel(device.telemetry_observation_age_ms)} · As of last refresh</small></dd></div>
        {device.diagnostics && <>
          <div><dt>Stored boot diagnostics</dt><dd>Reset reason {device.diagnostics.reset_reason}
            <small>Boot {device.diagnostics.boot_nonce}</small>
            <small>{validTimestamp(device.diagnostics.received_at_ms)
              ? `Received ${format(device.diagnostics.received_at_ms)}` : 'Receipt time unavailable'}</small></dd></div>
          <div><dt>Sensor task watchdog</dt><dd>{device.diagnostics.watchdog_registered && device.diagnostics.watchdog_error === 0
            ? 'Registered in last report' : 'Degraded in last report'}
            <small>{device.diagnostics.watchdog_failures} API failures since this boot</small></dd></div>
          <div><dt>Sampling gaps since this boot</dt><dd>Maximum {device.diagnostics.sample_max_gap_ms} ms
            <small>{device.diagnostics.sample_missed} missed deadlines · {device.diagnostics.event_overflows} notification overflows</small></dd></div>
          <div><dt>Local alarm state storage</dt><dd>{device.diagnostics.persistence_degraded
            ? 'Degraded in last report' : 'No failure reported for this boot'}</dd></div>
        </>}
        <QueueEvidence diagnostics={device.diagnostics} />
      </dl>
    </div>
  </section>;
}

export function DeviceHistory({ device, timeZone, showAudit }: { device: DeviceDetail; timeZone: string; showAudit: boolean }) {
  const format = dashboardTimeFormatter(timeZone);
  const evidence = (device.location_observations ?? []).filter(item => item.site_id === device.site);
  const lists = [
    { label: 'Assignment history', entries: (device.assignment_history ?? []).map(item => ({
      id: item.id, content: <>{item.personnel_id ? `Personnel #${item.personnel_id}` : item.asset_id ? `Asset #${item.asset_id}` : 'Assignment'}
        {' · '}{format(Date.parse(item.started_at))} → {item.ended_at ? format(Date.parse(item.ended_at)) : 'Current'}</>,
    })) },
    { label: 'Device incidents', entries: (device.device_alerts ?? []).map(item => ({
      id: item.id, content: <><Link to={`/alerts?alert=${item.id}`}>{item.alert_code}</Link>
        {' · '}{item.status.replace(/_/g, ' ')} · {format(item.created_at)}</>,
    })) },
    { label: 'Recent measurements', entries: (device.measurements ?? []).map(item => ({
      id: item.id, content: <>{item.measurement_key} · {numberValue(item.value) ? `${item.value} ${item.unit}` : 'Not reported'} · Received {format(item.received_at)} · <ObservationText observation={item} formatTime={format} /></>,
    })) },
    { label: 'Location evidence', entries: evidence.map(item => ({
      id: item.id, content: <>{item.reported_zone || 'Unassigned'} · {item.source} · {item.quality}
        {' · '}Received {format(item.received_at)}
        {' · '}<ObservationText observation={item} maximumAge={45_000} formatTime={format} /></>,
    })) },
  ];
  if (showAudit) lists.push({
    label: 'Audit history', entries: (device.audit ?? []).map(item => ({
      id: item.id, content: <>{item.action} · {item.actor} · {format(item.timestamp)}</>,
    })),
  });
  return <section className="panel infra-evidence" aria-labelledby="device-history-heading">
    <h2 id="device-history-heading">Device history</h2>
    {lists.map(({ label, entries }) => <details className="infra-history" key={label} open={label === 'Device incidents' || undefined}>
      <summary>{label} ({entries.length})</summary>
      {label === 'Device incidents' && entries.length > 0 && <p className="muted">These incidents are associated with this device.</p>}
      {entries.length ? <ul>{entries.map(item => <li key={item.id}>{item.content}</li>)}</ul>
        : <p className="muted">No records returned.</p>}
    </details>)}
  </section>;
}
