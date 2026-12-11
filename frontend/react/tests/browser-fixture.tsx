// Development-only fixture. Every API request is intercepted; none reaches a backend.
import React, { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, MemoryRouter } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { AuthGate } from '../src/components/AuthGate';
import { PlatformProvider } from '../src/platform/PlatformContext';
import { AlertSessionProvider } from '../src/platform/AlertSessionContext';
import { App } from '../src/App';
import '../src/index.css';
import { twinFixture } from './twin/fixture';
import { personnelResponse, personnelScenario } from './personnel/fixture';
import { assetResponse, assetScenario } from './assets/fixture';
import { infrastructureResponse } from './infrastructure/fixture';

const now = 1794902400000;
const navigationTest = import.meta.env.MODE === 'navigation-test';
const testCase = navigationTest ? new URLSearchParams(location.search).get('fixture') : null;
const username = testCase === 'long-account' ? 'TEST-OPERATOR-WITH-AN-UNUSUALLY-LONG-LOCAL-NAME-FOR-REFLOW' : testCase === 'missing-account' ? undefined : 'TEST-OPERATOR';
const sites = [1, 2].map(id => ({ id, organisation: 1, organisation_name: 'TEST ORGANISATION',
  name: assetScenario ? (id === 1 ? 'Mining Pilot Site' : 'North Site') : personnelScenario && id === 1 ? 'Mining Pilot Site' : `TEST SITE ${id}`,
  code: `TEST-${id}`, industry: 'Mining test fixture', timezone: 'Africa/Lusaka', active: true }));
const permittedSites = testCase === 'dashboard-no-site' ? [] : sites;
const capabilities = ['view', 'operate_alerts', 'manage_users', 'manage_sites', 'manage_settings', 'view_audit', 'manage_personnel', 'manage_assets', 'manage_devices'];
const alerts = Array.from({ length: testCase === 'long-account' ? 100 : 2 }, (_, index) => {
  const id = index + 1;
  return { id, node_id: `TEST-NODE-${id}`, zone: 'TEST-ZONE', severity: 'CRITICAL', alert_code: `TEST-ALARM-${id}`, status: 'NEW', created_at: now, trigger_value: 55, details: 'Synthetic fixture: verify alert handling without contacting operational services.', investigation_notes: '', resolution_notes: '', resolved_by: '', acknowledged_by: '' };
});
const channels = [{ key: 'test-co', display_name: 'Test CO', unit: 'ppm', latest_value: 8, latest_at: now, node_id: 'TEST-NODE-1', zone: 'TEST-ZONE', sensor_ok: true }];
const environmentChannels = [
  { key: 'NORTH-1:temperature_c', measurement_key: 'temperature_c', display_name: 'Temperature', unit: '°C',
    latest_value: 0, latest_at: now, node_id: 'NORTH-1', zone: 'NORTH ACCESS', sensor_ok: false },
  { key: 'SOUTH-2:gas_resistance_ohm', measurement_key: 'gas_resistance_ohm', display_name: 'Gas resistance', unit: 'Ω',
    latest_value: 55000, latest_at: now, node_id: 'SOUTH-2', zone: 'SERVICE BAY', sensor_ok: true },
];
const environmentCapture = Date.now() - 15_000;
const environmentObservation = (captured_at_ms: number, is_current: boolean) => ({
  captured_at_ms, is_current, authenticated: true, clock_quality: 'SIGNED_SYNC',
  time_quality: 'TRUSTED', observation_age_ms: Date.now() - captured_at_ms,
});
let environmentRequests = 0;
let scenario = testCase === 'offline' ? 'offline' : 'healthy';
let signedIn = true;
let healthRequests = 0;
let newAlertRequests = 0;
let dashboardRequests = 0;
let bootstrapRequests = 0;
let twinRequests = 0;
// Goal E controls exist only in the isolated browser fixture, never in product code.
const goalE = { ids: [1, 2], revoked: false, failed: false, hold: false, holdMutation: false, releases: [] as Array<() => void> };
if (testCase === 'goal-e') window.addEventListener('goal-e-control', event => {
  const change = (event as CustomEvent).detail;
  if (change.ids) goalE.ids = change.ids;
  if (typeof change.failed === 'boolean') goalE.failed = change.failed;
  if (change.revoke) goalE.revoked = true;
  if (change.hold) goalE.hold = true;
  if (change.holdMutation) goalE.holdMutation = true;
  if (change.release) { goalE.hold = false; goalE.holdMutation = false; for (const release of goalE.releases.splice(0)) release(); }
});
const olderIncident = { ...alerts[0], id: 77, alert_code: 'TEST-OLDER-CRITICAL', status: 'ACKNOWLEDGED', created_at: now - 7_200_000 };
const response = (data: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } }));
window.fetch = async (input, init) => {
  const url = new URL(String(input), window.location.origin); const path = url.pathname;
  if (testCase === 'goal-e' && path === '/api/v1/alerts') {
    const site = url.searchParams.get('site_id');
    const attribute = site === '1' ? 'fixturePilotSiteOneRequests' : 'fixturePilotSiteTwoRequests';
    document.documentElement.dataset[attribute] = String(Number(document.documentElement.dataset[attribute] ?? 0) + 1);
    if (site === '1' && goalE.revoked) return response({ error: 'Synthetic site access removed' }, 403);
    if (goalE.failed) throw new TypeError('Synthetic pilot refresh failure');
    const records = (site === '1' ? goalE.ids : [21]).map(id => ({ ...alerts[0], id, node_id: `TEST-NODE-${id}`, alert_code: `TEST-ALARM-${id}` }));
    if (site === '1' && goalE.hold) {
      init?.signal?.addEventListener('abort', () => { document.documentElement.dataset.fixturePilotAborted = 'true'; }, { once: true });
      await new Promise<void>(resolve => goalE.releases.push(resolve));
      document.documentElement.dataset.fixturePilotLateCompleted = 'true';
    }
    return response({ alerts: records, count: records.length });
  }
  const infrastructure = await infrastructureResponse(url, init, testCase);
  if (infrastructure) return infrastructure;
  if (scenario === 'offline' && !path.includes('/auth/') && !path.includes('/bootstrap')) throw new TypeError('Simulated disconnected backend');
  if (path === '/api/v1/auth/csrf') return response({});
  if (path === '/api/v1/auth/session') { if (init?.method === 'DELETE') signedIn = false; if (init?.method === 'POST') signedIn = true; return response({ authenticated: signedIn, username, is_staff: true, capabilities, sites: permittedSites }); }
  if (path === '/api/v1/platform/bootstrap') {
    if (testCase === 'dashboard-bootstrap-failure' && bootstrapRequests++ > 0) return response({ error: 'Synthetic bootstrap failure' }, 503);
    const readOnly = personnelScenario === 'personnel-readonly' || assetScenario === 'assets-readonly';
    return response({ contract_version: 2, build_revision: 'ISOLATED FIXTURE', sites: testCase === 'goal-e' && goalE.revoked ? sites.filter(site => site.id !== 1) : permittedSites, organisations: [], capabilities,
      site_capabilities: { 1: readOnly ? ['view'] : capabilities, 2: testCase === 'goal-e' ? capabilities : navigationTest && !assetScenario || readOnly ? ['view'] : capabilities } });
  }
  if (path === '/health/') {
    if (testCase === 'stale' && healthRequests++ > 0) throw new TypeError('Simulated health refresh failure');
    return response({ status: 'healthy', build_revision: 'ISOLATED FIXTURE' });
  }
  if (path === '/api/v1/alerts') {
    const status = url.searchParams.get('status');
    if (testCase === 'stale' && status === 'NEW' && newAlertRequests++ > 0) throw new TypeError('Simulated alert refresh failure');
    const records = alerts.filter(alert => !status || alert.status === status);
    return response({ alerts: records, count: records.length });
  }
  const mutation = path.match(/^\/api\/v1\/alerts\/(\d+)\/(ack|assign|resolve)$/);
  if (mutation) {
    if (testCase === 'goal-e' && goalE.holdMutation) {
      init?.signal?.addEventListener('abort', () => { document.documentElement.dataset.fixturePilotMutationAborted = 'true'; }, { once: true });
      await new Promise<void>(resolve => goalE.releases.push(resolve));
      document.documentElement.dataset.fixturePilotMutationCompleted = 'true';
    }
    if (scenario === 'rejected') return response({ error: 'Synthetic validation rejection' }, 400);
    const alert = alerts.find(a => a.id === Number(mutation[1]))!;
    const notes = init?.body ? JSON.parse(String(init.body)).notes : '';
    if (mutation[2] === 'resolve' && !notes?.trim()) return response({ error: 'Resolution notes are required.' }, 400);
    if (mutation[2] === 'ack') { alert.status = 'ACKNOWLEDGED'; alert.acknowledged_by = 'TEST-OPERATOR'; }
    if (mutation[2] === 'assign') { alert.status = 'INVESTIGATING'; alert.investigation_notes = notes; }
    if (mutation[2] === 'resolve') { alert.status = 'RESOLVED'; alert.resolution_notes = notes.trim(); alert.resolved_by = 'TEST-OPERATOR'; }
    if (scenario === 'lost-response') throw new TypeError('Simulated lost mutation response');
    return response({ status: 'ok' });
  }
  if (path === '/api/v1/alerts/77' && testCase === 'dashboard-overload') {
    return url.searchParams.get('site_id') === '1' ? response(olderIncident) : response({ error: 'Not found' }, 404);
  }
  if (path === '/api/v1/environment/overview') {
    if (testCase?.startsWith('environment-')) {
      if (testCase === 'environment-revoked' && environmentRequests++ > 0) return response({ detail: 'Not found.' }, 404);
      const site = url.searchParams.get('site_id');
      if (testCase === 'environment-evidence' && site === '1') {
        const channels = environmentChannels.map((item, index) => ({
          ...item, latest_at: environmentCapture + 10_000, latest_value: index === 0 ? item.latest_value : null,
          ...environmentObservation(environmentCapture - index * 60_000, index === 0),
        }));
        const [temperature, gas] = channels.map((item, index) => ({
          ...item, id: index + 1, received_at: item.latest_at,
          quality: { valid: true, warming: true, gas_valid: index === 1 ? true : null },
        }));
        return response({ channels, readings: [temperature, gas, { ...gas, id: 3, quality: { valid: null } }] });
      }
      return site === '1' ? response({ channels: environmentChannels, readings: [] })
        : site === '2' ? response({ channels: [], readings: [] }) : response({ detail: 'Not found.' }, 404);
    }
    return response({ channels, readings: [] });
  }
  if (path === '/api/v1/environment/readings') {
    if (testCase?.startsWith('environment-')) {
      const source = environmentChannels.find(item => item.key === url.searchParams.get('key'));
      if (url.searchParams.get('site_id') !== '1' || !source) return response({ detail: 'Not found.' }, 404);
      const page = Number(url.searchParams.get('page') ?? 1);
      const page_size = Number(url.searchParams.get('page_size') ?? 25);
      const total = source.node_id === 'NORTH-1' ? 123 : 2;
      const records = Array.from({ length: total }, (_, index) => ({
        id: index + 1, node_id: source.node_id, measurement_key: source.measurement_key, unit: source.unit,
        value: index === 1 ? null : source.latest_value + index,
        received_at: index === 2 ? -1 : index === 3 ? Date.now() + 86_400_000 : now - index * 60_000,
        source_seq: total - index, zone: index >= 22 ? 'OLD BAY' : source.zone,
        ...(testCase === 'environment-evidence' && index === 0 ? {
          ...environmentObservation(environmentCapture - (source.node_id === 'SOUTH-2' ? 60_000 : 0), source.node_id === 'NORTH-1'),
          received_at: environmentCapture + 10_000,
          quality: { valid: true, warming: true, gas_valid: source.node_id === 'SOUTH-2' ? true : null },
        } : {}),
      }));
      document.documentElement.dataset.fixtureEnvironmentReadings = String(
        Number(document.documentElement.dataset.fixtureEnvironmentReadings ?? '0') + 1,
      );
      if (page > 1) {
        init?.signal?.addEventListener('abort', () => { document.documentElement.dataset.fixtureEnvironmentAborted = 'true'; }, { once: true });
        await new Promise(resolve => window.setTimeout(resolve, testCase === 'environment-late' ? 1200 : 350));
        document.documentElement.dataset.fixtureEnvironmentLateResponse = 'true';
      }
      return response({ readings: records.slice((page - 1) * page_size, page * page_size),
        total, page, page_size, total_pages: Math.ceil(total / page_size) });
    }
    if (scenario === 'readings-error') return response({ error: 'Synthetic reading failure' }, 500);
    const readings = scenario === 'empty' ? [] : [8, 11, 7].map((value, id) => ({ id, value, unit: 'ppm', received_at: now - id * 60000, node_id: 'TEST-NODE-1', zone: 'TEST-ZONE' }));
    return response({ readings, total: readings.length, page: 1, page_size: 25, total_pages: 1 });
  }
  if (path === '/api/v1/dashboard') {
    const attempt = ++dashboardRequests;
    document.documentElement.dataset.fixtureDashboardRequests = String(attempt);
    if (testCase === 'dashboard-delay') await new Promise(resolve => window.setTimeout(resolve, 700));
    if (testCase === 'dashboard-flaky' && [2, 3].includes(attempt)) return response({ error: 'Synthetic snapshot failure' }, 503);
    if (testCase === 'dashboard-unavailable') return response({ error: 'Synthetic initial failure' }, 503);
    const site = sites.find(candidate => String(candidate.id) === url.searchParams.get('site_id'));
    if (!site) return response({ error: 'Site not found' }, 404);
    const snapshotAt = Date.now() - (testCase === 'dashboard-stale-generated' ? 3_600_000 : 0);
    const hour = 3_600_000;
    const siteOne = site.id === 1;
    const preview = testCase === 'dashboard-overload' && siteOne ? [olderIncident, ...alerts, ...Array.from({ length: 5 }, (_, index) =>
      ({ ...alerts[0], id: 80 + index, alert_code: `TEST-WARNING-${index + 1}`, severity: 'WARNING' })),
    ] : siteOne ? alerts : [];
    const body = {
      site: testCase === 'dashboard-mismatched-site' ? sites[1] : site,
      snapshot_at: snapshotAt,
      history_window: { start_at: snapshotAt - 12 * hour, end_at: snapshotAt, bucket_ms: hour },
      metrics: { active_alerts: testCase === 'dashboard-overload' ? 10 : preview.length, critical_alerts: preview.filter(alert => alert.severity === 'CRITICAL').length,
        online_personnel: 0, tracked_assets: siteOne ? 3 : 0, online_devices: siteOne ? 7 : 2, stale_or_offline_devices: siteOne ? 1 : 0 },
      alerts: preview,
      activity: siteOne ? [
        { id: 1, actor: 'TEST-OPERATOR', action: 'ALERT_ASSIGNED', details: 'Test incident review', timestamp: snapshotAt - 6_000 },
        { id: 2, actor: 'TEST-OPERATOR', action: 'GATEWAY_REGISTERED', details: 'Test gateway entry', timestamp: snapshotAt - 3_000 },
      ] : [],
      environment: siteOne ? [
        { id: 1, measurement_key: 'co_ppm', unit: 'ppm', value: 0, received_at: snapshotAt - 60_000, node_id: 'TEST-NODE-1', zone: 'NORTH ACCESS' },
        { id: 2, measurement_key: 'dust_ugm3', unit: 'µg/m³', value: 21.4, received_at: snapshotAt - 120_000, node_id: 'TEST-NODE-2', zone: 'SERVICE BAY' },
      ] : [],
      charts: {
        primary_timeline: Array.from({ length: 12 }, (_, index) => ({
          timestamp: snapshotAt - (11 - index) * hour,
          gas_ppm: [1, 0, 3, 4, null, 7, 5, 7, 3, 5, 4, 1][index],
          dust_ugm3: [15, 25, 24, 20, 22, 23, 30, 22, 18, 20, 22, 21.4][index],
          active_alerts: index < 4 ? 0 : 2,
        })),
        zone_occupancy: siteOne ? [{ zone: 'North access', personnel_count: 4, asset_count: 2 }, { zone: 'Service bay', personnel_count: 0, asset_count: 1 }] : [],
      },
    };
    return response(testCase === 'dashboard-partial'
      ? { site, snapshot_at: snapshotAt, metrics: { online_devices: 0 }, alerts: [] }
      : body);
  }
  if (path === '/api/v1/digital-twin') {
    const site = sites.find(candidate => String(candidate.id) === url.searchParams.get('site_id'));
    if (!site) return response({ error: 'Site not found' }, 404);
    const attempt = ++twinRequests;
    document.documentElement.dataset.fixtureTwinRequests = String(attempt);
    if (testCase === 'twin-race' && site.id === 1) {
      await new Promise(resolve => window.setTimeout(resolve, 1200));
      document.documentElement.dataset.fixtureTwinSiteOneCompleted = 'true';
    }
    if (testCase === 'twin-unavailable' || (testCase === 'twin-refresh' && attempt === 2)) {
      return response({ error: 'Synthetic Digital Twin failure' }, 503);
    }
    return response(twinFixture(site, testCase));
  }
  const entityMatch = path.match(/^\/api\/v1\/entities\/(personnel|assets|devices)\/([^/]+)$/);
  const assetFixture = await assetResponse(url, init, capabilities);
  if (assetFixture) return assetFixture;
  const personnelFixture = await personnelResponse(url, init, capabilities);
  if (personnelFixture) return personnelFixture;
  if (entityMatch) return response({ id: entityMatch[2], site: 1, organisation: 1, identifier: 'TEST-001', display_name: 'Isolated test person', version: 1, archived: false, location_evidence: 'UNKNOWN', current_assignments: [], current_custody: [], assignment_history: [], custody_history: [], location_observations: [], device_alerts: [], measurements: [], audit: [] });
  if (path === '/api/v1/devices/eligible') return response({ nodes: [{ node_id: 'TEST-DEVICE-1' }] });
  if (path === '/api/v1/gateways') return response({ gateways: [], discoveries: [], commands: [], devices: [],
    ...(testCase === 'goal-e' ? { worker_health: {
      mqtt: { reported: true, fresh: false, last_loop_at: '2026-12-04T10:00:00Z', last_success_at: null, loop_age_ms: 60000, success_age_ms: null, connected: true, state: 'RUNNING', error_code: null, process_id: 'fixture-mqtt', scope: 'LAST_REPORTING_PROCESS' },
      watchdog: { reported: false, fresh: false, last_loop_at: null, last_success_at: null, loop_age_ms: null, success_age_ms: null, connected: null, state: null, error_code: null, process_id: null, scope: 'LAST_REPORTING_PROCESS' },
    }, processing_diagnostics: {
      site: { retained_logical_events: 0, retained_rejection_records: 0, rejection_reasons: { IDENTITY_CONFLICT: 0 }, retention_days: 7,
        shared_log_saturated: true, scope: 'SELECTED_SITE_RETAINED_RECORDS', automatic_replay: false },
      http_process: { version: 1, scope: 'SINCE_PROCESS_START', process_id: 'synthetic-web-process', started_at: '2026-12-04T10:00:00Z',
        counts: { accepted: 1, duplicate: 2, rejected: 3, identity_conflict: 4, rejection_log_omitted: 5 },
        latencies: { HTTP_receipt_prepared: { count: 0, total_ms: 0, max_ms: 0 } } },
    } } : {}),
  });
  if (path === '/api/v1/personnel') return response({ personnel: [], count: 0 });
  if (path === '/api/v1/assets') return response({ assets: [], count: 0 });
  if (path === '/api/v1/users') return response({ users: [], total: 0, total_pages: 1, page: 1, page_size: 25 });
  if (path.endsWith('/structures')) return response({ structures: [] });
  if (path.endsWith('/zones')) return response({ zones: [] });
  if (path.endsWith('/layout')) return response({ site: 1, geometry: {}, version: 1 });
  if (path === '/api/v1/audit') return response({ audit_log: [] });
  if (path === '/api/v1/nodes') return response({ nodes: [], count: 0 });
  if (path === '/api/v1/reports/summary') return response({ site: sites[0], summary: { alerts_total: alerts.length } });
  if (path === '/api/v1/integrations') return response({ integrations: [], message: 'No integrations in the isolated fixture.' });
  if (path === '/api/v1/search') {
    if (testCase === 'expired') return response({ error: 'Synthetic expired session' }, 401);
    if (testCase === 'slow-search') await new Promise(resolve => window.setTimeout(resolve, 300));
    const term = url.searchParams.get('q')?.toLowerCase() ?? '';
    const label = 'Isolated test person';
    return response({ results: label.toLowerCase().includes(term) ? [{ kind: 'personnel', id: 1, label, route: '/personnel/1' }] : [] });
  }
  // Fail closed: the fixture never delegates to the original fetch.
  return response({ error: `No isolated fixture for ${path}` }, 400);
};
function FixtureRoutes({ selected }: { selected: string }) {
  const client = useQueryClient();
  const previous = useRef(selected);
  useEffect(() => {
    if (selected === previous.current) return;
    previous.current = selected;
    void client.invalidateQueries();
  }, [client, selected]);
  return <PlatformProvider><AlertSessionProvider><App /></AlertSessionProvider></PlatformProvider>;
}

function Fixture() {
  const [selected, setSelected] = useState('healthy');
  const routes = <AuthGate><FixtureRoutes selected={selected} /></AuthGate>;
  if (navigationTest) return <BrowserRouter>{routes}</BrowserRouter>;
  return <><aside style={{ padding: 10, background: '#fff1c2', color: '#302400' }}><strong>ISOLATED TEST DATA — no backend requests</strong><label style={{ display: 'block' }}>Test scenario <select value={selected} onChange={event => { scenario = event.target.value; setSelected(scenario); }}>
    {['healthy', 'rejected', 'lost-response', 'readings-error', 'empty', 'offline'].map(value => <option key={value}>{value}</option>)}
  </select></label></aside><MemoryRouter initialEntries={[new URLSearchParams(location.search).get('page') || '/alerts']}>{routes}</MemoryRouter></>;
}
createRoot(document.getElementById('root')!).render(<Fixture />);
