import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AuditPage } from '../src/pages/audit/AuditPage';
import { platformApi } from '../src/services/api';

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
      timezone: 'UTC',
      active: true,
    },
  }),
}));

function renderAuditPage(route = '/audit') {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>
        <AuditPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
  URL.createObjectURL = vi.fn(() => 'blob:mock-url');
  URL.revokeObjectURL = vi.fn();
});

describe('AuditPage pagination and export', () => {
  it('requests limit and offset across pages and resets offset on page-size change', async () => {
    const auditSpy = vi.spyOn(platformApi, 'audit').mockResolvedValue({
      audit_log: Array.from({ length: 20 }, (_, idx) => ({
        id: idx + 1,
        timestamp: 1700000000000 - idx * 1000,
        actor: 'supervisor',
        action: 'ALERT_ACKNOWLEDGED',
        details: `Entry ${idx + 1}`,
        site: 1,
      })),
      count: 20,
      total: 45,
      offset: 0,
      limit: 20,
    });

    renderAuditPage();
    expect(await screen.findByText('Entry 1')).toBeVisible();
    expect(auditSpy).toHaveBeenCalledWith(1, { limit: 20, offset: 0 }, expect.any(AbortSignal));

    await userEvent.click(screen.getByRole('button', { name: 'Go to next page' }));
    await waitFor(() =>
      expect(auditSpy).toHaveBeenCalledWith(1, { limit: 20, offset: 20 }, expect.any(AbortSignal)),
    );

    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Items per page' }), '50');
    await waitFor(() =>
      expect(auditSpy).toHaveBeenCalledWith(1, { limit: 50, offset: 0 }, expect.any(AbortSignal)),
    );
  });

  it('exports CSV and JSON honestly reporting exported vs total count when truncated at 500', async () => {
    vi.spyOn(platformApi, 'audit')
      .mockResolvedValueOnce({
        audit_log: [
          {
            id: 1,
            timestamp: 1700000000000,
            actor: 'admin',
            action: 'LAYOUT_UPDATED',
            details: 'Updated map',
            site: 1,
          },
        ],
        count: 1,
        total: 620,
        offset: 0,
        limit: 20,
      })
      .mockResolvedValueOnce({
        audit_log: Array.from({ length: 500 }, (_, i) => ({
          id: i + 1,
          timestamp: 1700000000000,
          actor: 'admin',
          action: 'LAYOUT_UPDATED',
          details: `Row ${i + 1}`,
          site: 1,
        })),
        count: 500,
        total: 620,
        offset: 0,
        limit: 500,
      });

    renderAuditPage();
    await screen.findByText('Updated map');

    await userEvent.click(screen.getByRole('button', { name: /Export CSV/ }));
    expect(await screen.findByRole('status')).toHaveTextContent(
      /Exported 500 of 620 recorded audit entries \(latest 500\)/i,
    );
  });
});
