import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { PersonnelMatrix } from '../src/components/PersonnelMatrix';
import type { NodeItem } from '../src/types';
import type { DeviceDetail } from '../src/types';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { DeviceSummary } from '../src/pages/infrastructure/DeviceEvidence';

describe('missing sensor readings', () => {
  it('renders unavailable channels without turning absent CO into safe zero', () => {
    const node: NodeItem = { node_id: 'TEST', role: 'WEARABLE', current_zone: 'UNASSIGNED',
      last_seen_ts: 0, last_seq: 1, battery_v: null, free_heap: 0, status: 'ONLINE',
      is_simulated: false, sensor_ok: false, latest_co: null, latest_temp: null, latest_hum: null };
    render(<PersonnelMatrix nodes={[node]} selectedMinerId="" onSelectMiner={() => {}}
      onOpenDrawer={() => {}} />);
    expect(screen.getAllByText(/Unavailable/i).length).toBeGreaterThan(0);
    expect(screen.queryByText('0.0 ppm')).not.toBeInTheDocument();
    expect(screen.queryByText('SAFE')).not.toBeInTheDocument();
  });

  it('labels stored watchdog evidence and counters with their boot scope', () => {
    const now = 1_790_000_000_000;
    const device: DeviceDetail = { node_id: 'TEST', role: 'WEARABLE', current_zone: 'UNASSIGNED',
      last_seen_ts: now, last_seq: 1, battery_v: null, free_heap: 0, status: 'ONLINE',
      is_simulated: false, sensor_ok: false, latest_co: null, latest_temp: null, latest_hum: null,
      version: 1, capabilities: [], current_assignments: [], assignment_history: [],
      device_alerts: [], measurements: [], audit: [], location_observations: [],
      diagnostics: { scope: 'SINCE_BOOT', boot_nonce: 'a'.repeat(32), reset_reason: 6,
        sample_max_gap_ms: 55, sample_missed: 3, sample_late: 4, event_overflows: 1,
        snapshot_misses: 0, sensor_stack_free: 4096, watchdog_registered: false,
        watchdog_error: -1, watchdog_failures: 2, persistence_degraded: true, received_at_ms: now } };
    render(<QueryClientProvider client={new QueryClient()}><DeviceSummary device={device}
      fetchedAt={now} timeZone="Africa/Lusaka" /></QueryClientProvider>);
    expect(screen.getByText('Reset reason 6')).toBeVisible();
    expect(screen.getByText('2 API failures since this boot')).toBeVisible();
    expect(screen.getByText(/3 missed deadlines/)).toBeVisible();
    expect(screen.getAllByText('Degraded in last report')).toHaveLength(2);
  });
});
