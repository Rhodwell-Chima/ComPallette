import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, platformApi } from '../services/api';
import { usePlatform } from '../platform/PlatformContext';
import { PageHeader, LoadingState, ErrorState, StatusPill } from '../platform/ui';
import { Link, useLocation } from 'react-router-dom';
import type { GatewaysResponse } from '../services/platformContracts';
import { ProcessingEvidence } from './infrastructure/ProcessingEvidence';
import './infrastructure/infrastructure.css';

const stamp = (value: string | null | undefined) => value && Number.isFinite(Date.parse(value))
  ? <time dateTime={value}>{new Date(value).toLocaleString()}</time> : 'Unavailable';

export function WorkerProgress({ health }: { health?: GatewaysResponse['worker_health'] }) {
  return <section className="panel infra-evidence" aria-labelledby="worker-progress-heading">
    <h2 id="worker-progress-heading">Service worker progress</h2>
    <p>As of the last successful refresh. Reports describe the last reporting process; missing or stale progress does not establish current health.</p>
    {(['mqtt', 'watchdog'] as const).map(role => {
      const worker = health?.[role];
      const reported = worker?.reported === true;
      return <div className="infra-evidence-group" key={role}>
        <h3>{role === 'mqtt' ? 'MQTT ingestion' : 'Watchdog evaluator'}</h3>
        <dl className="infra-device-facts">
          <div><dt>Progress report</dt><dd>{!reported ? 'Missing' : worker.fresh === true ? 'Recent loop report' : 'Stale loop report'}</dd></div>
          <div><dt>Last loop</dt><dd>{reported ? stamp(worker.last_loop_at) : 'Unavailable'}</dd></div>
          <div><dt>Last successful progress</dt><dd>{reported ? stamp(worker.last_success_at) : 'Unavailable'}</dd></div>
          <div><dt>Connection in last report</dt><dd>{!reported || typeof worker.connected !== 'boolean' ? 'Unknown' : worker.connected ? 'Connected' : 'Disconnected'}</dd></div>
          <div><dt>Process state in last report</dt><dd>{reported ? worker.state ?? 'Unavailable' : 'Unavailable'}</dd></div>
        </dl>
      </div>;
    })}
  </section>;
}

export function GatewaysPage() {
  const { selectedSiteId } = usePlatform();
  return <GatewaysContent key={selectedSiteId ?? 'none'} />;
}

function GatewaysContent() {
  const { selectedSiteId, can } = usePlatform();
  const client = useQueryClient();
  const { hash } = useLocation();
  const commandHistory = useRef<HTMLHeadingElement>(null);
  const [nodeId, setNodeId] = useState('');
  const [hardwareId, setHardwareId] = useState('');
  const [discoveryId, setDiscoveryId] = useState('');
  const [targetId, setTargetId] = useState('');
  const [role, setRole] = useState('WEARABLE');
  const [zoneId, setZoneId] = useState('');
  const [diagnosticNode, setDiagnosticNode] = useState('');
  const [diagnosticGateway, setDiagnosticGateway] = useState('');
  const [retry, setRetry] = useState<{ type: 'gateway' | 'command'; data: Record<string, unknown> }>();
  const zones = useQuery({ queryKey: ['zones', selectedSiteId], queryFn: () => platformApi.zones(selectedSiteId!), enabled: !!selectedSiteId && can('manage_devices') });
  const [message, setMessage] = useState('');
  const records = useQuery({ queryKey: ['gateways', selectedSiteId], queryFn: ({ signal }) => platformApi.gateways(selectedSiteId!, signal), enabled: !!selectedSiteId && can('manage_devices'), refetchInterval: 5000 });
  const historyAvailable = !!records.data && !records.isError && can('manage_devices');
  useEffect(() => {
    if (hash !== '#command-history' || !historyAvailable) return;
    const frame = requestAnimationFrame(() => commandHistory.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, [hash, historyAvailable]);
  const mutation = useMutation({ mutationFn: async (input: { type: 'gateway' | 'command'; data: Record<string, unknown> }) => {
    return input.type === 'gateway' ? platformApi.gatewayAction(input.data) : platformApi.command(input.data);
  }, onSuccess: async result => {
    setRetry(undefined);
    setMessage('command_id' in result ? `Command ${result.command_id}: ${result.state}.${['QUEUED', 'SENT', 'GATEWAY_RECEIVED'].includes(result.state) ? ' Awaiting device confirmation.' : ''}` : result.notice ?? 'Gateway record saved.');
    await client.invalidateQueries({ queryKey: ['gateways'] });
    await client.invalidateQueries({ queryKey: ['devices'] });
  }, onError: async (error: Error, input) => {
    const rejected = error instanceof ApiError && error.status >= 400 && error.status < 500;
    setMessage(rejected ? `Request rejected: ${error.message}` : 'Outcome not confirmed. Server state is being refreshed.');
    setRetry(!rejected ? input : undefined);
    await records.refetch();
  } });
  if (!can('manage_devices')) return <p>Device-management access is required.</p>;
  if (records.isLoading) return <LoadingState label="Loading gateways…" />;
  if (!records.data || records.isError) return <ErrorState message="Gateways could not be loaded." retry={() => void records.refetch()} />;
  const discovery = records.data.discoveries.find(d => String(d.id) === discoveryId);
  return <div className="infra-workspace">
    <PageHeader title="Gateways and commissioning" description="Manage gateway credentials, commission discovered hardware, and check command results." />
    <p className="infra-snapshot muted">Last successful gateway refresh: {stamp(new Date(records.dataUpdatedAt).toISOString())}</p>
    {(message || retry) && <div className="infra-notice infra-site-link">
      <p role="status">{message}</p>
      {retry && <button className="button secondary" disabled={mutation.isPending || records.isFetching} onClick={() => mutation.mutate(retry)}>Retry same request</button>}
    </div>}
    <section className="panel infra-evidence" aria-labelledby="gateway-registry-heading">
      <h2 id="gateway-registry-heading">Registered gateways</h2>
      {records.data.gateways.length ? <ul className="infra-evidence-list">{records.data.gateways.map(g => <li className="infra-evidence-row" key={g.id}>
        <div><Link to={`/devices/${encodeURIComponent(g.node_id)}`}>{g.node_id}</Link>
          <div className="infra-status-group">
            <StatusPill value={!g.active ? 'Revoked' : g.credentials_installed ? 'Credentials installed' : 'Awaiting local credential installation'}
              tone={!g.active ? 'critical' : g.credentials_installed ? 'neutral' : 'warning'} />
            <span className="muted">Credential version {g.credential_version}</span>
          </div>
        </div>
        <div className="infra-status-group">
          <button className="button secondary" disabled={mutation.isPending || !!retry || !g.active} onClick={() => mutation.mutate({ type: 'gateway', data: { operation_id: crypto.randomUUID(), expected_version: g.credential_version, site: selectedSiteId, gateway_id: g.id, action: 'rotate' } })}>Rotate credential</button>
          <button className="button danger" disabled={mutation.isPending || !!retry || !g.active} onClick={() => mutation.mutate({ type: 'gateway', data: { operation_id: crypto.randomUUID(), expected_version: g.credential_version, site: selectedSiteId, gateway_id: g.id, action: 'revoke' } })}>Revoke</button>
        </div>
      </li>)}</ul> : <p className="muted">No gateways are registered for this site.</p>}
      <h3>Register a gateway</h3>
      <form className="infra-inline-fields" onSubmit={e => { e.preventDefault(); mutation.mutate({ type: 'gateway', data: { operation_id: crypto.randomUUID(), site: selectedSiteId, node_id: nodeId, hardware_id: hardwareId } }); }}>
        <label>Gateway ID <input required maxLength={23} value={nodeId} onChange={e => setNodeId(e.target.value)} /></label>{' '}
        <label>Hardware ID <input required maxLength={32} value={hardwareId} onChange={e => setHardwareId(e.target.value)} /></label>{' '}
        <button className="button primary" disabled={mutation.isPending || !!retry}>Register</button>
      </form>
    </section>
    <section className="panel infra-evidence" aria-labelledby="gateway-commission-heading"><h2 id="gateway-commission-heading">Commission discovered hardware</h2>
      <form className="infra-inline-fields" onSubmit={e => { e.preventDefault(); if (discovery) mutation.mutate({ type: 'command', data: { operation_id: crypto.randomUUID(), gateway_id: discovery.gateway_id, discovery_id: discovery.id, node_id: targetId, kind: 'PROVISION', role, expected_version: discovery.version, zone_id: zoneId ? Number(zoneId) : null } }); }}>
        <label>Discovery <select required value={discoveryId} onChange={e => setDiscoveryId(e.target.value)}><option value="">Select hardware</option>{records.data.discoveries.map(d => <option key={d.id} value={d.id}>{d.hardware_id} · gateway #{d.gateway_id}</option>)}</select></label>{' '}
        <label>New device ID <input required maxLength={23} value={targetId} onChange={e => setTargetId(e.target.value)} /></label>{' '}
        <label>Role <select value={role} onChange={e => setRole(e.target.value)}><option value="WEARABLE">Tracking device</option><option value="ANCHOR">Fixed anchor</option></select></label>{' '}
        {role === 'ANCHOR' && <label>Installation zone <select required value={zoneId} onChange={e => setZoneId(e.target.value)}><option value="">Select a zone</option>{zones.data?.zones.map(zone => <option key={zone.id} value={zone.id}>{zone.name}</option>)}</select></label>}
        <button className="button primary" disabled={mutation.isPending || !!retry || !discovery || !records.data.gateways.some(g => g.id === discovery.gateway_id && g.active && g.credentials_installed)}>Queue provisioning</button>
      </form>
    </section>
    <section className="panel infra-evidence" aria-labelledby="gateway-diagnostics-heading"><h2 id="gateway-diagnostics-heading">Device diagnostics</h2>
      <p className="muted">Diagnostics expire after 30 seconds. A timeout does not establish device health.</p>
      <form className="infra-inline-fields" onSubmit={e => { e.preventDefault(); const device = records.data.devices.find(d => d.node_id === diagnosticNode); if (device) mutation.mutate({ type: 'command', data: { operation_id: crypto.randomUUID(), gateway_id: Number(diagnosticGateway), kind: 'DIAGNOSTIC', node_id: device.node_id, expected_version: device.version } }); }}>
        <label>Gateway <select required value={diagnosticGateway} onChange={e => setDiagnosticGateway(e.target.value)}><option value="">Select gateway</option>{records.data.gateways.filter(g => g.active && g.credentials_installed).map(g => <option key={g.id} value={g.id}>{g.node_id}</option>)}</select></label>
        <label>Device <select required value={diagnosticNode} onChange={e => setDiagnosticNode(e.target.value)}><option value="">Select device</option>{records.data.devices.map(d => <option key={d.node_id} value={d.node_id}>{d.node_id}</option>)}</select></label>
        <button className="button primary" disabled={mutation.isPending || !!retry}>Request status</button>
      </form>
    </section>
    <section className="panel infra-evidence" aria-labelledby="command-history">
      <h2 id="command-history" tabIndex={-1} ref={commandHistory}>Command history</h2>
      <p className="muted">Device confirmation establishes execution. An expired command reached its deadline before confirmation.</p>
      {records.data.commands.length ? <ul className="infra-evidence-list">{records.data.commands.map(c => <li className="infra-evidence-row" key={c.id}>
        <div><Link to={`/devices/${encodeURIComponent(c.node_id)}`}>{c.node_id}</Link>
          <p className="muted">{c.kind === 'PROVISION' ? 'Provisioning' : 'Diagnostics'} · Expires {stamp(c.expires_at)} <small>· Command {c.id}</small></p>
        </div>
        <StatusPill value={c.state} tone={c.state === 'EXPIRED' || c.state === 'REJECTED' ? 'warning' : 'neutral'} />
      </li>)}</ul> : <p className="muted">No commands recorded for this site.</p>}
    </section>
    <WorkerProgress health={records.data.worker_health} />
    <ProcessingEvidence data={records.data.processing_diagnostics} mqtt={records.data.worker_health?.mqtt?.metrics} />
  </div>;
}
