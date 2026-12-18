import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { CommissioningModal } from '../src/components/CommissioningModal';
import { ApiError, platformApi } from '../src/services/api';

vi.mock('../src/platform/PlatformContext', () => ({
  usePlatform: () => ({ selectedSiteId: 1, can: () => true }),
}));

afterEach(() => vi.restoreAllMocks());

function setupModal(props: { isOpen: boolean; onClose: () => void; preselectedDiscoveryId?: number }) {
  vi.spyOn(platformApi, 'gateways').mockResolvedValue({
    gateways: [{ id: 4, node_id: 'GW-1', site_id: 1, active: true, credentials_installed: true, credential_version: 1 }],
    discoveries: [
      { id: 10, gateway_id: 4, hardware_id: 'CHIP-A1', sender_id: 'PROV-CHIP-A1', version: 3, last_seen: '' },
      { id: 11, gateway_id: 4, hardware_id: 'CHIP-B2', sender_id: 'PROV-CHIP-B2', version: 1, last_seen: '' },
    ],
    devices: [],
    commands: [],
  });
  vi.spyOn(platformApi, 'zones').mockResolvedValue({
    zones: [
      { id: 7, code: 'Z-EAST', name: 'East Drift', zone_type: 'OPERATIONAL', description: '', is_restricted: false, is_hazardous: false, active: true, geometry: {}, site: 1 },
    ],
  });

  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter><CommissioningModal {...props} /></MemoryRouter>
    </QueryClientProvider>
  );
  return { ...view, client };
}

describe('CommissioningModal', () => {
  it('renders discovered devices and submits a wearable commissioning command', async () => {
    const commission = vi.spyOn(platformApi, 'commissionDevice').mockResolvedValue({
      command_id: 'cmd-999',
      state: 'QUEUED',
    });
    const onClose = vi.fn();

    setupModal({ isOpen: true, onClose });

    expect(await screen.findByText('Commission Discovered Hardware')).toBeInTheDocument();
    expect(await screen.findByText('Chip #CHIP-A1 (Gateway #4)')).toBeInTheDocument();

    const deviceIdInput = screen.getByPlaceholderText('e.g. WEARABLE-105');
    await userEvent.type(deviceIdInput, 'tag-miner-01');
    expect(deviceIdInput).toHaveValue('tag-miner-01');

    const submitBtn = screen.getByRole('button', { name: 'Commission Device' });
    expect(submitBtn).toBeEnabled();
    await userEvent.click(submitBtn);
    expect(await screen.findByRole('alert')).toHaveTextContent(/select the discovered hardware/);
    expect(commission).not.toHaveBeenCalled();
    await userEvent.selectOptions(screen.getByRole('combobox', { name: /Discovered Hardware/ }), '10');
    expect(submitBtn).toBeEnabled();
    await userEvent.click(submitBtn);

    await waitFor(() => expect(commission).toHaveBeenCalledOnce());
    expect(commission).toHaveBeenCalledWith({
      operation_id: expect.any(String),
      gateway_id: 4,
      discovery_id: 10,
      node_id: 'tag-miner-01',
      role: 'WEARABLE',
      zone_id: null,
      device_key: undefined,
      expected_version: 3,
    }, 1);

    expect(await screen.findByText(/Command cmd-999 · Queued/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'View command history' })).toHaveAttribute('href', '/gateways#command-history');
  });

  it('reveals installation zone requirement when ANCHOR role is selected', async () => {
    const commission = vi.spyOn(platformApi, 'commissionDevice').mockResolvedValue({
      command_id: 'cmd-anchor-1',
      state: 'QUEUED',
    });
    const onClose = vi.fn();

    setupModal({ isOpen: true, onClose, preselectedDiscoveryId: 11 });

    expect(await screen.findByText('Commission Discovered Hardware')).toBeInTheDocument();

    // Select ANCHOR role
    const roleSelect = screen.getByDisplayValue('Wearable Miner Tag');
    await userEvent.selectOptions(roleSelect, 'ANCHOR');

    // Installation zone select appears
    expect(await screen.findByRole('combobox', { name: /Installation Zone/ })).toBeInTheDocument();
    const zoneSelect = await screen.findByDisplayValue('Select Zone');
    await userEvent.selectOptions(zoneSelect, '7');

    const deviceIdInput = screen.getByPlaceholderText('e.g. WEARABLE-105');
    await userEvent.type(deviceIdInput, 'anchor-east-01');

    await userEvent.click(screen.getByRole('button', { name: 'Commission Device' }));

    await waitFor(() => expect(commission).toHaveBeenCalledOnce());
    expect(commission).toHaveBeenCalledWith({
      operation_id: expect.any(String),
      gateway_id: 4,
      discovery_id: 11,
      node_id: 'anchor-east-01',
      role: 'ANCHOR',
      zone_id: 7,
      device_key: undefined,
      expected_version: 1,
    }, 1);
  });

  it('displays error notice when commissioning API fails', async () => {
    vi.spyOn(platformApi, 'commissionDevice').mockRejectedValue(new ApiError('Hardware ID already active', 400, 'validation'));
    const onClose = vi.fn();

    setupModal({ isOpen: true, onClose });

    await userEvent.type(await screen.findByPlaceholderText('e.g. WEARABLE-105'), 'FAIL-TAG');
    await userEvent.selectOptions(await screen.findByRole('combobox', { name: /Discovered Hardware/ }), '10');
    await userEvent.click(screen.getByRole('button', { name: 'Commission Device' }));

    expect(await screen.findByText('Hardware ID already active')).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });

  it('retries the identical request after an unconfirmed submission and shows the returned state', async () => {
    const commission = vi.spyOn(platformApi, 'commissionDevice').mockRejectedValueOnce(new Error('Response lost'))
      .mockResolvedValueOnce({ command_id: 'TRACK-RETRY', state: 'DEVICE_CONFIRMED' });
    setupModal({ isOpen: true, onClose: vi.fn() });
    await screen.findByRole('option', { name: /CHIP-A1/ });
    await userEvent.selectOptions(screen.getByRole('combobox', { name: /Discovered Hardware/ }), '10');
    await userEvent.type(screen.getByPlaceholderText('e.g. WEARABLE-105'), 'TRACK-RETRY');
    await userEvent.type(screen.getByLabelText('Device Secret Key (Optional)'), 'a'.repeat(64));
    await userEvent.click(screen.getByRole('button', { name: 'Commission Device' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Retry same request' }));
    expect(commission.mock.calls[1]).toEqual(commission.mock.calls[0]);
    expect(commission.mock.calls[0][0].device_key).toBe('a'.repeat(64));
    expect(await screen.findByText(/Confirmed by device/)).toBeVisible();
    expect(screen.queryByText(/Awaiting device confirmation/)).not.toBeInTheDocument();
  });

  it('requires the technician to choose the hardware again after a stale discovery conflict', async () => {
    vi.spyOn(platformApi, 'commissionDevice').mockRejectedValue(new ApiError('Discovery changed', 409, 'conflict'));
    setupModal({ isOpen: true, onClose: vi.fn() });
    await screen.findByRole('option', { name: /CHIP-A1/ });
    const discovery = screen.getByRole('combobox', { name: /Discovered Hardware/ });
    await userEvent.selectOptions(discovery, '10');
    const deviceId = screen.getByPlaceholderText('e.g. WEARABLE-105');
    await userEvent.type(deviceId, 'TRACK-NEW');
    const submit = screen.getByRole('button', { name: 'Commission Device' });
    await userEvent.click(submit);
    await screen.findByRole('alert');
    expect(discovery).toHaveValue('');
    expect(deviceId).toHaveValue('TRACK-NEW');
    await userEvent.click(submit);
    expect(await screen.findByRole('alert')).toHaveTextContent(/select the discovered hardware/);
  });

  it('explains an invalid device secret key instead of silently blocking submission', async () => {
    const commission = vi.spyOn(platformApi, 'commissionDevice');
    setupModal({ isOpen: true, onClose: vi.fn() });
    await screen.findByRole('option', { name: /CHIP-A1/ });
    await userEvent.selectOptions(screen.getByRole('combobox', { name: /Discovered Hardware/ }), '10');
    await userEvent.type(screen.getByPlaceholderText('e.g. WEARABLE-105'), 'TAG-KEY');
    await userEvent.type(screen.getByLabelText('Device Secret Key (Optional)'), 'my-saved-password');
    await userEvent.click(screen.getByRole('button', { name: 'Commission Device' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/64 hexadecimal characters/);
    expect(commission).not.toHaveBeenCalled();
  });
});
