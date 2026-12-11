import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it } from 'vitest';
import type { DeviceDetail, MeasurementReading, ObservationMetadata, TwinEntity } from '../src/types';
import { ageLabel, currentLocation, isCurrentObservation, locationObservation, ObservationText, projectionIsCurrent } from '../src/utils/observation';
import { latestStreams, prioritizeIncidents } from '../src/pages/dashboard/dashboardModel';
import { ReadingPanel } from '../src/pages/dashboard/DashboardPanels';
import { DeviceHistory, DeviceSummary } from '../src/pages/infrastructure/DeviceEvidence';
import { PersonEvidence } from '../src/pages/personnel/workflow';
import { AssetEvidence } from '../src/pages/assets/workflow';
import { qualifiedTwinEntity } from '../src/pages/twin/model';
import { reportingStatus } from '../src/pages/infrastructure/registry';

const now = 1_790_000_000_000;
const fresh: ObservationMetadata = { captured_at_ms: now - 1000, capture_uptime_ms: 5000,
  clock_quality: 'SIGNED_SYNC', observation_age_ms: 1000, time_quality: 'TRUSTED', authenticated: true, is_current: true };
const reading: MeasurementReading = { id: 1, node: 'A', node_id: 'A', capability: null,
  measurement_key: 'temperature_c', value: 0, unit: '°C', source_seq: 1, received_at: now, zone: 'A', ...fresh };
const device: DeviceDetail = { node_id: 'A', role: 'WEARABLE', site: 1, current_zone: 'A',
  status: 'ONLINE', last_seen_ts: now, last_seq: 9, battery_v: 3.7, free_heap: 0,
  sensor_ok: true, is_simulated: false, latest_co: 0, latest_temp: 20, latest_hum: 50,
  version: 1, capabilities: [], current_assignments: [], assignment_history: [], device_alerts: [],
  measurements: [], audit: [], location_observations: [], location_evidence: 'CURRENT' };

describe('observation provenance', () => {
  it('requires explicit trustworthy metadata, preserving an actual zero age', () => {
    expect(isCurrentObservation({ ...fresh, observation_age_ms: 0 })).toBe(true);
    expect(ageLabel(0)).toBe('Observation age under 1 s');
    for (const change of [{ is_current: undefined }, { authenticated: undefined }, { captured_at_ms: null },
      { observation_age_ms: null }, { observation_age_ms: -1 }, { observation_age_ms: Infinity },
      { time_quality: 'INVALID_FUTURE' as const }, { clock_quality: 'UNSYNCHRONIZED' as const }]) {
      expect(isCurrentObservation({ ...fresh, ...change })).toBe(false);
    }
    expect(isCurrentObservation({})).toBe(false);
  });

  it('bounds inconsistent current flags at 60 seconds and location at 45 seconds', () => {
    expect(isCurrentObservation({ ...fresh, observation_age_ms: 60_000 })).toBe(true);
    expect(isCurrentObservation({ ...fresh, observation_age_ms: 60_001 })).toBe(false);
    expect(currentLocation({ ...fresh, observation_age_ms: 45_000 })).toBe(true);
    expect(currentLocation({ ...fresh, observation_age_ms: 45_001 })).toBe(false);
    expect(projectionIsCurrent(true, now, 60_001)).toBe(false);
    expect(currentLocation({ location_is_current: true, location_captured_at_ms: now, location_observation_age_ms: 45_001 })).toBe(false);
  });

  it('does not parse ISO strings or numeric strings as common millisecond fields', () => {
    for (const captured_at_ms of [new Date(now).toISOString(), String(now)]) {
      const invalid = { ...fresh, captured_at_ms } as unknown as ObservationMetadata;
      expect(isCurrentObservation(invalid)).toBe(false);
      const view = render(<ObservationText observation={invalid} />);
      expect(view.container).toHaveTextContent('Historical observation · Capture time unknown');
      view.unmount();
    }
  });

  it('shows unsynchronized unknown age instead of zero or receipt-derived age', () => {
    render(<ObservationText observation={{ captured_at_ms: null, observation_age_ms: null,
      clock_quality: 'UNSYNCHRONIZED', time_quality: 'UNSYNCHRONIZED', authenticated: true, is_current: false }} />);
    expect(screen.getByText(/Historical observation · Clock unsynchronized · Observation age unknown/)).toBeVisible();
    expect(screen.queryByText(/under 1 s/)).not.toBeInTheDocument();
  });

  it('labels invalid future time and keeps a trusted delayed sample historical', () => {
    const view = render(<ObservationText observation={{ ...fresh, is_current: false, observation_age_ms: 1_800_000 }} formatTime={() => 'capture'} />);
    const capture = screen.getByText('capture', { selector: 'time' });
    expect(capture).toHaveAttribute('datetime', new Date(now - 1000).toISOString());
    expect(capture.parentElement).toHaveTextContent('Historical observation · Captured capture · Observation age 30 min');
    view.rerender(<ObservationText observation={{ ...fresh, is_current: false, time_quality: 'INVALID_FUTURE', observation_age_ms: null }} />);
    expect(screen.getByText(/Invalid future capture time · Observation age unknown/)).toBeVisible();
  });

  it('selects current capture evidence over a recently received replay or future sample', () => {
    const replay = { ...reading, id: 2, received_at: now + 1000, captured_at_ms: now - 1_800_000,
      observation_age_ms: 1_800_000, is_current: false, value: 99 };
    const future = { ...replay, id: 3, captured_at_ms: now + 20_000, time_quality: 'INVALID_FUTURE' as const };
    const unknown = { ...replay, id: 4, captured_at_ms: null, clock_quality: 'UNSYNCHRONIZED' as const };
    expect(latestStreams([replay, future, unknown, reading])).toEqual([reading]);
    expect(latestStreams([reading, replay, future, unknown])).toEqual([reading]);
  });

  it('renders receipt and capture labels separately while preserving measured zero', () => {
    render(<MemoryRouter><ReadingPanel readings={[reading]} available formatTime={value => value === reading.received_at ? 'receipt' : 'capture'} /></MemoryRouter>);
    expect(screen.getByText('Received receipt')).toBeVisible();
    expect(screen.getByText('capture', { selector: 'time' }).parentElement).toHaveTextContent('Current observation · Captured capture');
    expect(screen.getByText('0')).toBeVisible();
  });

  it('keeps delayed urgent incidents in the unresolved incident queue', () => {
    const alert = { id: 1, node_id: 'A', zone: 'A', alert_code: 'PANIC_SOS', status: 'NEW' as const,
      severity: 'CRITICAL' as const, seq: 1, created_at: now, trigger_value: 1, details: '',
      ...fresh, is_current: false };
    expect(prioritizeIncidents([alert])).toEqual([alert]);
  });
});

describe('independent current projections', () => {
  it('does not rejuvenate battery, sensors or location when heartbeat is fresh', () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    render(<QueryClientProvider client={client}><DeviceSummary fetchedAt={now} timeZone="UTC" device={{ ...device,
      communication_observed_at_ms: now - 1000, communication_observation_age_ms: 1000,
      telemetry_observed_at_ms: now - 1_800_000, telemetry_observation_age_ms: 1_800_000, telemetry_is_current: false,
      battery_observed_at_ms: now - 1_800_000, battery_observation_age_ms: 1_800_000, battery_is_current: false,
      location_captured_at_ms: now - 1_800_000, location_observation_age_ms: 1_800_000, location_is_current: false,
    }} /></QueryClientProvider>);
    expect(screen.getByText('Online')).toBeVisible();
    expect(screen.getByText(/Historical battery observation/)).toBeVisible();
    expect(screen.getByText(/Historical sensor observation/)).toBeVisible();
    expect(screen.getByTitle('Last-known zone')).toBeVisible();
    expect(screen.queryByTitle('Current zone')).not.toBeInTheDocument();
  });

  it('does not grant online evidence from a receipt timestamp alone', () => {
    expect(reportingStatus(device, now)).toBe('unknown');
    expect(reportingStatus({ ...device, communication_observed_at_ms: now - 1000,
      communication_observation_age_ms: 1000 }, now)).toBe('online');
  });

  it('requires backend current qualification for personnel and asset location', () => {
    const location = { current_zone: 'A', location_evidence: 'CURRENT' as const, node_id: 'A', ...fresh };
    const person = { id: 1, organisation: 1, site: 1, identifier: 'P', display_name: 'Person', team: '', employment_status: 'ACTIVE', assigned_node: 'A', ...location };
    const asset = { id: 2, organisation: 1, site: 1, identifier: 'B', name: 'Asset', asset_type: '', operational_status: 'ACTIVE', assigned_node: 'A', ...location };
    const view = render(<><PersonEvidence person={{ ...person, is_current: false }} /><AssetEvidence asset={{ ...asset, captured_at_ms: null, observation_age_ms: null }} /></>);
    expect(screen.getAllByTitle('Last-known zone')).toHaveLength(2);
    expect(screen.getByText(/Observation age unknown/)).toBeVisible();
    view.rerender(<><PersonEvidence person={person} /><AssetEvidence asset={asset} /></>);
    expect(screen.getAllByTitle('Current zone')).toHaveLength(2);
  });

  it('uses node-specific nulls rather than falling back to another observation', () => {
    const node = { ...fresh, location_is_current: true, location_captured_at_ms: null, location_observation_age_ms: null };
    expect(locationObservation(node).captured_at_ms).toBeNull();
    expect(currentLocation(node)).toBe(false);
  });

  it('demotes old Twin labels without removing recorded zone associations', () => {
    const entity: TwinEntity = { id: 'A', kind: 'personnel', label: 'A', node_id: 'A', zone_id: 1,
      zone_code: 'A', status: 'ONLINE', evidence: 'CONFIRMED', observed_at: now, role: 'WEARABLE' };
    expect(qualifiedTwinEntity(entity)).toMatchObject({ evidence: 'LAST_KNOWN', zone_id: 1 });
    expect(qualifiedTwinEntity({ ...entity, ...fresh })).toMatchObject({ evidence: 'CONFIRMED' });
  });

  it('keeps numeric detail receipt timestamps separate from new capture metadata', () => {
    render(<MemoryRouter><DeviceHistory timeZone="UTC" showAudit={false} device={{ ...device,
      measurements: [{ ...reading, captured_at_ms: null, observation_age_ms: null, is_current: false }],
      location_observations: [{ id: 2, site_id: 1, reported_zone: 'A', source: 'DIRECT_ANCHOR',
        quality: 'VALID', received_at: now, captured_at: now - 1000 }],
    }} /></MemoryRouter>);
    expect(screen.getAllByText(/Capture time unknown/)).toHaveLength(2);
    expect(screen.queryByText(/Current observation/)).not.toBeInTheDocument();
  });
});
