import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { SiteProfileTab } from '../src/pages/settings/SiteProfileTab';
import { ApiError, platformApi } from '../src/services/api';
import type { Site } from '../src/types';

const SITE: Site = {
  id: 1,
  organisation: 1,
  organisation_name: 'Copperbelt Mining',
  name: 'North Shaft',
  code: 'NS-1',
  industry: 'generic',
  timezone: 'Africa/Lusaka',
  active: true,
};

vi.mock('../src/platform/PlatformContext', () => ({
  usePlatform: () => ({
    selectedSiteId: 1,
    selectedSite: SITE,
    can: (cap: string) => cap === 'manage_sites',
  }),
}));

function renderSiteProfile() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <SiteProfileTab />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.spyOn(platformApi, 'siteDetail').mockResolvedValue(SITE);
  vi.spyOn(platformApi, 'presets').mockResolvedValue({
    presets: [
      {
        id: 'generic',
        label: 'General GPS-denied environment',
        terminology: { personnel: 'Personnel', zone: 'Zone' },
        suggested_measurements: [],
      },
      {
        id: 'mining',
        label: 'Mining',
        terminology: { personnel: 'Personnel', zone: 'Zone' },
        suggested_measurements: ['co_ppm', 'temperature_c', 'humidity_pct'],
        notice: 'Suggestions only. No thresholds, devices or location inference are enabled.',
      },
    ],
  });
});

describe('SiteProfileTab presets and truthful controls', () => {
  it('loads backend presets, displays notice verbatim, and omits unpersisted units and shift controls', async () => {
    renderSiteProfile();

    const presetSelect = await screen.findByRole('combobox', { name: 'Environment Preset' });
    await waitFor(() =>
      expect(within(presetSelect).getByRole('option', { name: 'Mining' })).toBeInTheDocument(),
    );

    expect(screen.queryByText(/Confined Space Tunnels/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Operational Shift Windows/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Units of Measurement/i)).not.toBeInTheDocument();

    await userEvent.selectOptions(presetSelect, 'mining');
    expect(screen.getByText('co_ppm')).toBeVisible();
    expect(
      screen.getByText('Suggestions only. No thresholds, devices or location inference are enabled.'),
    ).toBeVisible();

    const updateSite = vi.spyOn(platformApi, 'updateSite').mockResolvedValue({
      ...SITE,
      industry: 'mining',
    });
    await userEvent.click(screen.getByRole('button', { name: 'Save Site Profile' }));

    await waitFor(() =>
      expect(updateSite).toHaveBeenCalledWith(1, {
        name: 'North Shaft',
        industry: 'mining',
        timezone: 'Africa/Lusaka',
      }),
    );
  });

  it('requires confirmation modal before setting active=false and surfaces real backend errors', async () => {
    const updateSite = vi
      .spyOn(platformApi, 'updateSite')
      .mockRejectedValueOnce(new ApiError('Ensure industry is <= 40 characters.', 400, 'validation'));

    renderSiteProfile();
    await screen.findByText('Site Profile & Localization');

    await userEvent.click(screen.getByRole('button', { name: /Deactivate site/ }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByRole('alert')).toHaveTextContent(/removes it from all operator permitted-site lists/i);
    await userEvent.click(within(dialog).getByRole('button', { name: 'Confirm Deactivation' }));

    await waitFor(() => expect(updateSite).toHaveBeenCalledWith(1, { active: false }));
    expect(await within(dialog).findByText('Ensure industry is <= 40 characters.')).toBeVisible();
  });
});
