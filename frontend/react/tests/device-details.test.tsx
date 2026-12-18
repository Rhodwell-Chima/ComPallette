import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { DeviceDetailsPage } from '../src/pages/infrastructure/DeviceDetailsPage';
import { platformApi } from '../src/services/api';
import type { DeviceDetail } from '../src/types';

const now = Date.now();

let mockPermissions = ['manage_devices', 'view_audit'];
let mockSelectedSiteId = 1;
const mockSetSelectedSiteId = vi.fn();

vi.mock('../src/platform/PlatformContext', () => ({
  usePlatform: () => ({
    selectedSiteId: mockSelectedSiteId,
    selectedSite: { id: mockSelectedSiteId, organisation: 1, organisation_name: 'Org', name: 'North Mine', code: 'NM-1', industry: 'Mining', timezone: 'UTC', active: true },
    sites: [
      { id: 1, organisation: 1, organisation_name: 'Org', name: 'North Mine', code: 'NM-1', industry: 'Mining', timezone: 'UTC', active: true },
      { id: 2, organisation: 1, organisation_name: 'Org', name: 'South Shaft', code: 'SS-2', industry: 'Mining', timezone: 'UTC', active: true },
    ],
    setSelectedSiteId: mockSetSelectedSiteId,
    can: (cap: string) => mockPermissions.includes(cap),
    scopeUnverified: false,
  }),
}));

function makeDevice(overrides: Partial<DeviceDetail> = {}): DeviceDetail {
  return {
    node_id: 'WEARABLE-402',
    hardware_id: 'HW-402-AA',
    role: 'WEARABLE',
    site: 1,
    organisation: 1,
    current_zone: 'DRIFT_B',
    zone_name: 'Drift B',
    location_evidence: 'CURRENT',
    location_captured_at_ms: now - 3000,
    location_observation_age_ms: 3000,
    location_is_current: true,
    communication_observed_at_ms: now - 2000,
    communication_observation_age_ms: 2000,
    battery_observed_at_ms: now - 2000,
    battery_observation_age_ms: 2000,
    battery_is_current: true,
    telemetry_observed_at_ms: now - 2000,
    telemetry_observation_age_ms: 2000,
    telemetry_is_current: true,
    last_seen_ts: now - 2000,
    last_seq: 42,
    battery_v: 3.92,
    free_heap: 65536,
    status: 'ONLINE',
    commissioned: true,
    archived: false,
    is_simulated: false,
    sensor_ok: true,
    latest_co: 4.5,
    latest_temp: 23.4,
    latest_hum: 58,
    sensor_health: { mq_gas: true, mpu_imu: false },
    version: 3,
    capabilities: ['view', 'manage_devices', 'view_audit'],
    current_assignments: [{ id: 11, node_id: 'WEARABLE-402', personnel_id: 77, started_at: new Date(now - 3600_000).toISOString() }],
    assignment_history: [],
    device_alerts: [
      {
        id: 501,
        node_id: 'WEARABLE-402',
        zone: 'DRIFT_B',
        severity: 'WARNING',
        alert_code: 'GAS_WARNING',
        details: 'Elevated CO',
        trigger_value: 25,
        status: 'NEW',
        seq: 41,
        created_at: now - 60_000,
      },
    ],
    measurements: [],
    audit: [],
    location_observations: [],
    ...overrides,
  };
}

function renderDevicePage(route = '/devices/WEARABLE-402') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>
        <Routes>
          <Route path="/devices/:id" element={<DeviceDetailsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  mockPermissions = ['manage_devices', 'view_audit'];
  mockSelectedSiteId = 1;
  mockSetSelectedSiteId.mockReset();
  vi.spyOn(platformApi, 'nodeHistory').mockResolvedValue({ node_id: 'WEARABLE-402', history: [], count: 0 });
  vi.spyOn(platformApi, 'nodeCapabilities').mockResolvedValue({ site: 1, capabilities: [] });
});

describe('DeviceDetailsPage', () => {
  it('renders telemetry glance metrics, assignments, sensor subsystem health, and evidence sections', async () => {
    vi.spyOn(platformApi, 'deviceDetail').mockResolvedValue(makeDevice());
    renderDevicePage();

    expect(await screen.findByRole('heading', { name: 'WEARABLE-402', level: 1 })).toBeVisible();
    expect(screen.getByText('HW-402-AA')).toBeVisible();
    expect(screen.getByText('4.5 ppm')).toBeVisible();
    expect(screen.getByText('23.4 °C')).toBeVisible();
    expect(screen.getByText('58 %')).toBeVisible();
    expect(screen.getByText('Free heap 64 KiB')).toBeVisible();
    expect(screen.getByText('1 open')).toBeVisible();

    expect(screen.getByRole('link', { name: /Personnel #77/ })).toHaveAttribute('href', '/personnel/77');
    expect(screen.getByText('mq gas')).toBeVisible();
    expect(screen.getByText('Healthy')).toBeVisible();
    expect(screen.getByText('mpu imu')).toBeVisible();
    expect(screen.getByText('Fault')).toBeVisible();
    expect(screen.getByRole('heading', { name: 'Device reporting' })).toBeVisible();
    expect(screen.getByRole('heading', { name: 'Device history' })).toBeVisible();
  });

  it('protects cross-site records and switches site when requested', async () => {
    vi.spyOn(platformApi, 'deviceDetail').mockResolvedValue(makeDevice({ site: 2 }));
    renderDevicePage();

    expect(await screen.findByRole('heading', { name: 'Record belongs to another site' })).toBeVisible();
    expect(screen.queryByText('Stored sensor flag')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Switch to South Shaft' }));
    expect(mockSetSelectedSiteId).toHaveBeenCalledWith(2);
  });

  it('hides technician lifecycle buttons when viewer lacks manage_devices capability', async () => {
    mockPermissions = ['view_audit'];
    vi.spyOn(platformApi, 'deviceDetail').mockResolvedValue(makeDevice({ capabilities: ['view'] }));
    renderDevicePage();

    expect(await screen.findByRole('heading', { name: 'WEARABLE-402', level: 1 })).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Return device' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Transfer site' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Archive' })).not.toBeInTheDocument();
  });

  it('retries an uncertain archive action with the same operation_id and payload', async () => {
    vi.spyOn(platformApi, 'deviceDetail').mockResolvedValue(makeDevice());
    const action = vi
      .spyOn(platformApi, 'entityAction')
      .mockRejectedValueOnce(new Error('Network timeout'))
      .mockResolvedValueOnce({ status: 'ok', version: 4 });

    renderDevicePage();
    await userEvent.click(await screen.findByRole('button', { name: 'Archive' }));
    await userEvent.type(screen.getByLabelText('Reason'), 'Decommissioned unit');
    await userEvent.click(screen.getByRole('button', { name: 'Confirm' }));

    const retry = await screen.findByRole('button', { name: 'Retry same operation' });
    await waitFor(() => expect(retry).toBeEnabled());
    await userEvent.click(retry);

    await screen.findByText('Change saved.');
    expect(action).toHaveBeenCalledTimes(2);
    expect(action.mock.calls[1]).toEqual(action.mock.calls[0]);
    expect(action.mock.calls[0][2]).toMatchObject({
      action: 'archive',
      expected_version: 3,
      reason: 'Decommissioned unit',
      confirmed_relationships: { assignment_ids: [11], custody_ids: [] },
    });
  });

  it('renders telemetry history with reboot detection, BME688 snapshot fields, and capability deep links while discarding cross-site measurements', async () => {
    vi.spyOn(platformApi, 'deviceDetail').mockResolvedValue(
      makeDevice({
        latest_pressure: 101325,
        latest_gas_resistance: 48200,
      }),
    );
    vi.spyOn(platformApi, 'nodeHistory').mockResolvedValue({
      node_id: 'WEARABLE-402',
      count: 2,
      history: [
        {
          id: 2,
          node_id: 'WEARABLE-402',
          seq: 42,
          zone: 'DRIFT_B',
          co_ppm: 4.5,
          temp_c: 23.4,
          humidity_pct: 58,
          fall_detected: false,
          battery_v: 3.92,
          is_simulated: false,
          sensor_ok: true,
          uptime_ms: 4000,
          received_at: now - 2000,
        },
        {
          id: 1,
          node_id: 'WEARABLE-402',
          seq: 41,
          zone: 'DRIFT_B',
          co_ppm: 3.2,
          temp_c: 23.1,
          humidity_pct: 57,
          fall_detected: false,
          battery_v: 3.95,
          is_simulated: false,
          sensor_ok: true,
          uptime_ms: 95000,
          received_at: now - 12000,
        },
      ],
    });
    vi.spyOn(platformApi, 'nodeCapabilities').mockResolvedValue({
      site: 1,
      capabilities: [
        {
          id: 7,
          node: 'WEARABLE-402',
          measurement_key: 'pressure_pa',
          display_name: 'Barometric Pressure',
          unit: 'Pa',
          warning_threshold: null,
          critical_threshold: null,
          active: true,
        },
      ],
    });

    renderDevicePage();

    expect(await screen.findByText('101,325 Pa')).toBeVisible();
    expect(screen.getByText('48,200 Ω')).toBeVisible();
    const rebootMatches = await screen.findAllByText(/Reboot detected between seq #41 and #42/);
    expect(rebootMatches.length).toBeGreaterThanOrEqual(1);
    expect(rebootMatches[0]).toBeVisible();
    expect(await screen.findByText('Barometric Pressure')).toBeVisible();
    expect(screen.getByText('Thresholds: Not configured')).toBeVisible();
    expect(screen.getByRole('link', { name: /Open stream/ })).toHaveAttribute(
      'href',
      '/environment?site=1&stream=WEARABLE-402%3Apressure_pa',
    );
  });

  it('shows HEARTBEAT empty state when history is empty and drops capabilities if node belongs to another site', async () => {
    vi.spyOn(platformApi, 'deviceDetail').mockResolvedValue(makeDevice());
    vi.spyOn(platformApi, 'nodeHistory').mockResolvedValue({ node_id: 'WEARABLE-402', history: [], count: 0 });
    vi.spyOn(platformApi, 'nodeCapabilities').mockResolvedValue({
      site: 2,
      capabilities: [
        {
          id: 9,
          node: 'WEARABLE-402',
          measurement_key: 'co_ppm',
          display_name: 'Cross-Site Channel',
          unit: 'ppm',
          warning_threshold: null,
          critical_threshold: null,
          active: true,
        },
      ],
    });

    renderDevicePage();

    expect(await screen.findByText('No telemetry packets recorded')).toBeVisible();
    expect(screen.queryByText('Cross-Site Channel')).not.toBeInTheDocument();
  });
});
