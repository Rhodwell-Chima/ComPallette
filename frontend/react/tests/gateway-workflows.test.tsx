import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { GatewaysPage } from '../src/pages/GatewaysPage';
import { DevicesPage } from '../src/pages/MonitoringPages';
import { ApiError, platformApi } from '../src/services/api';

vi.mock('../src/platform/PlatformContext', () => ({ usePlatform: () => ({ selectedSiteId: 1, can: () => true }) }));
afterEach(() => vi.restoreAllMocks());

function setup() {
  const gateways = vi.spyOn(platformApi, 'gateways').mockResolvedValue({
    gateways: [{ id: 4, node_id: 'GW-1', site_id: 1, active: true, credentials_installed: true, credential_version: 3 }],
    discoveries: [{ id: 8, gateway_id: 4, hardware_id: 'ABC123', sender_id: 'PROV-ABC123', version: 2, last_seen: '' }],
    devices: [{ node_id: 'TRACK-1', hardware_id: 'DEF456', version: 5, role: 'WEARABLE' }], commands: [],
  });
  vi.spyOn(platformApi, 'zones').mockResolvedValue({ zones: [] });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  render(<QueryClientProvider client={client}><MemoryRouter><GatewaysPage /></MemoryRouter></QueryClientProvider>);
  return gateways;
}

async function chooseCombobox(label: string, optionText: RegExp | string) {
  await userEvent.click(await screen.findByRole('combobox', { name: label }));
  const listbox = await screen.findByRole('listbox');
  await userEvent.click(within(listbox).getByRole('option', { name: optionText }));
}

it('keeps the same diagnostic request after a lost response', async () => {
  const command = vi.spyOn(platformApi, 'command').mockRejectedValueOnce(new Error('Response lost'))
    .mockResolvedValueOnce({ command_id: 'same-command', state: 'DEVICE_CONFIRMED' });
  setup();
  await chooseCombobox('Gateway', /GW-1/);
  await chooseCombobox('Device', /TRACK-1/);
  await userEvent.click(screen.getByRole('button', { name: 'Request status' }));
  const retry = await screen.findByRole('button', { name: 'Retry same request' });
  await waitFor(() => expect(retry).toBeEnabled());
  await userEvent.click(retry);
  expect(command.mock.calls[1]).toEqual(command.mock.calls[0]);
  expect(command.mock.calls[0][0]).toMatchObject({ gateway_id: 4, node_id: 'TRACK-1', expected_version: 5, kind: 'DIAGNOSTIC' });
  expect(command.mock.calls[0][0].operation_id).toEqual(expect.any(String));
  expect(command.mock.calls[0][1]).toBe(1);
  await screen.findByText('Command same-command: Confirmed by device.');
  expect(screen.queryByText(/Awaiting device confirmation/)).not.toBeInTheDocument();
});

it('sends discovery version and operation identity for commissioning', async () => {
  const command = vi.spyOn(platformApi, 'commissionDevice').mockResolvedValue({ command_id: 'new-command', state: 'QUEUED' });
  setup();
  await userEvent.click(await screen.findByRole('button', { name: 'Commission Device' }));
  await userEvent.selectOptions(await screen.findByRole('combobox', { name: /Discovered Hardware/ }), '8');
  await userEvent.type(screen.getByLabelText(/Device \/ Badge ID/), 'TRACK-NEW');
  await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Commission Device' }));
  await waitFor(() => expect(command).toHaveBeenCalledOnce());
  expect(command.mock.calls[0][0]).toMatchObject({ gateway_id: 4, discovery_id: 8, expected_version: 2, role: 'WEARABLE', node_id: 'TRACK-NEW' });
  expect(platformApi.zones).not.toHaveBeenCalled();
});

it('keeps recovery visible when a lost response is followed by a failed refresh', async () => {
  const command = vi.spyOn(platformApi, 'command').mockRejectedValueOnce(new Error('Response lost'))
    .mockResolvedValueOnce({ command_id: 'same-command', state: 'GATEWAY_RECEIVED' });
  const gatewayRead = setup();
  await chooseCombobox('Gateway', /GW-1/);
  await chooseCombobox('Device', /TRACK-1/);
  const available = await gatewayRead.mock.results[0].value;
  gatewayRead.mockRejectedValue(new ApiError('Backend unavailable', 503, 'server'));
  await userEvent.click(screen.getByRole('button', { name: 'Request status' }));
  const refresh = await screen.findByRole('button', { name: 'Refresh gateway records' }, {}, { timeout: 5000 });
  expect(screen.getByText(/Credential version 3/)).toBeVisible();
  expect(screen.getByRole('button', { name: 'Retry same request' })).toBeDisabled();
  gatewayRead.mockResolvedValue(available);
  await userEvent.click(refresh);
  const retry = screen.getByRole('button', { name: 'Retry same request' });
  await waitFor(() => expect(retry).toBeEnabled());
  await userEvent.click(retry);
  expect(command.mock.calls[1]).toEqual(command.mock.calls[0]);
  expect(await screen.findByText('Command same-command: Received by gateway.')).toBeVisible();
});

it('hides the previous snapshot when the gateway read is denied', async () => {
  const command = vi.spyOn(platformApi, 'command').mockRejectedValueOnce(new Error('Response lost'));
  const read = setup();
  await chooseCombobox('Gateway', /GW-1/);
  await chooseCombobox('Device', /TRACK-1/);
  read.mockRejectedValue(new ApiError('Forbidden', 403, 'forbidden'));
  await userEvent.click(screen.getByRole('button', { name: 'Request status' }));
  expect(await screen.findByText('Device-management access could not be verified for this site.')).toBeVisible();
  expect(screen.queryByText(/Credential version 3/)).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Retry same request' })).not.toBeInTheDocument();
  expect(command).toHaveBeenCalledOnce();
});

it('guards credential rotation with its current version', async () => {
  const mutate = vi.spyOn(platformApi, 'gatewayAction').mockResolvedValue({ notice: 'Install locally.' });
  setup();
  await userEvent.click(await screen.findByRole('button', { name: 'Rotate credential' }));
  expect(mutate.mock.calls[0][0]).toMatchObject({ gateway_id: 4, site: 1, action: 'rotate', expected_version: 3, operation_id: expect.any(String) });
  await screen.findByText('Install locally.');
});

it('renders Commission Device button and filters by role in DevicesPage', async () => {
  vi.spyOn(platformApi, 'devices').mockResolvedValue({
    nodes: [
      { node_id: 'TAG-101', role: 'WEARABLE', status: 'ONLINE', current_zone: 'Z1', last_seen_ts: 1000, last_seq: 1, battery_v: 3.8, free_heap: 50000, is_simulated: false, sensor_ok: true, latest_co: 0, latest_temp: 20, latest_hum: 50 },
      { node_id: 'ANCHOR-201', role: 'ANCHOR', status: 'ONLINE', current_zone: 'Z2', last_seen_ts: 1000, last_seq: 1, battery_v: 4.1, free_heap: 80000, is_simulated: false, sensor_ok: true, latest_co: 0, latest_temp: 22, latest_hum: 45 },
    ],
    count: 2,
  });
  vi.spyOn(platformApi, 'gateways').mockResolvedValue({
    gateways: [], discoveries: [], devices: [], commands: [],
  });
  vi.spyOn(platformApi, 'zones').mockResolvedValue({ zones: [] });

  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  render(<QueryClientProvider client={client}><MemoryRouter><DevicesPage /></MemoryRouter></QueryClientProvider>);

  expect(await screen.findByText('TAG-101')).toBeInTheDocument();
  expect(screen.getByText('ANCHOR-201')).toBeInTheDocument();

  // Test role filter
  await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Role' }), 'ANCHOR');

  expect(screen.getByText('ANCHOR-201')).toBeInTheDocument();
  expect(screen.queryByText('TAG-101')).not.toBeInTheDocument();

  // Test Commission Device CTA opens modal
  const commissionBtn = screen.getByRole('button', { name: 'Commission Device' });
  await userEvent.click(commissionBtn);
  expect(await screen.findByText('Commission Discovered Hardware')).toBeInTheDocument();
});

it('filters combobox options, displays live diagnostic TTL and timeout state, and inspects commands in slide-over drawer', async () => {
  const futureExpiry = new Date(Date.now() + 25_000).toISOString();
  const pastExpiry = new Date(Date.now() - 5_000).toISOString();
  vi.spyOn(platformApi, 'gateways').mockResolvedValue({
    gateways: [
      { id: 4, node_id: 'GW-ALPHA', site_id: 1, active: true, credentials_installed: true, credential_version: 2 },
      { id: 5, node_id: 'GW-BETA', site_id: 1, active: true, credentials_installed: true, credential_version: 1 },
    ],
    discoveries: [],
    devices: [
      { node_id: 'TAG-10', hardware_id: 'HW-10', version: 1, role: 'WEARABLE' },
      { node_id: 'ANCHOR-20', hardware_id: 'HW-20', version: 2, role: 'ANCHOR' },
    ],
    commands: [
      {
        id: 'cmd-diag-live',
        node_id: 'TAG-10',
        gateway_id: 4,
        kind: 'DIAGNOSTIC',
        state: 'SENT',
        expires_at: futureExpiry,
        created_at: new Date(Date.now() - 5_000).toISOString(),
        attempts: 1,
        result: {},
      },
      {
        id: 'cmd-prov-expired',
        node_id: 'ANCHOR-20',
        gateway_id: 5,
        kind: 'PROVISION',
        state: 'EXPIRED',
        expires_at: pastExpiry,
        created_at: new Date(Date.now() - 60_000).toISOString(),
        can_retry_provisioning: true,
        payload: { role: 'ANCHOR', zone: 'Z-NORTH' },
        result: { free_heap: 65536 },
      },
    ],
  });
  vi.spyOn(platformApi, 'devices').mockResolvedValue({
    nodes: [
      {
        node_id: 'TAG-10', role: 'WEARABLE', status: 'ONLINE', current_zone: 'Z-1',
        last_seen_ts: Date.now() - 2000, last_seq: 4, battery_v: 3.9, free_heap: 48000,
        is_simulated: false, sensor_ok: true, latest_co: 0, latest_temp: 22, latest_hum: 45,
        communication_observation_age_ms: 2000,
      },
    ],
    count: 1,
  });

  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  render(<QueryClientProvider client={client}><MemoryRouter><GatewaysPage /></MemoryRouter></QueryClientProvider>);

  // Searchable combobox filters gateways
  await userEvent.click(await screen.findByRole('combobox', { name: 'Gateway' }));
  const gwSearch = await screen.findByPlaceholderText('Filter ready gateways…');
  await userEvent.type(gwSearch, 'BETA');
  const listbox = await screen.findByRole('listbox');
  expect(within(listbox).queryByRole('option', { name: /GW-ALPHA/ })).not.toBeInTheDocument();
  await userEvent.click(within(listbox).getByRole('option', { name: /GW-BETA/ }));

  // Live TTL timer and truthful Unavailable RF metrics appear in Diagnostic Result Card
  expect(screen.getByRole('timer')).toHaveTextContent(/TTL \d+s/);
  expect(screen.getAllByText('Unavailable').length).toBeGreaterThanOrEqual(2);

  // Command History filtering by kind and opening Slide-Over Detail Drawer
  const history = screen.getByRole('region', { name: 'Command history' });
  await userEvent.click(within(history).getByRole('button', { name: 'Provisioning' }));
  expect(within(history).queryByText(/cmd-diag-live/)).not.toBeInTheDocument();
  expect(within(history).getByText(/cmd-prov-expired/)).toBeInTheDocument();

  await userEvent.click(within(history).getByRole('button', { name: 'Inspect' }));
  const drawer = await screen.findByRole('dialog');
  expect(within(drawer).getByText('Command cmd-prov-expired')).toBeVisible();
  expect(within(drawer).getByText(/"zone": "Z-NORTH"/)).toBeVisible();
});

it('filters DevicesPage via summary reporting strip and opens device quick-inspect drawer', async () => {
  const now = Date.now();
  vi.spyOn(platformApi, 'devices').mockResolvedValue({
    nodes: [
      {
        node_id: 'TAG-ONLINE-1', role: 'WEARABLE', status: 'ONLINE', current_zone: 'Z1',
        last_seen_ts: now - 3000, last_seq: 10, battery_v: 3.92, free_heap: 51200,
        is_simulated: false, sensor_ok: true, latest_co: 0, latest_temp: 24.5, latest_hum: 48,
        communication_observation_age_ms: 3000, communication_observed_at_ms: now - 3000,
      },
      {
        node_id: 'ANCHOR-OFFLINE-2', role: 'ANCHOR', status: 'OFFLINE', current_zone: 'Z2',
        last_seen_ts: now - 180000, last_seq: 4, battery_v: 0, free_heap: 0,
        is_simulated: false, sensor_ok: false, latest_co: null, latest_temp: null, latest_hum: null,
        communication_observation_age_ms: 180000, communication_observed_at_ms: now - 180000,
      },
    ],
    count: 2,
  });
  vi.spyOn(platformApi, 'gateways').mockResolvedValue({ gateways: [], discoveries: [], devices: [], commands: [] });

  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  render(<QueryClientProvider client={client}><MemoryRouter><DevicesPage /></MemoryRouter></QueryClientProvider>);

  expect(await screen.findByText('TAG-ONLINE-1')).toBeInTheDocument();
  expect(screen.getByText('ANCHOR-OFFLINE-2')).toBeInTheDocument();

  // Click Offline summary pill to filter
  const summary = screen.getByRole('region', { name: 'Active fleet reporting summary' });
  await userEvent.click(within(summary).getByRole('button', { name: /Offline/ }));
  expect(screen.getByText('ANCHOR-OFFLINE-2')).toBeInTheDocument();
  expect(screen.queryByText('TAG-ONLINE-1')).not.toBeInTheDocument();

  // Toggle Offline pill off, then inspect TAG-ONLINE-1 in SlideOverDrawer
  await userEvent.click(within(summary).getByRole('button', { name: /Offline/ }));
  await userEvent.click(await screen.findByRole('button', { name: 'Inspect TAG-ONLINE-1' }));
  const drawer = await screen.findByRole('dialog');
  expect(within(drawer).getByText('3.92 V')).toBeVisible();
  expect(within(drawer).getByText('24.5 °C')).toBeVisible();
  expect(within(drawer).getByRole('link', { name: 'Open full evidence' })).toHaveAttribute('href', '/devices/TAG-ONLINE-1');
});
