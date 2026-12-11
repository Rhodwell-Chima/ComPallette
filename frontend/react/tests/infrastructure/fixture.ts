import type { NodeItem } from '../../src/types';

const observed = Date.now() - 3_000;

function node(node_id: string, extra: Partial<NodeItem> = {}): NodeItem {
  return {
    node_id, site: 1, organisation: 1, role: 'WEARABLE', status: 'ONLINE',
    current_zone: 'NORTH ACCESS', location_evidence: 'CONFIRMED', location_observed_at: observed,
    communication_observed_at_ms: observed, communication_observation_age_ms: 3_000,
    last_seen_ts: observed, last_seq: 1, commissioned: true, archived: false,
    battery_v: 3.8, free_heap: 50000, is_simulated: false, sensor_ok: true,
    latest_co: 0, latest_temp: 21, latest_hum: 65, ...extra,
  };
}

const records = [
  ...Array.from({ length: 27 }, (_, index) => node(`TRACK-${String(index + 1).padStart(2, '0')}`)),
  node('OFFLINE-GATEWAY', { role: 'GATEWAY', status: 'OFFLINE', sensor_ok: false,
    communication_observed_at_ms: observed - 120_000, communication_observation_age_ms: 123_000 }),
  node('STALE-ANCHOR-WITH-A-LONG-ID', { role: 'ANCHOR', status: 'STALE', installation_zone: 7,
    communication_observed_at_ms: observed - 60_000, communication_observation_age_ms: 63_000 }),
  node('WAITING-FOR-REPORT', { last_seen_ts: 0, commissioned: false, is_simulated: true,
    communication_observed_at_ms: null, communication_observation_age_ms: null }),
  node('INVALID-RECEIPT', { last_seen_ts: -1 }),
  node('ARCHIVED-HARDWARE', { archived: true }),
  node('SIMULATED-HARDWARE', { is_simulated: true }),
];
const secondSite = node('SECOND-SITE-TAG', { site: 2 });

export async function infrastructureResponse(url: URL, init: RequestInit | undefined, scenario: string | null) {
  if (!scenario?.startsWith('infrastructure-')) return;
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), {
    status, headers: { 'Content-Type': 'application/json' },
  });
  if (url.pathname === '/api/v1/nodes') {
    const site = url.searchParams.get('site_id');
    if (site === '1') {
      const data = document.documentElement.dataset;
      const attempt = Number(data.fixtureRegistryRequests ?? 0) + 1;
      data.fixtureRegistryRequests = String(attempt);
      if (scenario === 'infrastructure-failure' && attempt > 1) return json({ message: 'Fixture registry unavailable' }, 503);
      if (scenario === 'infrastructure-forbidden' && attempt > 1) return json({ message: 'Fixture site revoked' }, 404);
      if (scenario === 'infrastructure-race') {
        init?.signal?.addEventListener('abort', () => { data.fixtureRegistryAborted = 'true'; }, { once: true });
        await new Promise(resolve => window.setTimeout(resolve, 900));
        data.fixtureRegistryLate = 'true';
      }
      return json({ nodes: records, count: records.length });
    }
    if (site === '2') return json({ nodes: [secondSite], count: 1 });
    return json({ message: 'Site unavailable' }, 404);
  }
  if (url.pathname.startsWith('/api/v1/entities/devices/')) {
    const id = decodeURIComponent(url.pathname.split('/').at(-1) ?? '');
    const record = [...records, secondSite].find(item => item.node_id === id);
    return record ? json({
      ...record, version: 1, capabilities: record.site === 1 ? ['view', 'manage_devices', 'view_audit'] : ['view'],
      current_assignments: [], assignment_history: [], device_alerts: [], measurements: [], audit: [], location_observations: [],
    }) : json({ message: 'Device unavailable' }, 404);
  }
  if (url.pathname === '/api/v1/sites/1/zones') return json({
    zones: [{ id: 7, site: 1, name: 'North access', code: 'NORTH ACCESS', zone_type: 'OPERATIONAL', active: true, is_restricted: true }],
  });
  if (url.pathname === '/api/v1/gateways' && scenario === 'infrastructure-commissioning') return url.searchParams.get('site') === '1' ? json({
    gateways: [{ id: 4, node_id: 'FIXTURE-GATEWAY', site_id: 1, active: true, credentials_installed: true, credential_version: 1 }],
    discoveries: [{ id: 10, gateway_id: 4, hardware_id: 'FIXTURE-CHIP', version: 1 }],
    commands: document.documentElement.dataset.fixtureCommandId ? [{
      id: document.documentElement.dataset.fixtureCommandId, node_id: 'TAG-NEW', kind: 'PROVISION', state: 'QUEUED', expires_at: new Date().toISOString(),
    }] : [],
    devices: [],
  }) : json({ message: 'Site unavailable' }, 404);
  if (url.pathname === '/api/v1/commands' && scenario === 'infrastructure-commissioning') {
    const { operation_id, discovery_id, expected_version } = JSON.parse(String(init?.body));
    if (!operation_id || discovery_id !== 10 || expected_version !== 1) return json({ message: 'Invalid fixture payload' }, 400);
    document.documentElement.dataset.fixtureCommandId = operation_id;
    return json({ command_id: operation_id, state: 'QUEUED' });
  }
}
