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
  if (url.pathname === '/api/v1/gateways' && (scenario === 'infrastructure-gateways' || scenario === 'infrastructure-gateways-empty')) {
    if (url.searchParams.get('site') !== '1') return json({ message: 'Site unavailable' }, 404);
    const data = document.documentElement.dataset;
    const isEmpty = scenario === 'infrastructure-gateways-empty';
    const liveCommands = data.fixtureDiagCommands ? JSON.parse(data.fixtureDiagCommands) : null;
    const baseCommands = isEmpty ? [] : [
      {
        id: '8a4f2c10-1b2e-4f88-9c31-7012a1000001',
        node_id: 'TRACK-01',
        gateway_id: 4,
        kind: 'DIAGNOSTIC',
        state: 'DEVICE_CONFIRMED',
        created_at: new Date(Date.now() - 45_000).toISOString(),
        sent_at: new Date(Date.now() - 43_000).toISOString(),
        expires_at: new Date(Date.now() - 15_000).toISOString(),
        attempts: 1,
        payload: {},
        result: { kind: 'COMMAND_RESULT', command_id: '8a4f2c10-1b2e-4f88-9c31-7012a1000001', node_id: 'TRACK-01', state: 'DEVICE_CONFIRMED', free_heap: 94208 },
      },
      {
        id: '8a4f2c10-1b2e-4f88-9c31-7012a1000002',
        node_id: 'STALE-ANCHOR-WITH-A-LONG-ID',
        gateway_id: 4,
        kind: 'DIAGNOSTIC',
        state: 'EXPIRED',
        created_at: new Date(Date.now() - 180_000).toISOString(),
        sent_at: new Date(Date.now() - 178_000).toISOString(),
        expires_at: new Date(Date.now() - 150_000).toISOString(),
        attempts: 2,
        payload: {},
        result: {},
      },
      {
        id: '8a4f2c10-1b2e-4f88-9c31-7012a1000003',
        node_id: 'TAG-PENDING-09',
        gateway_id: 4,
        kind: 'PROVISION',
        state: 'EXPIRED',
        created_at: new Date(Date.now() - 600_000).toISOString(),
        expires_at: new Date(Date.now() - 300_000).toISOString(),
        attempts: 1,
        can_retry_provisioning: true,
        payload: { role: 'WEARABLE', zone: 'UNASSIGNED' },
        result: {},
      },
    ];
    return json({
      worker_health: {
        mqtt: {
          reported: true, fresh: true,
          last_loop_at: new Date(Date.now() - 3_000).toISOString(),
          last_success_at: new Date(Date.now() - 5_000).toISOString(),
          loop_age_ms: 3000, success_age_ms: 5000,
          connected: true, state: 'RUNNING', error_code: null,
          process_id: 'mqtt-fixture-1', scope: 'LAST_REPORTING_PROCESS',
          metrics: {
            version: 1, scope: 'SINCE_PROCESS_START', process_id: 'mqtt-fixture-1',
            started_at: new Date(Date.now() - 3_600_000).toISOString(),
            counts: { accepted: 1248, duplicate: 14, rejected: 2, identity_conflict: 0, rejection_log_omitted: 0 },
            latencies: { MQTT_batch_oldest_to_receipt_enqueue: { count: 420, total_ms: 8400, max_ms: 48 } },
          },
        },
        watchdog: {
          reported: true, fresh: true,
          last_loop_at: new Date(Date.now() - 4_000).toISOString(),
          last_success_at: new Date(Date.now() - 4_000).toISOString(),
          loop_age_ms: 4000, success_age_ms: 4000,
          connected: true, state: 'RUNNING', error_code: null,
          process_id: 'watchdog-fixture-1', scope: 'LAST_REPORTING_PROCESS',
        },
      },
      processing_diagnostics: {
        site: {
          retained_logical_events: 1248, retained_rejection_records: 2,
          rejection_reasons: { IDENTITY_CONFLICT: 0 }, retention_days: 7,
          shared_log_saturated: false, scope: 'SELECTED_SITE_RETAINED_RECORDS', automatic_replay: false,
        },
        http_process: {
          version: 1, scope: 'SINCE_PROCESS_START', process_id: 'http-fixture-1',
          started_at: new Date(Date.now() - 3_600_000).toISOString(),
          counts: { accepted: 312, duplicate: 1, rejected: 0, identity_conflict: 0, rejection_log_omitted: 0 },
          latencies: { HTTP_receipt_prepared: { count: 312, total_ms: 2100, max_ms: 19 } },
        },
      },
      gateways: [
        { id: 4, node_id: 'GW-NORTH-01', site_id: 1, active: true, credentials_installed: true, credential_version: 3 },
        { id: 5, node_id: 'GW-SOUTH-02', site_id: 1, active: true, credentials_installed: false, credential_version: 1 },
      ],
      discoveries: isEmpty ? [] : [
        { id: 10, gateway_id: 4, hardware_id: 'CHIP-88A1', sender_id: 'PROV-CHIP-88A1', last_seen: new Date(Date.now() - 12_000).toISOString(), version: 1, provisionable: true },
      ],
      devices: [
        { node_id: 'TRACK-01', hardware_id: 'HW-TRK-01', version: 4, role: 'WEARABLE' },
        { node_id: 'STALE-ANCHOR-WITH-A-LONG-ID', hardware_id: 'HW-ANC-02', version: 2, role: 'ANCHOR' },
      ],
      commands: liveCommands ?? baseCommands,
    });
  }
  if (url.pathname === '/api/v1/commands' && (scenario === 'infrastructure-gateways' || scenario === 'infrastructure-gateways-empty')) {
    const body = JSON.parse(String(init?.body));
    const data = document.documentElement.dataset;
    const existing = data.fixtureDiagCommands ? JSON.parse(data.fixtureDiagCommands) : [];
    const created = {
      id: body.operation_id,
      node_id: body.node_id ?? 'TRACK-01',
      gateway_id: body.gateway_id,
      kind: body.kind ?? 'DIAGNOSTIC',
      state: 'SENT',
      created_at: new Date().toISOString(),
      sent_at: new Date().toISOString(),
      expires_at: new Date(Date.now() + 30_000).toISOString(),
      attempts: 1,
      payload: {},
      result: {},
    };
    data.fixtureDiagCommands = JSON.stringify([created, ...existing]);
    return json({ command_id: body.operation_id, state: 'SENT' }, 201);
  }
  if (url.pathname === '/api/v1/gateways' && scenario === 'infrastructure-commissioning') return url.searchParams.get('site') === '1' ? json({
    gateways: [{ id: 4, node_id: 'FIXTURE-GATEWAY', site_id: 1, active: true, credentials_installed: true, credential_version: 1 }],
    discoveries: [{ id: 10, gateway_id: 4, hardware_id: 'FIXTURE-CHIP', version: Number(document.documentElement.dataset.fixtureDiscoveryVersion ?? 1) }],
    commands: document.documentElement.dataset.fixtureCommandId ? [{
      id: document.documentElement.dataset.fixtureCommandId, node_id: 'TAG-NEW', kind: 'PROVISION', state: 'QUEUED', expires_at: new Date().toISOString(),
    }] : [],
    devices: [],
  }) : json({ message: 'Site unavailable' }, 404);
  if (url.pathname === '/api/v1/commands' && scenario === 'infrastructure-commissioning') {
    const { operation_id, discovery_id, expected_version } = JSON.parse(String(init?.body));
    const data = document.documentElement.dataset;
    if (data.fixtureForceStaleDiscovery === 'true') {
      data.fixtureDiscoveryVersion = '2';
      delete data.fixtureForceStaleDiscovery;
      return json({ error: 'Discovery changed. Select hardware again.', error_code: 'STALE_VERSION' }, 409);
    }
    if (!operation_id || discovery_id !== 10 || expected_version !== Number(data.fixtureDiscoveryVersion ?? 1)) return json({ message: 'Invalid fixture payload' }, 400);
    data.fixtureCommandVersion = String(expected_version);
    document.documentElement.dataset.fixtureCommandId = operation_id;
    if (data.fixtureLoseCommandResponse === 'true') {
      delete data.fixtureLoseCommandResponse;
      throw new TypeError('Synthetic response loss after saving command');
    }
    return json({ command_id: operation_id, state: 'QUEUED' });
  }
}
