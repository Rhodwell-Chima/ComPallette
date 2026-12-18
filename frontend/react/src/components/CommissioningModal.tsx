import { useEffect, useRef, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { ApiError, captureOperatorScope, platformApi } from '../services/api';
import { commandLabels, gatewayAccessLost, gatewayFieldError, gatewayOperationId, gatewayOutcomeUncertain, useGatewayOnline, wireId } from '../services/gatewayWorkflow';
import { usePlatform } from '../platform/PlatformContext';
import { Modal } from '../platform/Modal';
import { FormField, Input, Select } from '../platform/form';
import type { CommandMutationResult } from '../services/platformContracts';

interface CommissioningModalProps {
  isOpen: boolean;
  onClose: () => void;
  preselectedDiscoveryId?: number;
  onQueued?: () => void;
}

type CommissionRequest = Parameters<typeof platformApi.commissionDevice>[0];

export function CommissioningModal(props: CommissioningModalProps) {
  const { selectedSiteId, can, scopeUnverified } = usePlatform();
  if (!props.isOpen || !selectedSiteId || !can('manage_devices')) return null;
  return <CommissioningForm key={selectedSiteId} {...props} site={selectedSiteId} scopeUnverified={scopeUnverified} />;
}

function CommissioningForm({ site, onClose, preselectedDiscoveryId, onQueued, scopeUnverified }: CommissioningModalProps & { site: number; scopeUnverified?: boolean }) {
  const queryClient = useQueryClient();
  const [discoveryId, setDiscoveryId] = useState(preselectedDiscoveryId ? String(preselectedDiscoveryId) : '');
  const [discoveryVersion, setDiscoveryVersion] = useState<number>();
  const [nodeId, setNodeId] = useState('');
  const [role, setRole] = useState<'WEARABLE' | 'ANCHOR'>('WEARABLE');
  const [zoneId, setZoneId] = useState('');
  const [deviceKey, setDeviceKey] = useState('');
  const [feedback, setFeedback] = useState('');
  const [retry, setRetry] = useState<CommissionRequest>();
  const [result, setResult] = useState<CommandMutationResult>();
  const [writeDenied, setWriteDenied] = useState(false);
  const submitting = useRef(false);
  const online = useGatewayOnline();
  const gateways = useQuery({
    queryKey: ['gateways', site],
    queryFn: ({ signal }) => platformApi.gateways(site, signal),
    retry: (count, error) => !gatewayAccessLost(error, true) && count < 1,
  });
  const zones = useQuery({
    queryKey: ['zones', site],
    queryFn: ({ signal }) => platformApi.zones(site, signal),
    enabled: role === 'ANCHOR',
    retry: (count, error) => !gatewayAccessLost(error, true) && count < 1,
  });
  const available = (gateways.data?.discoveries ?? []).filter(discovery => discovery.provisionable !== false &&
    gateways.data?.gateways.some(gateway => gateway.id === discovery.gateway_id && gateway.active && gateway.credentials_installed));
  const discovery = available.find(item => String(item.id) === discoveryId);
  const reviewRequired = discoveryVersion !== undefined && discovery?.version !== discoveryVersion;
  useEffect(() => {
    if (preselectedDiscoveryId && discovery && discoveryVersion === undefined) setDiscoveryVersion(discovery.version);
  }, [preselectedDiscoveryId, discovery, discoveryVersion]);
  const mutation = useMutation({
    mutationFn: (input: CommissionRequest) => platformApi.commissionDevice(input, site),
    gcTime: 0,
    onSuccess: data => {
      setResult(data);
      setRetry(undefined);
      setFeedback('');
      setDeviceKey('');
      void queryClient.invalidateQueries({ queryKey: ['gateways', site] });
      void queryClient.invalidateQueries({ queryKey: ['devices', site] });
    },
    onError: (error, input) => {
      if (gatewayAccessLost(error)) {
        setWriteDenied(true);
        return;
      }
      if (!gatewayOutcomeUncertain(error)) {
        setRetry(undefined);
        setFeedback(error instanceof Error ? error.message : 'Commissioning request rejected.');
        if (error instanceof ApiError && (error.status === 409 || error.status === 404)) {
          setDiscoveryId('');
          setDiscoveryVersion(undefined);
          void gateways.refetch();
          if (role === 'ANCHOR') void zones.refetch();
        }
      } else {
        setRetry(input);
        setFeedback('The command outcome is unconfirmed. Refresh command history or retry the same request.');
        void gateways.refetch();
      }
    },
    onSettled: () => { submitting.current = false; },
  });
  const { reset } = mutation;
  const accessLost = writeDenied || gatewayAccessLost(gateways.error, true)
    || (role === 'ANCHOR' && gatewayAccessLost(zones.error, true));
  useEffect(() => {
    if (!accessLost && !result) return;
    reset();
    if (!accessLost) return;
    setDiscoveryId('');
    setDiscoveryVersion(undefined);
    setNodeId('');
    setZoneId('');
    setRole('WEARABLE');
    setDeviceKey('');
    setRetry(undefined);
    setFeedback('');
    setResult(undefined);
  }, [accessLost, result, reset]);
  const writesBlocked = scopeUnverified || !online || gateways.isPaused || gateways.isError || !gateways.data;
  const eligibleZones = (zones.data?.zones ?? []).filter(zone => zone.active && new TextEncoder().encode(zone.code).length <= 23);
  const discoveriesWithoutGateway = (gateways.data?.discoveries ?? []).filter(item => item.provisionable !== false).length - available.length;
  // Explain every unmet requirement instead of silently disabling the submit button.
  const blockers = [
    !discovery || reviewRequired ? 'select the discovered hardware' : '',
    !wireId.test(nodeId) ? 'enter a Device / Badge ID of 1–23 letters, digits, hyphens, or underscores' : '',
    role === 'ANCHOR' && (zones.isPaused || zones.isError || !eligibleZones.some(zone => String(zone.id) === zoneId))
      ? 'choose an installation zone' : '',
    deviceKey && !/^[A-Fa-f0-9]{64}$/.test(deviceKey)
      ? 'enter exactly 64 hexadecimal characters for the device secret key, or clear it' : '',
  ].filter(Boolean);
  const validForm = !writesBlocked && blockers.length === 0;

  const checkHistory = async () => {
    const current = captureOperatorScope(site);
    const updated = await gateways.refetch();
    if (!current() || updated.isError) return;
    const command = updated.data?.commands.find(item => item.id === retry?.operation_id);
    if (command) {
      setResult({ command_id: command.id, state: command.state });
      setDeviceKey('');
      setRetry(undefined);
      mutation.reset();
    } else {
      setFeedback('The request is absent from recent command history. Retry the same request to verify its outcome.');
    }
  };

  if (accessLost) return <Modal isOpen onClose={onClose} title="Commissioning access unavailable">
    <p role="alert">Device-management access is required.</p>
    <button type="button" className="button secondary" onClick={onClose}>Close</button>
  </Modal>;

  return (
    <Modal isOpen onClose={() => !submitting.current && !retry && onClose()} title="Commission Discovered Hardware">
      {result ? <div className="infra-command-result">
        <p role="status">Command {result.command_id} · {commandLabels[result.state] ?? result.state}.
          {['QUEUED', 'SENT', 'GATEWAY_RECEIVED'].includes(result.state) && ' Awaiting device confirmation.'}
        </p>
        {onQueued ? <button type="button" className="button secondary" onClick={onQueued}>View command history</button>
          : <Link to="/gateways#command-history">View command history</Link>}
        <button type="button" className="button secondary" onClick={onClose}>Close</button>
      </div> : <form className="infra-commission-form" noValidate onSubmit={event => {
        event.preventDefault();
        if (submitting.current || writesBlocked) return;
        if (retry) {
          submitting.current = true;
          mutation.mutate(retry);
          return;
        }
        if (!validForm || !discovery) {
          setFeedback(`Before commissioning, ${blockers.join('; ')}.`);
          return;
        }
        submitting.current = true;
        setFeedback('');
        mutation.mutate({
          operation_id: gatewayOperationId(), gateway_id: discovery.gateway_id, discovery_id: discovery.id,
          node_id: nodeId, role, zone_id: role === 'ANCHOR' ? Number(zoneId) : null,
          device_key: deviceKey || undefined, expected_version: discovery.version,
        });
      }}>
        {feedback && <p role="alert" className="form-error">{feedback}</p>}
        {reviewRequired && !retry && <p role="status">The discovery changed. Select the hardware again to review the latest record.</p>}
        {(scopeUnverified || !online || gateways.isPaused) && <p role="status">Verify site access and connection before submitting.</p>}
        {gateways.isError && <div role="alert">Discoveries could not be refreshed. <button type="button" className="button secondary" onClick={() => void gateways.refetch()}>Retry discoveries</button></div>}
        <fieldset disabled={mutation.isPending || !!retry}>
          <FormField label="Discovered Hardware" required error={gatewayFieldError(mutation.error, 'discovery_id')} helperText="Choose hardware detected over the local mesh.">
            <Select value={discovery && !reviewRequired ? discoveryId : ''} onChange={event => {
              setDiscoveryId(event.target.value);
              setDiscoveryVersion(available.find(item => String(item.id) === event.target.value)?.version);
            }} required>
              <option value="">{gateways.isPending ? 'Loading discoveries…' : available.length ? 'Select hardware' : 'No eligible hardware detected'}</option>
              {available.map(item => <option key={item.id} value={item.id}>Chip #{item.hardware_id} (Gateway #{item.gateway_id})</option>)}
            </Select>
            {!gateways.isPending && !available.length && <p className="form-helper" role="status">
              {discoveriesWithoutGateway > 0
                ? 'Hardware was detected, but its gateway is inactive or has no installed credentials.'
                : 'No uncommissioned hardware has been detected yet. Power on the device near an active gateway.'}
            </p>}
          </FormField>
          {discovery && !reviewRequired && discovery.payload && typeof discovery.payload === 'object' && !Array.isArray(discovery.payload) && Object.keys(discovery.payload).length > 0 && (
            <details className="mb-2 rounded border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-2 text-xs">
              <summary className="cursor-pointer font-medium text-[var(--muted)]">Beacon metadata</summary>
              <dl className="mt-1.5 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 font-mono text-[11px] tabular-nums">
                {Object.entries(discovery.payload).map(([key, value]) => (
                  <div key={key} className="contents">
                    <dt className="text-[var(--muted)]">{key}</dt>
                    <dd className="m-0 text-[var(--text)]">
                      {typeof value === 'object' && value !== null ? JSON.stringify(value) : String(value)}
                    </dd>
                  </div>
                ))}
              </dl>
            </details>
          )}
          <FormField label="Device / Badge ID" required error={gatewayFieldError(mutation.error, 'node_id')} helperText="Up to 23 letters, digits, hyphens, or underscores.">
            <Input required maxLength={23} pattern="[A-Za-z0-9_\-]{1,23}" placeholder="e.g. WEARABLE-105" value={nodeId} onChange={event => setNodeId(event.target.value)} />
          </FormField>
          <FormField label="Role" required error={gatewayFieldError(mutation.error, 'role')}>
            <Select value={role} onChange={event => { setRole(event.target.value as 'WEARABLE' | 'ANCHOR'); setZoneId(''); }}>
              <option value="WEARABLE">Wearable Miner Tag</option>
              <option value="ANCHOR">Stationary Zone Anchor</option>
            </Select>
          </FormField>
          {role === 'ANCHOR' && <FormField label="Installation Zone" required error={gatewayFieldError(mutation.error, 'zone_id')}>
            <Select required value={zoneId} onChange={event => setZoneId(event.target.value)}>
              <option value="">{zones.isPending ? 'Loading zones…' : 'Select Zone'}</option>
              {eligibleZones.map(zone => <option key={zone.id} value={zone.id}>{zone.name} ({zone.code})</option>)}
            </Select>
          </FormField>}
          {role === 'ANCHOR' && zones.isError && <div role="alert">Zones could not be loaded. <button type="button" className="button secondary" onClick={() => void zones.refetch()}>Retry zones</button></div>}
          <FormField label="Device Secret Key (Optional)" error={gatewayFieldError(mutation.error, 'device_key')} helperText="Use 64 hexadecimal characters or leave blank to use existing or generated enrollment material.">
            <Input type="password" name="device-secret-key" autoComplete="new-password" data-lpignore="true" data-1p-ignore="true" spellCheck={false} maxLength={64} pattern="[A-Fa-f0-9]{64}" value={deviceKey} onChange={event => setDeviceKey(event.target.value.trim())} />
          </FormField>
        </fieldset>
        <div className="infra-commission-actions">
          {retry && <button type="button" className="button secondary" disabled={gateways.isFetching || mutation.isPending} onClick={() => void checkHistory()}>Check command history</button>}
          {retry && <button type="button" className="button secondary" disabled={mutation.isPending} onClick={onClose}>Close without confirming</button>}
          {!retry && <button type="button" className="button secondary" onClick={onClose} disabled={mutation.isPending}>Cancel</button>}
          <button type="submit" className="button primary" disabled={mutation.isPending || writesBlocked}>
            {mutation.isPending ? 'Submitting…' : retry ? 'Retry same request' : 'Commission Device'}
          </button>
        </div>
      </form>}
    </Modal>
  );
}
