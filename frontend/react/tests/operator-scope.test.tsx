import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { PlatformProvider, queryBelongsToSite, usePlatform } from '../src/platform/PlatformContext';
import { AlertSessionProvider, useAlertSession } from '../src/platform/AlertSessionContext';
import { captureOperatorScope, invalidateOperatorRequests, platformApi, restoreOperatorSite, revokeOperatorSite, subscribeSiteAccessLoss } from '../src/services/api';
import type { Site } from '../src/types';

const sites = [1, 2].map(id => ({ id, name: `Site ${id}`, organisation: 1, timezone: 'Africa/Lusaka' })) as Site[];
vi.mock('../src/components/AuthGate', () => ({ useOperatorSession: () => ({ session: { username: 'scope-fixture', authenticated: true, sites } }) }));
beforeEach(() => { invalidateOperatorRequests(); localStorage.clear(); });
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); invalidateOperatorRequests(); });

describe('operator transport scope', () => {
  it('forwards query cancellation and rejects a fetch implementation that returns after abort', async () => {
    let finish!: (value: Response) => void;
    const fetch = vi.fn().mockImplementation(() => new Promise<Response>(resolve => { finish = resolve; }));
    vi.stubGlobal('fetch', fetch);
    const controller = new AbortController();
    const promise = platformApi.alerts(1, undefined, 100, controller.signal);
    const rejected = expect(promise).rejects.toMatchObject({ name: 'AbortError' });
    controller.abort();
    expect(fetch.mock.calls[0][1].signal.aborted).toBe(true);
    finish(new Response(JSON.stringify({ alerts: [], count: 0 })));
    await rejected;
  });

  it('rejects a response body decoded after logout even when headers arrived first', async () => {
    let decode!: (value: unknown) => void;
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: () => new Promise(resolve => { decode = resolve; }) }));
    const promise = platformApi.alerts(1);
    const rejected = expect(promise).rejects.toMatchObject({ name: 'AbortError' });
    await vi.waitFor(() => expect(decode).toBeTypeOf('function'));
    invalidateOperatorRequests(); decode({ alerts: [{ id: 999 }], count: 1 });
    await rejected;
  });

  it('invalidates only the revoked site and cannot revive an old response after regrant', async () => {
    const decoders: Record<number, (value: unknown) => void> = {};
    vi.stubGlobal('fetch', vi.fn().mockImplementation(async path => ({ ok: true,
      json: () => new Promise(resolve => { decoders[Number(new URL(path, 'http://fixture').searchParams.get('site_id'))] = resolve; }),
    })));
    const first = platformApi.alerts(1), second = platformApi.alerts(2);
    const rejected = expect(first).rejects.toMatchObject({ name: 'AbortError' });
    await vi.waitFor(() => expect(Object.keys(decoders)).toHaveLength(2));
    revokeOperatorSite(1); restoreOperatorSite(1);
    decoders[1]({ alerts: [{ id: 1 }], count: 1 }); decoders[2]({ alerts: [], count: 0 });
    await rejected; await expect(second).resolves.toEqual({ alerts: [], count: 0 });
  });

  it('revokes on incident-list 403, but not on an individual detail 404 or a management-only 403', async () => {
    const revoked = vi.fn(); const unsubscribe = subscribeSiteAccessLoss(revoked);
    vi.stubGlobal('fetch', vi.fn().mockImplementation(path => Promise.resolve(new Response(JSON.stringify({ error: 'Denied' }), {
      status: String(path).includes('/alerts/77') ? 404 : 403,
    }))));
    try {
      await expect(platformApi.alertDetail(1, 77)).rejects.toMatchObject({ status: 404 });
      await expect(platformApi.gateways(1)).rejects.toMatchObject({ status: 403 });
      expect(revoked).not.toHaveBeenCalled();
      await expect(platformApi.alerts(1)).rejects.toMatchObject({ status: 403 });
      expect(revoked).toHaveBeenCalledExactlyOnceWith(1);
      expect(captureOperatorScope(1)()).toBe(false);
      expect(captureOperatorScope(2)()).toBe(true);
    } finally { unsubscribe(); }
  });
});

describe('site authorization cache and drafts', () => {
  let currentSession!: ReturnType<typeof useAlertSession>;
  function Probe() {
    const platform = usePlatform(); currentSession = useAlertSession();
    return <><p>Active site {platform.selectedSiteId ?? 'none'}</p>
      {platform.sites.map(site => <button key={site.id} onClick={() => platform.setSelectedSiteId(site.id)}>Site {site.id}</button>)}</>;
  }
  function mount() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } });
    const bootstrap = vi.spyOn(platformApi, 'bootstrap').mockResolvedValue({ contract_version: 2, build_revision: '', organisations: [], sites,
      capabilities: ['view'], site_capabilities: { 1: ['view'], 2: ['view'] } });
    const view = render(<QueryClientProvider client={client}><PlatformProvider><AlertSessionProvider><Probe /></AlertSessionProvider></PlatformProvider></QueryClientProvider>);
    return { ...view, client, bootstrap };
  }
  it('purges only the revoked site, preserves other-site drafts, and cancels in-flight scoped queries', async () => {
    const view = mount(); await screen.findByText('Active site 1');
    act(() => currentSession.setDraft(1, 11, 'Private first-site draft'));
    fireEvent.click(screen.getByRole('button', { name: 'Site 2' }));
    act(() => currentSession.setDraft(2, 22, 'Keep second-site draft'));
    const keys = [
      ['alerts', 1, 'ALL'], ['entity', 'devices', 'N1', 1], ['environment-readings', 2, 1, 'co'], ['user-detail', 2, 1],
      ['structure-levels', 1, 10], ['site-detail', 1], ['node-history', 1, 'N1', 50], ['node-capabilities', 1, 'N1'], ['system-summary', 1],
      ['alerts', 2, 'ALL'], ['environment-readings', 1, 2, 'co'], ['entity', 'devices', 'N2', 2], ['backend-health'],
      ['structure-levels', 2, 10], ['node-history', 2, 'N1', 50], ['node-capabilities', 2, 'N1'], ['system-summary', 2], ['platform-presets'],
    ];
    for (const key of keys) view.client.setQueryData(key, { marker: key });
    let signal!: AbortSignal;
    const pending = view.client.fetchQuery({ queryKey: ['dashboard', 1], queryFn: ({ signal: value }) => {
      signal = value; return new Promise(() => undefined);
    } });
    const canceled = expect(pending).rejects.toBeDefined();
    act(() => revokeOperatorSite(1));
    await canceled;
    await waitFor(() => expect(view.client.getQueryData(['alerts', 1, 'ALL'])).toBeUndefined());
    expect(signal.aborted).toBe(true);
    for (const key of keys) expect(view.client.getQueryData(key) === undefined).toBe(queryBelongsToSite(key, 1));
    expect(currentSession.drafts['1:11']).toBeUndefined();
    expect(currentSession.drafts['2:22'].text).toBe('Keep second-site draft');
    expect(screen.getByRole('button', { name: 'Site 2' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Site 1' })).not.toBeInTheDocument();
    view.unmount(); view.client.clear();
  });

  it('retains authorized drafts across a normal site switch, then purges membership removed by bootstrap', async () => {
    const view = mount(); await screen.findByText('Active site 1');
    act(() => currentSession.setDraft(1, 11, 'Keep while permitted'));
    fireEvent.click(screen.getByRole('button', { name: 'Site 2' }));
    fireEvent.click(screen.getByRole('button', { name: 'Site 1' }));
    expect(currentSession.drafts['1:11'].text).toBe('Keep while permitted');
    view.client.setQueryData(['alerts', 1, 'ALL'], { private: true });
    view.bootstrap.mockResolvedValue({ contract_version: 2, build_revision: '', organisations: [], sites: [sites[1]], capabilities: ['view'], site_capabilities: { 2: ['view'] } });
    await act(async () => { await view.client.refetchQueries({ queryKey: ['platform-bootstrap'] }); });
    await screen.findByText('Active site 2');
    expect(currentSession.drafts['1:11']).toBeUndefined();
    expect(view.client.getQueryData(['alerts', 1, 'ALL'])).toBeUndefined();
    view.unmount(); view.client.clear();
  });
});
