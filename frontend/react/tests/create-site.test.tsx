import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { SitesZonesPage } from '../src/pages/sites/SitesZonesPage';
import { platformApi } from '../src/services/api';
import type { Organisation, SiteMembership } from '../src/types';

let mockSuperuser = false;
let mockUsername = 'orgadmin';
let mockCapabilities = new Set(['manage_sites', 'manage_users']);
let mockOrganisations: Organisation[] = [
  { id: 1, name: 'Copperbelt Mining', slug: 'copperbelt', industry: 'mining', active: true },
];
const mockSetSelectedSiteId = vi.fn();

vi.mock('../src/components/AuthGate', () => ({
  useOperatorSession: () => ({
    session: { username: mockUsername, authenticated: true, is_superuser: mockSuperuser },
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
    organisations: mockOrganisations,
    setSelectedSiteId: mockSetSelectedSiteId,
    can: (cap: string) => mockCapabilities.has(cap),
  }),
}));

function renderPage(client?: QueryClient) {
  const qc =
    client ??
    new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
    });
  return {
    client: qc,
    ...render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <SitesZonesPage />
        </MemoryRouter>
      </QueryClientProvider>,
    ),
  };
}

const ORG_WIDE_MEMBERSHIPS: SiteMembership[] = [
  {
    id: 1,
    user: 10,
    username: 'orgadmin',
    organisation: 1,
    organisation_name: 'Copperbelt Mining',
    site: null,
    role: 'ORG_ADMIN',
    active: true,
  },
];

beforeEach(() => {
  vi.restoreAllMocks();
  mockSuperuser = false;
  mockUsername = 'orgadmin';
  mockCapabilities = new Set(['manage_sites', 'manage_users']);
  mockOrganisations = [{ id: 1, name: 'Copperbelt Mining', slug: 'copperbelt', industry: 'mining', active: true }];
  mockSetSelectedSiteId.mockReset();

  vi.spyOn(platformApi, 'structures').mockResolvedValue({ structures: [] });
  vi.spyOn(platformApi, 'zones').mockResolvedValue({ zones: [] });
  vi.spyOn(platformApi, 'layout').mockResolvedValue({
    site: 1,
    version: 1,
    geometry: { version: 1, features: [] },
    updated_at: '2026-12-17T00:00:00Z',
  });
  vi.spyOn(platformApi, 'devices').mockResolvedValue({ nodes: [] });
  vi.spyOn(platformApi, 'memberships').mockResolvedValue({ memberships: ORG_WIDE_MEMBERSHIPS });
  vi.spyOn(platformApi, 'presets').mockResolvedValue({
    presets: [
      {
        id: 'mining',
        label: 'Mining',
        terminology: {},
        suggested_measurements: ['ch4_ppm', 'co_ppm', 'o2_pct'],
        notice: 'Gas calibration must match underground threshold profiles.',
      },
      {
        id: 'generic',
        label: 'General GPS-denied environment',
        terminology: {},
        suggested_measurements: ['temp_c', 'humidity_pct'],
        notice: '',
      },
    ],
  });
});

describe('CreateSiteModal & ORG_ADMIN gating', () => {
  it('hides New Site for VIEWER and site-scoped SITE_ADMIN without org-wide ORG_ADMIN', async () => {
    mockCapabilities = new Set();
    const { unmount } = renderPage();
    await screen.findByText(/No structures configured yet/i);
    expect(screen.queryByRole('button', { name: /New Site/i })).not.toBeInTheDocument();
    unmount();

    mockCapabilities = new Set(['manage_sites']);
    mockUsername = 'site_only_admin';
    vi.spyOn(platformApi, 'memberships').mockResolvedValue({
      memberships: [
        {
          id: 2,
          user: 15,
          username: 'site_only_admin',
          organisation: 1,
          organisation_name: 'Copperbelt Mining',
          site: 1,
          site_name: 'North Shaft',
          role: 'SITE_ADMIN',
          active: true,
        },
      ],
    });
    renderPage();
    await screen.findByText(/No structures configured yet/i);
    expect(screen.queryByRole('button', { name: /New Site/i })).not.toBeInTheDocument();
  });

  it('creates a site under an active organisation, invalidates platform-bootstrap, and offers Switch CTA', async () => {
    const createSite = vi.spyOn(platformApi, 'createSite').mockResolvedValue({
      id: 2,
      organisation: 1,
      organisation_name: 'Copperbelt Mining',
      name: 'East Decline Portal',
      code: 'EDP-02',
      industry: 'mining',
      timezone: 'Africa/Lusaka',
      active: true,
    });

    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
    });
    const invalidateSpy = vi.spyOn(qc, 'invalidateQueries');

    renderPage(qc);
    const newSiteBtn = await screen.findByRole('button', { name: /New Site/i });
    await userEvent.click(newSiteBtn);

    const dialog = await screen.findByRole('dialog');
    expect(await within(dialog).findByText('ch4_ppm')).toBeVisible();
    expect(within(dialog).getByRole('note')).toHaveTextContent(/Gas calibration/i);

    await userEvent.type(within(dialog).getByLabelText(/Site Name/), 'East Decline Portal');
    await userEvent.type(within(dialog).getByLabelText(/Site Code/), 'edp-02');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create Site' }));

    await waitFor(() =>
      expect(createSite).toHaveBeenCalledWith(
        {
          organisation: 1,
          name: 'East Decline Portal',
          code: 'EDP-02',
          industry: 'mining',
          timezone: 'Africa/Lusaka',
        },
        1,
      ),
    );
    await waitFor(() =>
      expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: ['platform-bootstrap'] }),
    );

    const switchBtn = await screen.findByRole('button', { name: 'Switch to East Decline Portal' });
    await userEvent.click(switchBtn);
    expect(mockSetSelectedSiteId).toHaveBeenCalledWith(2);
  });

  it('shows New Site for superusers even without loading memberships', async () => {
    mockSuperuser = true;
    const membershipsSpy = vi.spyOn(platformApi, 'memberships');
    renderPage();

    expect(await screen.findByRole('button', { name: /New Site/i })).toBeVisible();
    expect(membershipsSpy).not.toHaveBeenCalled();
  });
});
