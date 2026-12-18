import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { SitesZonesPage } from '../src/pages/sites/SitesZonesPage';
import { buildDemoGeometry } from '../src/pages/sites/zoneSafety';
import { platformApi } from '../src/services/api';
import type { Level, NodeItem, Structure, Zone } from '../src/types';

vi.mock('../src/components/AuthGate', () => ({
  useOperatorSession: () => ({
    session: { username: 'orgadmin', authenticated: true, is_superuser: false },
  }),
}));

vi.mock('../src/platform/PlatformContext', () => ({
  usePlatform: () => ({
    selectedSiteId: 1,
    selectedSite: {
      id: 1,
      organisation: 1,
      organisation_name: 'Copperbelt Mining',
      name: 'North Shaft',
      code: 'NS-1',
      industry: 'mining',
      timezone: 'Africa/Lusaka',
      active: true,
    },
    can: (cap: string) => cap === 'manage_sites',
  }),
}));

const STRUCTURES: Structure[] = [
  { id: 10, site: 1, name: 'Main Shaft', structure_type: 'SHAFT', description: 'Primary hoisting shaft' },
];

const LEVELS: Level[] = [
  { id: 101, structure: 10, name: 'Surface Portal', sort_order: 0, description: '' },
  { id: 102, structure: 10, name: 'Level 1', sort_order: 100, description: '' },
];

const ZONES: Zone[] = [
  {
    id: 1,
    site: 1,
    level: 101,
    level_name: 'Surface Portal',
    code: 'SURFACE-PORTAL',
    name: 'Surface Portal Adit',
    zone_type: 'OPERATIONAL',
    description: 'Primary surface entry',
    is_restricted: false,
    is_hazardous: false,
    geometry: {},
    active: true,
  },
  {
    id: 2,
    site: 1,
    level: null,
    code: 'LEGACY-TUNNEL',
    name: 'Old Ventilation Drift',
    zone_type: 'VENTILATION',
    description: 'Decommissioned airway',
    is_restricted: true,
    is_hazardous: true,
    geometry: {},
    active: false,
  },
];

function renderSitesZones() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <SitesZonesPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(platformApi, 'structures').mockResolvedValue({ structures: STRUCTURES });
  vi.spyOn(platformApi, 'structureLevels').mockResolvedValue({ levels: LEVELS });
  vi.spyOn(platformApi, 'zones').mockResolvedValue({ zones: ZONES });
  vi.spyOn(platformApi, 'layout').mockResolvedValue({
    site: 1,
    version: 3,
    geometry: {
      version: 1,
      features: [{ id: 'surface-poly', properties: { zone_id: 1, label: 'Surface' } }],
    },
    updated_at: '2026-12-17T00:00:00Z',
  });
  vi.spyOn(platformApi, 'devices').mockResolvedValue({
    nodes: [
      {
        node_id: 'ANCHOR-01',
        role: 'ANCHOR',
        installation_zone: 1,
        archived: false,
        status: 'ONLINE',
        current_zone: 'SURFACE-PORTAL',
        last_seen_ts: 1000,
        last_seq: 1,
        battery_v: 4.0,
        free_heap: 50000,
        is_simulated: false,
        sensor_ok: true,
        latest_co: null,
        latest_temp: null,
        latest_hum: null,
      } as NodeItem,
    ],
    count: 1,
  });
});

describe('SitesZonesPage & spatial hierarchy', () => {
  it('displays zone metadata, inactive filter, structures and sorted levels', async () => {
    renderSitesZones();

    expect(await screen.findByText('Surface Portal Adit')).toBeVisible();
    expect(screen.getByText('Primary surface entry')).toBeVisible();
    expect(screen.getByText('Main Shaft')).toBeVisible();
    expect(screen.queryByText('Old Ventilation Drift')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'All' }));
    expect(screen.getByText('Old Ventilation Drift')).toBeVisible();
    const zoneCard = screen.getByText('Old Ventilation Drift').closest('li')!;
    expect(within(zoneCard).getByText('Inactive')).toBeVisible();
    expect(within(zoneCard).getByText('Restricted')).toBeVisible();
    expect(within(zoneCard).getByText('Hazard')).toBeVisible();
  });

  it('shows UTF-8 byte counter warning and creates structure, level, and zone', async () => {
    const createStructure = vi.spyOn(platformApi, 'createStructure').mockResolvedValue({
      id: 11,
      site: 1,
      name: 'South Decline',
      structure_type: 'DECLINE',
      description: '',
    });
    const createLevel = vi.spyOn(platformApi, 'createLevel').mockResolvedValue({
      id: 103,
      structure: 10,
      name: 'Level 2',
      sort_order: 200,
      description: '',
    });
    const createZone = vi.spyOn(platformApi, 'createZone').mockResolvedValue({
      ...ZONES[0],
      id: 3,
      code: 'VERY_LONG_ZONE_CODE_OVER_23_BYTES',
      name: 'Deep Chamber',
      level: 102,
    });

    renderSitesZones();
    await screen.findByText('Surface Portal Adit');

    await userEvent.click(screen.getByRole('button', { name: 'Add structure' }));
    const structDialog = await screen.findByRole('dialog');
    await userEvent.type(within(structDialog).getByLabelText(/Structure Name/), 'South Decline');
    await userEvent.selectOptions(within(structDialog).getByLabelText(/Structure Type/), 'DECLINE');
    await userEvent.click(within(structDialog).getByRole('button', { name: 'Save Structure' }));
    await waitFor(() => expect(createStructure).toHaveBeenCalledWith(1, {
      name: 'South Decline',
      structure_type: 'DECLINE',
      description: '',
    }));

    await userEvent.click(screen.getByRole('button', { name: 'Level' }));
    const levelDialog = await screen.findByRole('dialog');
    await userEvent.type(within(levelDialog).getByLabelText(/Level Name/), 'Level 2');
    await userEvent.clear(within(levelDialog).getByLabelText(/Depth Sort Order/));
    await userEvent.type(within(levelDialog).getByLabelText(/Depth Sort Order/), '200');
    await userEvent.click(within(levelDialog).getByRole('button', { name: 'Save Level' }));
    await waitFor(() =>
      expect(createLevel).toHaveBeenCalledWith(10, 1, { name: 'Level 2', sort_order: 200, description: '' }),
    );

    await userEvent.click(screen.getByRole('button', { name: 'Add zone' }));
    const zoneDialog = await screen.findByRole('dialog');
    await userEvent.type(within(zoneDialog).getByLabelText(/Zone Code/), 'VERY_LONG_ZONE_CODE_OVER_23_BYTES');
    expect(within(zoneDialog).getByText(/Exceeds anchor firmware 23-byte limit/)).toBeVisible();
    await userEvent.type(within(zoneDialog).getByLabelText(/Zone Name/), 'Deep Chamber');
    await userEvent.selectOptions(within(zoneDialog).getByLabelText(/Structure Level/), '102');
    await userEvent.click(within(zoneDialog).getByRole('button', { name: 'Save Zone' }));
    await waitFor(() =>
      expect(createZone).toHaveBeenCalledWith(
        1,
        expect.objectContaining({
          code: 'VERY_LONG_ZONE_CODE_OVER_23_BYTES',
          name: 'Deep Chamber',
          level: 102,
          active: true,
        }),
      ),
    );
  });

  it('requires safety impact confirmation when renaming code or deactivating a zone referenced by an anchor', async () => {
    const updateZone = vi.spyOn(platformApi, 'updateZone').mockResolvedValue({
      ...ZONES[0],
      active: false,
    });

    renderSitesZones();
    await screen.findByText('Surface Portal Adit');

    await userEvent.click(screen.getByRole('button', { name: 'Edit' }));
    const drawer = await screen.findByRole('dialog');

    await userEvent.click(within(drawer).getByLabelText(/Zone Active/));
    expect(within(drawer).getByRole('alert')).toHaveTextContent(/ANCHOR-01/);
    const saveBtn = within(drawer).getByRole('button', { name: 'Save Zone Changes' });
    expect(saveBtn).toBeDisabled();

    await userEvent.click(within(drawer).getByLabelText(/I understand the live location and layout impact/));
    expect(saveBtn).toBeEnabled();
    await userEvent.click(saveBtn);

    await waitFor(() =>
      expect(updateZone).toHaveBeenCalledWith(
        1,
        expect.objectContaining({ active: false }),
        1,
      ),
    );
  });

  it('surfaces real backend validation errors in role=alert and builds valid demo geometry without orphan zone_code', async () => {
    vi.spyOn(platformApi, 'createZone').mockRejectedValue(new Error('Zone code already exists.'));
    renderSitesZones();
    await screen.findByText('Surface Portal Adit');

    await userEvent.click(screen.getByRole('button', { name: 'Add zone' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.type(within(dialog).getByLabelText(/Zone Code/), 'SURFACE-PORTAL');
    await userEvent.type(within(dialog).getByLabelText(/Zone Name/), 'Duplicate');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Save Zone' }));

    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Zone code already exists.');

    const demo = buildDemoGeometry(ZONES);
    expect(demo.boundCount).toBe(1);
    for (const feature of demo.geometry.features) {
      expect(feature).not.toHaveProperty('zone_code');
    }
    const surfaceFeature = demo.geometry.features.find((f) => f.id === 'surface-portal') as {
      properties?: { zone_id?: number };
    };
    expect(surfaceFeature?.properties?.zone_id).toBe(1);
  });
});
