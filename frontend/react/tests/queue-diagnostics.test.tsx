import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it } from 'vitest';
import { DeviceSummary } from '../src/pages/infrastructure/DeviceEvidence';
import type { DeviceDetail, FirmwareDiagnostics, QueueDiagnostics } from '../src/types';

const now = 1_790_000_000_000;
const queue: QueueDiagnostics = {
  priority_count: 2, priority_bytes: 4500, priority_capacity: 120,
  storage_full: false, storage_degraded: true, fs_total_bytes: 917504, fs_used_bytes: 16384,
  temporary_count: 1, corrupt_count: 0, foreign_count: 3,
  routine_coalesced: 8, routine_discarded: 4, routine_rejected: 6,
  control_rejected: 7, priority_rejected: 9,
  routine_memory_rejected: 1, routine_capacity_rejected: 2, routine_invalid: 3,
};
const diagnostics: FirmwareDiagnostics = {
  scope: 'SINCE_BOOT', boot_nonce: 'a'.repeat(32), reset_reason: 6,
  sample_max_gap_ms: 20, sample_missed: 0, sample_late: 0, event_overflows: 0,
  snapshot_misses: 0, sensor_stack_free: 4096, watchdog_registered: true,
  watchdog_error: 0, watchdog_failures: 0, persistence_degraded: false,
  received_at_ms: now, queue,
};
const device: DeviceDetail = {
  node_id: 'QUEUE', role: 'GATEWAY', current_zone: 'UNASSIGNED', last_seen_ts: now,
  last_seq: 1, battery_v: null, free_heap: 0, status: 'ONLINE', is_simulated: false,
  sensor_ok: false, latest_co: null, latest_temp: null, latest_hum: null,
  version: 1, capabilities: [], current_assignments: [], assignment_history: [],
  device_alerts: [], measurements: [], audit: [], location_observations: [],
};

function show(data?: FirmwareDiagnostics | null) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  const tree = (value?: FirmwareDiagnostics | null) => <QueryClientProvider client={client}>
    <DeviceSummary device={{ ...device, diagnostics: value }} fetchedAt={now} timeZone="UTC" />
  </QueryClientProvider>;
  const view = render(tree(data));
  return { ...view, update: (value?: FirmwareDiagnostics | null) => view.rerender(tree(value)) };
}

function fact(label: string) { return screen.getByText(label).closest('div')!; }

describe('stored queue diagnostics', () => {
  it('separates persistent snapshots from boot counters and shows rejection reasons', () => {
    show(diagnostics);
    expect(fact('Safety-event storage')).toHaveTextContent('Degraded in last report');
    expect(fact('Safety-event storage')).toHaveTextContent('As of last report');
    expect(fact('Retained priority events')).toHaveTextContent('2 of 120 slots');
    expect(fact('Retained priority events')).toHaveTextContent('4500 event-record bytes');
    expect(fact('Filesystem allocation')).toHaveTextContent('16384 bytes used / 917504 bytes total');
    expect(fact('Storage recovery diagnostics')).toHaveTextContent('1 temporary · 0 corruption detections · 3 other-installation');
    expect(fact('Storage recovery diagnostics')).toHaveTextContent('the same file can be detected more than once');
    expect(fact('Queue counter scope')).toHaveTextContent(`Since this bootBoot ${'a'.repeat(32)}`);
    expect(fact('Queue counter scope')).toHaveTextContent('Earlier boot loss history is unavailable.');
    expect(fact('Routine traffic counters')).toHaveTextContent('8 coalesced · 4 discarded · 6 rejected');
    expect(fact('Routine rejection reasons')).toHaveTextContent('1 memory budget · 2 entry capacity · 3 invalid');
    expect(fact('Other admission rejections')).toHaveTextContent('7 control · 9 priority');
  });

  it('preserves measured zero but does not turn unknown filesystem size into zero', () => {
    const view = show({ ...diagnostics, queue: { ...queue, fs_total_bytes: null, fs_used_bytes: null } });
    expect(fact('Filesystem allocation')).toHaveTextContent('Unavailable bytes used / Unavailable bytes total');
    expect(fact('Filesystem allocation')).not.toHaveTextContent('0 bytes');
    view.update({ ...diagnostics, queue: { ...queue, fs_total_bytes: 0, fs_used_bytes: 0, priority_count: 0 } });
    expect(fact('Filesystem allocation')).toHaveTextContent('0 bytes used / 0 bytes total');
    expect(fact('Retained priority events')).toHaveTextContent('0 of 120 slots');
  });

  it('keeps absent diagnostics and older reports without queue data unavailable', () => {
    const view = show();
    expect(fact('Queue diagnostics')).toHaveTextContent('Not reportedLoss history unavailable.');
    expect(screen.queryByText('Routine traffic counters')).not.toBeInTheDocument();
    const { queue: omitted, ...older } = diagnostics;
    view.update(older);
    expect(fact('Queue diagnostics')).toHaveTextContent('Not reported');
    expect(screen.queryByText('Routine traffic counters')).not.toBeInTheDocument();
    expect(omitted).toBeDefined();
  });

  it('uses the new boot counters without losing the persistent queue snapshot or implying lifetime zero', () => {
    const view = show(diagnostics);
    view.update({ ...diagnostics, boot_nonce: 'b'.repeat(32), queue: { ...queue,
      routine_coalesced: 0, routine_discarded: 0, routine_rejected: 0,
      control_rejected: 0, priority_rejected: 0,
      routine_memory_rejected: 0, routine_capacity_rejected: 0, routine_invalid: 0 } });
    expect(fact('Retained priority events')).toHaveTextContent('2 of 120 slots');
    expect(fact('Queue counter scope')).toHaveTextContent('b'.repeat(32));
    expect(fact('Queue counter scope')).not.toHaveTextContent('a'.repeat(32));
    expect(fact('Routine traffic counters')).toHaveTextContent('0 coalesced · 0 discarded · 0 rejected');
    expect(fact('Routine traffic counters')).toHaveTextContent('Since this boot');
    expect(screen.getByText('Earlier boot loss history is unavailable.')).toBeVisible();
    view.update({ ...diagnostics, boot_nonce: 'b'.repeat(32), queue: undefined });
    expect(fact('Queue diagnostics')).toHaveTextContent('Loss history unavailable.');
    expect(screen.queryByText(/0 coalesced/)).not.toBeInTheDocument();
  });

  it('uses text for full storage and never calls missing flags healthy', () => {
    const view = show({ ...diagnostics, queue: { ...queue, storage_full: true } });
    expect(fact('Safety-event storage')).toHaveTextContent('Full in last report');
    view.update({ ...diagnostics, queue: {} as QueueDiagnostics });
    expect(fact('Safety-event storage')).toHaveTextContent('Unavailable');
    expect(fact('Routine rejection reasons')).toHaveTextContent('Unavailable memory budget');
    expect(fact('Routine rejection reasons')).not.toHaveTextContent('0 ');
  });

  it('does not show unscoped or malformed runtime values as trustworthy loss counters', () => {
    const view = show({ ...diagnostics, scope: 'LIFETIME' } as unknown as FirmwareDiagnostics);
    expect(fact('Queue counter scope')).toHaveTextContent('Unavailable');
    expect(fact('Routine traffic counters')).toHaveTextContent('Unavailable coalesced');
    view.update({ ...diagnostics, boot_nonce: 'unknown' });
    expect(fact('Routine rejection reasons')).toHaveTextContent('Unavailable invalid');
    for (const bad of [-1, 4_294_967_296, NaN, Infinity, '5', true]) {
      view.update({ ...diagnostics, queue: { ...queue, routine_discarded: bad } as QueueDiagnostics });
      expect(fact('Routine traffic counters')).toHaveTextContent('Unavailable discarded');
    }
  });

  it('shows the uint32 endpoint without overflow or scientific notation', () => {
    show({ ...diagnostics, queue: { ...queue, routine_coalesced: 4_294_967_295 } });
    expect(fact('Routine traffic counters')).toHaveTextContent('4294967295 coalesced');
  });
});
