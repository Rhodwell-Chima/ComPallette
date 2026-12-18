import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { DashboardPage } from '../src/pages/DashboardPage';
import { EnvironmentalPage } from '../src/pages/environment/EnvironmentalPage';
import { PersonnelPage } from '../src/pages/personnel/PersonnelPage';
import { GatewayDetailWorkspace } from '../src/pages/infrastructure/GatewayDetailWorkspace';
import { CommissioningModal } from '../src/components/CommissioningModal';
import { AlertSessionProvider } from '../src/platform/AlertSessionContext';
import { platformApi } from '../src/services/api';
import type { EnhancedDashboardData, PersonnelItem } from '../src/types';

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
    sites: [
      {
        id: 1,
        organisation: 1,
        organisation_name: 'Copperbelt Mining',
        name: 'North Shaft',
        code: 'NS-1',
        industry: 'mining',
        timezone: 'Africa/Lusaka',
        active: true,
      },
    ],
    can: () => true,
  }),
}));

function renderWithQuery(ui: React.ReactElement, initialEntries = ['/']) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  return {
    client,
    ...render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={initialEntries}>
          <AlertSessionProvider>{ui}</AlertSessionProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  };
}

beforeEach(() => {
  vi.restoreAllMocks();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('P2.11 Operational Polish & Telemetry Coverage', () => {
  it('switches EnvironmentalPage to All site readings ledger, calls readings without stream key, and returns via Open stream', async () => {
    vi.spyOn(platformApi, 'environment').mockResolvedValue({
      channels: [
        {
          key: 'co_ppm:N1',
          measurement_key: 'co_ppm',
          display_name: 'CO stream',
          unit: 'ppm',
          latest_value: 14,
          latest_at: 1700000000000,
          node_id: 'N1',
          zone: 'LEVEL-1',
          sensor_ok: true,
        },
      ],
      readings: [],
    });

    const readingsSpy = vi.spyOn(platformApi, 'readings').mockImplementation(async (_siteId, key) => {
      if (!key) {
        return {
          readings: [
            {
              id: 501,
              node_id: 'N1',
              measurement_key: 'co_ppm',
              value: 14,
              unit: 'ppm',
              received_at: 1700000000000,
              zone: 'LEVEL-1',
              quality: { valid: true, warming: false, gas_valid: true },
            },
            {
              id: 502,
              node_id: 'N2',
              measurement_key: 'temperature_c',
              value: 26.4,
              unit: '°C',
              received_at: 1700000060000,
              zone: '',
              quality: { valid: true, warming: false, gas_valid: null },
            },
          ],
          total: 2,
          page: 1,
          page_size: 20,
          total_pages: 1,
        };
      }
      return {
        readings: [
          {
            id: 501,
            node_id: 'N1',
            measurement_key: 'co_ppm',
            value: 14,
            unit: 'ppm',
            received_at: 1700000000000,
            zone: 'LEVEL-1',
          },
        ],
        total: 1,
        page: 1,
        page_size: 25,
        total_pages: 1,
      };
    });

    renderWithQuery(<EnvironmentalPage />);
    await screen.findByRole('heading', { name: 'Measurement streams' });

    await userEvent.click(screen.getByRole('button', { name: 'All site readings' }));

    expect(await screen.findByRole('heading', { name: 'All site readings ledger' })).toBeVisible();
    await waitFor(() =>
      expect(readingsSpy).toHaveBeenCalledWith(1, undefined, { page: 1, page_size: 20 }, expect.anything()),
    );
    expect(screen.getByText('14 ppm')).toBeVisible();
    expect(screen.getByText('26.4 °C')).toBeVisible();

    await userEvent.click(screen.getByRole('button', { name: 'Open stream' }));
    expect(await screen.findByRole('heading', { name: 'Measurement streams' })).toBeVisible();
  });

  it('renders DashboardPage system advisories, severity breakdown pills, and aggregation note, while staying clean when absent', async () => {
    const dashboardSpy = vi.spyOn(platformApi, 'dashboard').mockResolvedValue({
      site: {
        id: 1,
        organisation: 1,
        organisation_name: 'Copperbelt Mining',
        name: 'North Shaft',
        code: 'NS-1',
        industry: 'mining',
        timezone: 'Africa/Lusaka',
        active: true,
      },
      snapshot_at: 1700000000000,
      aggregation: '15-minute rollups of validated gateway packets.',
      metrics: {
        online_personnel: 4,
        tracked_assets: 2,
        active_alerts: 3,
        critical_alerts: 1,
        online_devices: 6,
        stale_or_offline_devices: 1,
      },
      alerts: [],
      environment: [],
      activity: [],
      charts: {
        primary_timeline: [],
        zone_occupancy: [],
        severity_breakdown: [
          { label: 'CRITICAL', count: 1, color: '#ef4444' },
          { label: 'WARNING', count: 2, color: '#f59e0b' },
        ],
      },
      system_notifications: [
        {
          id: 'notif-1',
          severity: 'WARNING',
          title: 'Gateway credential rotation due',
          message: 'GW-EAST credential age exceeds 80 days.',
          timestamp: 1700000000000,
          action_required: true,
          action_label: 'Inspect gateway',
          action_route: '/gateways',
        },
      ],
    } as EnhancedDashboardData);

    const { unmount } = renderWithQuery(<DashboardPage />);

    const advisoryRegion = await screen.findByRole('region', { name: 'System advisories' });
    expect(within(advisoryRegion).getByText('Gateway credential rotation due')).toBeVisible();
    expect(within(advisoryRegion).getByRole('link', { name: /Inspect gateway/i })).toHaveAttribute('href', '/gateways');

    const critLink = screen.getByRole('link', { name: 'CRITICAL: 1' });
    expect(critLink).toHaveAttribute('href', '/alerts?severity=CRITICAL');
    expect(screen.getByText('15-minute rollups of validated gateway packets.')).toBeVisible();

    unmount();

    dashboardSpy.mockResolvedValue({
      site: { id: 1, name: 'North Shaft', timezone: 'Africa/Lusaka' },
      alerts: [],
      metrics: {},
      environment: [],
      activity: [],
    } as unknown as EnhancedDashboardData);

    renderWithQuery(<DashboardPage />);
    await screen.findByRole('heading', { name: 'Unresolved incidents' });
    expect(screen.queryByRole('region', { name: 'System advisories' })).not.toBeInTheDocument();
  });

  it('reveals archived personnel in PersonnelPage via Visibility filter and View archived records CTA', async () => {
    const personnelRecords: PersonnelItem[] = [
      {
        id: 11,
        identifier: 'EMP-011',
        display_name: 'Former Crew Lead',
        role: 'MINER',
        team: 'Alpha',
        status: 'ACTIVE',
        archived: true,
      },
    ];
    vi.spyOn(platformApi, 'personnel').mockResolvedValue({
      personnel: personnelRecords,
      count: 1,
      operational_roles: [{ value: 'MINER', label: 'Miner' }],
    });

    renderWithQuery(<PersonnelPage />);

    expect(await screen.findByText('No people on the current roster')).toBeVisible();
    expect(screen.queryByText('Former Crew Lead')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'View archived records' }));
    expect(await screen.findByText('Former Crew Lead')).toBeVisible();
    expect(screen.getByText('Archived')).toBeVisible();
    expect(screen.getByText(/1 archived/)).toBeVisible();
  });

  it('displays Beacon metadata payload preview in GatewayDetailWorkspace and CommissioningModal only when payload is non-empty', async () => {
    const { unmount } = renderWithQuery(
      <GatewayDetailWorkspace
        site={1}
        selectedGateway={{ id: 4, node_id: 'GW-1', site_id: 1, active: true, credential_version: 1, credentials_installed: true }}
        readyGateways={[{ id: 4, node_id: 'GW-1', site_id: 1, active: true, credential_version: 1, credentials_installed: true }]}
        devices={[]}
        discoveries={[
          {
            id: 10,
            gateway_id: 4,
            hardware_id: 'CHIP-A1',
            sender_id: 'PROV-A1',
            last_seen: '',
            version: 1,
            payload: { fw_rev: '2.4.1', rssi_dbm: -64 },
          },
          {
            id: 11,
            gateway_id: 4,
            hardware_id: 'CHIP-EMPTY',
            sender_id: 'PROV-EMPTY',
            last_seen: '',
            version: 1,
            payload: {},
          },
        ]}
        commands={[]}
        nodeMap={new Map()}
        diagnosticGateway=""
        onDiagnosticGatewayChange={vi.fn()}
        diagnosticNode=""
        onDiagnosticNodeChange={vi.fn()}
        diagnosticError={null}
        blocked={false}
        onGatewayAction={vi.fn()}
        onRunDiagnostic={vi.fn()}
        onCommissionDiscovery={vi.fn()}
      />,
    );

    const summaries = screen.getAllByText('Beacon metadata');
    expect(summaries).toHaveLength(1);
    expect(screen.getByText('fw_rev')).toBeInTheDocument();
    expect(screen.getByText('2.4.1')).toBeInTheDocument();
    expect(screen.getByText('-64')).toBeInTheDocument();

    unmount();

    vi.spyOn(platformApi, 'gateways').mockResolvedValue({
      gateways: [{ id: 4, node_id: 'GW-1', site_id: 1, active: true, credentials_installed: true, credential_version: 1 }],
      discoveries: [
        {
          id: 10,
          gateway_id: 4,
          hardware_id: 'CHIP-A1',
          sender_id: 'PROV-A1',
          version: 1,
          last_seen: '',
          payload: { board_rev: 'rev-c' },
        },
      ],
      devices: [],
      commands: [],
    });
    vi.spyOn(platformApi, 'zones').mockResolvedValue({ zones: [] });

    renderWithQuery(<CommissioningModal isOpen onClose={vi.fn()} preselectedDiscoveryId={10} />);

    expect(await screen.findByText('Beacon metadata')).toBeInTheDocument();
    expect(screen.getByText('board_rev')).toBeInTheDocument();
    expect(screen.getByText('rev-c')).toBeInTheDocument();
  });
});
