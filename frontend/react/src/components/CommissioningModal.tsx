import { useEffect, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { ApiError, platformApi } from '../services/api';
import { usePlatform } from '../platform/PlatformContext';
import { Modal } from '../platform/Modal';
import { FormField, Input, Select } from '../platform/form';
import type { CommandMutationResult } from '../services/platformContracts';

interface CommissioningModalProps {
  isOpen: boolean;
  onClose: () => void;
  preselectedDiscoveryId?: number;
}

type CommissionRequest = Parameters<typeof platformApi.commissionDevice>[0];

export function CommissioningModal(props: CommissioningModalProps) {
  const { selectedSiteId, can, scopeUnverified } = usePlatform();
  if (!props.isOpen || !selectedSiteId || !can('manage_devices') || scopeUnverified) return null;
  return <CommissioningForm key={selectedSiteId} {...props} site={selectedSiteId} />;
}

function CommissioningForm({ site, onClose, preselectedDiscoveryId }: CommissioningModalProps & { site: number }) {
  const queryClient = useQueryClient();
  const [discoveryId, setDiscoveryId] = useState(preselectedDiscoveryId ? String(preselectedDiscoveryId) : '');
  const [nodeId, setNodeId] = useState('');
  const [role, setRole] = useState<'WEARABLE' | 'ANCHOR'>('WEARABLE');
  const [zoneId, setZoneId] = useState('');
  const [deviceKey, setDeviceKey] = useState('');
  const [feedback, setFeedback] = useState('');
  const [retry, setRetry] = useState<CommissionRequest>();
  const [result, setResult] = useState<CommandMutationResult>();
  const gateways = useQuery({
    queryKey: ['gateways', site],
    queryFn: () => platformApi.gateways(site),
  });
  const zones = useQuery({
    queryKey: ['zones', site],
    queryFn: () => platformApi.zones(site),
    enabled: role === 'ANCHOR',
  });
  const available = (gateways.data?.discoveries ?? []).filter(discovery =>
    gateways.data?.gateways.some(gateway => gateway.id === discovery.gateway_id && gateway.active && gateway.credentials_installed));
  const discovery = available.find(item => String(item.id) === discoveryId);
  const mutation = useMutation({
    mutationFn: (input: CommissionRequest) => platformApi.commissionDevice(input),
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
      if (error instanceof ApiError && error.status >= 400 && error.status < 500) {
        setRetry(undefined);
        setFeedback(error.status === 409 ? 'Discovery changed. Choose the hardware again after refreshing.' : error.message);
        if (error.status === 409 || error.status === 404) {
          setDiscoveryId('');
          void gateways.refetch();
        }
      } else {
        setRetry(input);
        setFeedback('The command outcome is unconfirmed. Retry the same request or check command history.');
      }
    },
  });
  const accessLost = [gateways.error, zones.error, mutation.error].some(error =>
    error instanceof ApiError && (error.status === 401 || error.status === 403));
  useEffect(() => {
    if (!accessLost) return;
    setDiscoveryId('');
    setNodeId('');
    setZoneId('');
    setRole('WEARABLE');
    setDeviceKey('');
    setRetry(undefined);
    setFeedback('');
    setResult(undefined);
  }, [accessLost]);
  const validForm = discovery && !gateways.isFetching && !gateways.isError && /^[A-Z0-9_-]{1,23}$/.test(nodeId)
    && (!deviceKey || /^[A-Fa-f0-9]{64}$/.test(deviceKey))
    && (role !== 'ANCHOR' || (!zones.isFetching && !zones.isError && zones.data?.zones.some(zone => String(zone.id) === zoneId && zone.active)));

  if (accessLost) return <Modal isOpen onClose={onClose} title="Commissioning access unavailable">
    <p role="alert">Device-management access is required.</p>
    <button type="button" className="button secondary" onClick={onClose}>Close</button>
  </Modal>;

  return (
    <Modal isOpen onClose={() => !mutation.isPending && onClose()} title="Commission Discovered Hardware">
      {result ? <div className="infra-command-result">
        <p role="status">Command {result.command_id} · {result.state.replace(/_/g, ' ')}.
          {['QUEUED', 'SENT', 'GATEWAY_RECEIVED'].includes(result.state) && ' Awaiting device confirmation.'}
        </p>
        <Link to="/gateways#command-history">View command history</Link>
        <button type="button" className="button secondary" onClick={onClose}>Close</button>
      </div> : <form className="infra-commission-form" onSubmit={event => {
        event.preventDefault();
        if (mutation.isPending) return;
        if (retry) { mutation.mutate(retry); return; }
        if (!validForm || !discovery) return;
        setFeedback('');
        mutation.mutate({
          operation_id: crypto.randomUUID(), gateway_id: discovery.gateway_id, discovery_id: discovery.id,
          node_id: nodeId, role, zone_id: role === 'ANCHOR' ? Number(zoneId) : null,
          device_key: deviceKey || undefined, expected_version: discovery.version,
        });
      }}>
        {feedback && <p role="alert" className="form-error">{feedback}</p>}
        {gateways.isError && <div role="alert">Discoveries could not be refreshed. <button type="button" className="button secondary" onClick={() => void gateways.refetch()}>Retry discoveries</button></div>}
        <fieldset disabled={mutation.isPending || !!retry}>
          <FormField label="Discovered Hardware" required helperText="Choose hardware detected over the local mesh.">
            <Select value={discovery ? discoveryId : ''} onChange={event => setDiscoveryId(event.target.value)} required>
              <option value="">{gateways.isPending ? 'Loading discoveries…' : available.length ? 'Select hardware' : 'No eligible hardware detected'}</option>
              {available.map(item => <option key={item.id} value={item.id}>Chip #{item.hardware_id} (Gateway #{item.gateway_id})</option>)}
            </Select>
          </FormField>
          <FormField label="Device / Badge ID" required helperText="Up to 23 letters, digits, hyphens, or underscores.">
            <Input required maxLength={23} pattern="[A-Za-z0-9_\-]{1,23}" placeholder="e.g. WEARABLE-105" value={nodeId} onChange={event => setNodeId(event.target.value.toUpperCase())} />
          </FormField>
          <FormField label="Role" required>
            <Select value={role} onChange={event => { setRole(event.target.value as 'WEARABLE' | 'ANCHOR'); setZoneId(''); }}>
              <option value="WEARABLE">Wearable Miner Tag</option>
              <option value="ANCHOR">Stationary Zone Anchor</option>
            </Select>
          </FormField>
          {role === 'ANCHOR' && <FormField label="Installation Zone" required>
            <Select required value={zoneId} onChange={event => setZoneId(event.target.value)}>
              <option value="">{zones.isPending ? 'Loading zones…' : 'Select Zone'}</option>
              {zones.data?.zones.filter(zone => zone.active).map(zone => <option key={zone.id} value={zone.id}>{zone.name} ({zone.code})</option>)}
            </Select>
          </FormField>}
          {role === 'ANCHOR' && zones.isError && <div role="alert">Zones could not be loaded. <button type="button" className="button secondary" onClick={() => void zones.refetch()}>Retry zones</button></div>}
          <FormField label="Device Secret Key (Optional)" helperText="Use 64 hexadecimal characters or leave blank for automatic generation.">
            <Input type="password" autoComplete="off" maxLength={64} pattern="[A-Fa-f0-9]{64}" value={deviceKey} onChange={event => setDeviceKey(event.target.value)} />
          </FormField>
        </fieldset>
        <div className="infra-commission-actions">
          {retry && <Link to="/gateways#command-history">View command history</Link>}
          <button type="button" className="button secondary" onClick={onClose} disabled={mutation.isPending}>Cancel</button>
          <button type="submit" className="button primary" disabled={mutation.isPending || (!retry && !validForm)}>
            {mutation.isPending ? 'Submitting…' : retry ? 'Retry same request' : 'Commission Device'}
          </button>
        </div>
      </form>}
    </Modal>
  );
}
