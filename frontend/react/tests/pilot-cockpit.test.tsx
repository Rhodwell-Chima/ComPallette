import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { cloneElement } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { QueryClient, QueryClientProvider, focusManager } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { AlertsPage } from '../src/pages/AlertsPage';
import { DashboardPage } from '../src/pages/DashboardPage';
import { WorkerProgress } from '../src/pages/GatewaysPage';
import { IncidentLink } from '../src/platform/Navbar';
import { AlertSessionProvider } from '../src/platform/AlertSessionContext';
import { ApiError, invalidateOperatorRequests, platformApi, restoreOperatorSite, revokeOperatorSite } from '../src/services/api';
import type { AlertItem, EnhancedDashboardData } from '../src/types';
import type { WorkerSnapshot } from '../src/services/platformContracts';

let site = 1;
vi.mock('../src/platform/PlatformContext', () => ({ usePlatform: () => ({
  selectedSiteId: site, selectedSite: { id: site, timezone: 'Africa/Lusaka', name: `Site ${site}` }, can: () => true,
}) }));
const incident = (id: number) => ({ id, node_id: `NODE-${id}`, alert_code: `ALARM-${id}`,
  severity: 'CRITICAL', status: 'NEW', created_at: 1700000000000, trigger_value: 0,
  investigation_notes: '', resolution_notes: '', zone: 'ZONE-A' }) as AlertItem;
const response = (...ids: number[]) => ({ alerts: ids.map(incident), count: ids.length });
const clients: QueryClient[] = [];
function mount(content = <AlertsPage />, path = '/alerts') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  clients.push(client);
  const tree = () => <QueryClientProvider client={client}><MemoryRouter initialEntries={[path]}>
    <AlertSessionProvider>{cloneElement(content)}</AlertSessionProvider>
  </MemoryRouter></QueryClientProvider>;
  const view = render(tree());
  return { ...view, client, redraw: () => view.rerender(tree()) };
}
const flush = () => act(async () => { await vi.advanceTimersByTimeAsync(1); });
beforeEach(() => { site = 1; invalidateOperatorRequests(); focusManager.setFocused(true); });
afterEach(() => { for (const client of clients.splice(0)) client.clear(); vi.useRealTimers(); vi.restoreAllMocks(); invalidateOperatorRequests(); focusManager.setFocused(undefined); });

describe('pilot incident refresh', () => {
  it('closes resolution confirmation when a refresh replaces the selected incident', async () => {
    vi.spyOn(platformApi, 'alerts').mockResolvedValue(response(1, 2));
    const resolve = vi.spyOn(platformApi, 'resolveAlert').mockResolvedValue();
    const { client } = mount();
    fireEvent.click(await screen.findByRole('button', { name: 'Resolve' }));
    const dialog = screen.getByRole('dialog', { name: 'Resolve alert #1' });
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Resolution notes' }), {
      target: { value: 'Notes for incident one' },
    });

    await act(async () => { client.setQueryData(['alerts', 1, 'ALL'], response(2)); });
    const detail = within(await screen.findByRole('region', { name: 'Selected incident' }));
    expect(await detail.findByRole('heading', { name: 'ALARM-2' })).toBeVisible();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(detail.getByRole('textbox', { name: 'Investigation / resolution notes' })).toHaveValue('');
    expect(resolve).not.toHaveBeenCalled();
  });

  it('keeps a delayed unresolved SOS actionable and shows severity separately from workflow status', async () => {
    const sos = {
      ...incident(1), alert_code: 'PANIC_SOS', captured_at_ms: 1699998200000,
      authenticated: true, time_quality: 'TRUSTED', clock_quality: 'SIGNED_SYNC',
      observation_age_ms: 1800000, is_current: false,
    } as AlertItem;
    vi.spyOn(platformApi, 'alerts').mockResolvedValue({ alerts: [sos], count: 1 });
    const acknowledge = vi.spyOn(platformApi, 'acknowledgeAlert').mockResolvedValue();
    mount();

    const detail = within(await screen.findByRole('region', { name: 'Selected incident' }));
    expect(detail.getByRole('heading', { name: 'PANIC_SOS' })).toBeVisible();
    expect(detail.getByText('CRITICAL', { exact: true })).toHaveClass('critical');
    expect(detail.getByText('NEW', { exact: true })).toHaveClass('neutral');
    expect(detail.getByText(/Historical observation.*Captured/)).toBeVisible();
    expect(detail.getByText('Recorded by server')).toBeVisible();
    const action = detail.getByRole('button', { name: 'Acknowledge' });
    expect(action).toBeEnabled();
    fireEvent.click(action);
    await screen.findByText('Acknowledgement succeeded for alert #1.');
    expect(acknowledge).toHaveBeenCalledOnce();
    expect(acknowledge).toHaveBeenCalledWith(1);
  });

  it('polls every five foreground seconds, preserves drafts and the successful timestamp on failure, then recovers', async () => {
    vi.useFakeTimers();
    const fetch = vi.spyOn(platformApi, 'alerts').mockResolvedValue(response(1));
    mount(); await flush();
    fireEvent.change(screen.getByLabelText('Investigation / resolution notes'), { target: { value: 'Keep my handover' } });
    const timestamp = screen.getByText(/Last successful incident refresh/).querySelector('time')!.dateTime;
    await act(async () => { await vi.advanceTimersByTimeAsync(4998); });
    expect(fetch).toHaveBeenCalledTimes(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(2); });
    expect(fetch).toHaveBeenCalledTimes(2);
    const latest = screen.getByText(/Last successful incident refresh/).querySelector('time')!.dateTime;
    expect(latest).not.toBe(timestamp);
    fetch.mockRejectedValue(new ApiError('Offline', 0, 'unavailable'));
    await act(async () => { await vi.advanceTimersByTimeAsync(5001); });
    expect(screen.getByText(/Refresh failed. Showing previously loaded alerts/)).toBeInTheDocument();
    expect(screen.getByText(/Last successful incident refresh/).querySelector('time')!.dateTime).toBe(latest);
    expect(screen.getByLabelText('Investigation / resolution notes')).toHaveValue('Keep my handover');
    fetch.mockResolvedValue(response(1, 2));
    await act(async () => { await vi.advanceTimersByTimeAsync(5001); });
    expect(screen.queryByText(/Refresh failed. Showing previously loaded alerts/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /ALARM-2/ })).toBeInTheDocument();
    expect(fetch.mock.calls[0][3]).toBeInstanceOf(AbortSignal);
    focusManager.setFocused(false);
    const count = fetch.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(15000); });
    expect(fetch).toHaveBeenCalledTimes(count);
  });

  it('hides a cached incident and stops interval polling after a list 403', async () => {
    vi.useFakeTimers();
    const fetch = vi.spyOn(platformApi, 'alerts').mockResolvedValue(response(1));
    const view = mount(); await flush();
    fetch.mockRejectedValue(new ApiError('Denied', 403, 'forbidden'));
    await act(async () => { await view.client.refetchQueries({ queryKey: ['alerts', 1] }); }); await flush();
    expect(screen.queryByRole('button', { name: /ALARM-1/ })).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Investigation / resolution notes')).not.toBeInTheDocument();
    expect(screen.getByText(/Incident data is outside your access/)).toBeInTheDocument();
    const count = fetch.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(20000); });
    expect(fetch).toHaveBeenCalledTimes(count);
  });

  it('does not display cached detail after its own 404 or revoke another listed incident', async () => {
    vi.useFakeTimers();
    vi.spyOn(platformApi, 'alerts').mockResolvedValue(response(1));
    const detail = vi.spyOn(platformApi, 'alertDetail').mockResolvedValue(incident(77));
    const view = mount(<AlertsPage />, '/alerts?alert=77&review=1'); await flush(); await flush();
    expect(screen.getByRole('heading', { name: 'ALARM-77' })).toBeInTheDocument();
    detail.mockRejectedValue(new ApiError('Not found', 404, 'validation'));
    await act(async () => { await view.client.refetchQueries({ queryKey: ['alerts', 1, 'detail'] }); }); await flush();
    expect(screen.queryByRole('heading', { name: 'ALARM-77' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /ALARM-1/ })).toBeInTheDocument();
  });

  it('refreshes the dashboard incident-bearing snapshot at five seconds', async () => {
    vi.useFakeTimers();
    const fetch = vi.spyOn(platformApi, 'dashboard').mockResolvedValue({ site: { id: 1 }, alerts: [], metrics: {} } as EnhancedDashboardData);
    mount(<DashboardPage />); await flush();
    expect(screen.getByText(/Last successful refresh/)).toBeInTheDocument();
    await act(async () => { await vi.advanceTimersByTimeAsync(5001); });
    expect(fetch).toHaveBeenCalledTimes(2);
  });
});

describe('one persistent incident announcer', () => {
  it('caps spoken detail at three incident identities while retaining the total arrival count', async () => {
    vi.useFakeTimers();
    vi.spyOn(platformApi, 'alerts').mockResolvedValue(response(1));
    const view = mount(<IncidentLink />); await flush();
    await act(async () => { view.client.setQueryData(['alerts', 1, 'NEW'], response(2, 3, 4, 5, 6)); }); await flush();
    const live = screen.getByRole('status', { name: 'New incidents' });
    expect(live).toHaveTextContent('5 new incidents received: #2 ALARM-2, #3 ALARM-3, #4 ALARM-4. 2 more in the incident queue.');
    expect(live).not.toHaveTextContent('ALARM-5');
  });
  it('baselines load and site switches, announces same-count arrivals once, and ignores reordering and failed retries', async () => {
    vi.useFakeTimers();
    const fetch = vi.spyOn(platformApi, 'alerts').mockResolvedValue(response(1, 2));
    const view = mount(<IncidentLink />); await flush();
    const live = screen.getByRole('status', { name: 'New incidents' });
    expect(live).toBeEmptyDOMElement();
    let changes = 0;
    const observer = new MutationObserver(() => { changes += 1; });
    observer.observe(live, { childList: true, subtree: true, characterData: true });
    await act(async () => { view.client.setQueryData(['alerts', 1, 'NEW'], response(2, 3)); }); await flush();
    expect(live).toHaveTextContent('1 new incident received: #3 ALARM-3.');
    const announced = changes;
    await act(async () => { view.client.setQueryData(['alerts', 1, 'NEW'], response(3, 2)); }); await flush();
    fetch.mockRejectedValue(new ApiError('Offline', 0, 'unavailable'));
    await act(async () => { await view.client.refetchQueries({ queryKey: ['alerts', 1] }); }); await flush();
    fetch.mockResolvedValue(response(2, 3));
    await act(async () => { await view.client.refetchQueries({ queryKey: ['alerts', 1] }); }); await flush();
    expect(changes).toBe(announced);
    site = 2; view.redraw(); await flush();
    expect(live).toBeEmptyDOMElement();
    expect(screen.getAllByRole('status', { name: 'New incidents' })).toHaveLength(1);
    observer.disconnect();
  });
});

describe('pending incident action lifetime', () => {
  it.each(['resolve', 'reject'] as const)('does not reconcile an action that settles after session unmount (%s)', async outcome => {
    vi.useFakeTimers();
    const fetch = vi.spyOn(platformApi, 'alerts').mockResolvedValue(response(1));
    let finish!: () => void;
    vi.spyOn(platformApi, 'assignAlert').mockImplementation(() => new Promise<void>((resolve, reject) => {
      finish = () => outcome === 'resolve' ? resolve() : reject(new DOMException('Logged out', 'AbortError'));
    }));
    const view = mount(); await flush();
    fireEvent.click(screen.getByRole('button', { name: 'Assign to me' }));
    view.unmount(); const before = fetch.mock.calls.length;
    await act(async () => { finish(); }); await flush();
    expect(fetch).toHaveBeenCalledTimes(before);
    expect(view.client.getQueryData(['alerts', 1, 'ALL'])).toBeUndefined();
  });

  it('keeps drafts but requires reconciliation after switching away from a pending action', async () => {
    vi.useFakeTimers();
    const fetch = vi.spyOn(platformApi, 'alerts').mockResolvedValue(response(1));
    let finish!: () => void;
    vi.spyOn(platformApi, 'assignAlert').mockImplementation(() => new Promise<void>(resolve => { finish = resolve; }));
    const view = mount(); await flush();
    fireEvent.change(screen.getByLabelText('Investigation / resolution notes'), { target: { value: 'Unsaved evidence' } });
    fireEvent.click(screen.getByRole('button', { name: 'Assign to me' }));
    site = 2; view.redraw(); await flush();
    const oldCalls = fetch.mock.calls.filter(args => args[0] === 1).length;
    await act(async () => { finish(); }); await flush();
    expect(fetch.mock.calls.filter(args => args[0] === 1)).toHaveLength(oldCalls);
    site = 1; view.redraw(); await flush();
    expect(screen.getByLabelText('Investigation / resolution notes')).toHaveValue('Unsaved evidence');
    expect(screen.getByRole('button', { name: 'Assign to me' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Refresh server state' })).toBeEnabled();
  });

  it('purges revoked-site drafts and ignores an in-flight action even if access is restored before it returns', async () => {
    vi.useFakeTimers();
    const fetch = vi.spyOn(platformApi, 'alerts').mockResolvedValue(response(1));
    let finish!: () => void;
    vi.spyOn(platformApi, 'assignAlert').mockImplementation(() => new Promise<void>(resolve => { finish = resolve; }));
    mount(); await flush();
    fireEvent.change(screen.getByLabelText('Investigation / resolution notes'), { target: { value: 'Revoked draft' } });
    fireEvent.click(screen.getByRole('button', { name: 'Assign to me' }));
    await act(async () => { revokeOperatorSite(1); restoreOperatorSite(1); }); await flush();
    const before = fetch.mock.calls.length;
    await act(async () => { finish(); }); await flush();
    expect(fetch).toHaveBeenCalledTimes(before);
    expect(screen.getByLabelText('Investigation / resolution notes')).toHaveValue('');
    expect(screen.queryByText(/Assignment succeeded/)).not.toBeInTheDocument();
  });
});

describe('worker progress evidence', () => {
  const worker: WorkerSnapshot = { reported: true, fresh: false, last_loop_at: '2026-12-04T10:00:00Z', last_success_at: null,
    loop_age_ms: 60000, success_age_ms: null, connected: true, state: 'RUNNING', error_code: null,
    process_id: 'fixture-only', scope: 'LAST_REPORTING_PROCESS' };
  it('keeps stale progress separate from a reported connection and missing successful progress', () => {
    render(<WorkerProgress health={{ mqtt: worker }} />);
    const mqtt = screen.getByRole('heading', { name: 'MQTT ingestion' }).parentElement!;
    expect(within(mqtt).getByText('Stale loop report')).toBeInTheDocument();
    expect(within(mqtt).getByText('Connected')).toBeInTheDocument();
    expect(within(mqtt).getByText('Last successful progress').nextElementSibling).toHaveTextContent('Unavailable');
    const watchdog = screen.getByRole('heading', { name: 'Watchdog evaluator' }).parentElement!;
    expect(within(watchdog).getByText('Missing')).toBeInTheDocument();
    expect(within(watchdog).getByText('Unknown')).toBeInTheDocument();
  });
  it('shows recent loop, successful time and disconnected state without inventing success', () => {
    render(<WorkerProgress health={{ watchdog: { ...worker, fresh: true, connected: false, last_success_at: '2026-12-04T09:59:59Z' } }} />);
    expect(screen.getByText('Recent loop report')).toBeInTheDocument();
    expect(screen.getByText('Disconnected')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Watchdog evaluator' }).parentElement!.querySelector('time[datetime="2026-12-04T09:59:59Z"]')).toBeInTheDocument();
  });
  it('supports older responses with no worker health object', () => {
    render(<WorkerProgress />);
    expect(screen.getAllByText('Missing')).toHaveLength(2);
    expect(screen.getAllByText('Unknown')).toHaveLength(2);
  });
});

describe('incident queue severity filtering and truncation notice', () => {
  it('passes severity as the 5th argument, syncs filters to URL, and shows 100-row truncation notice', async () => {
    vi.useFakeTimers();
    const fetch = vi.spyOn(platformApi, 'alerts').mockResolvedValue({
      alerts: Array.from({ length: 100 }, (_, i) => incident(i + 1)),
      count: 100,
    });

    mount(<AlertsPage />, '/alerts?status=NEW&severity=CRITICAL');
    await flush();

    expect(fetch).toHaveBeenCalledWith(1, 'NEW', 100, expect.any(AbortSignal), 'CRITICAL');
    expect(
      screen.getByText(/Showing the 100 most recent matching incidents/i),
    ).toBeVisible();

    fireEvent.click(screen.getByRole('button', { name: 'WARNING' }));
    await flush();
    expect(fetch).toHaveBeenLastCalledWith(1, 'NEW', 100, expect.any(AbortSignal), 'WARNING');
  });
});
