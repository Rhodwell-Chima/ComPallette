import { useEffect, useMemo, useState } from 'react';
import { Plus, Radio, Search, X } from 'lucide-react';
import { Link } from 'react-router-dom';
import { ControlPanel, PanelHeader, ActionEmptyState } from '../../platform/ControlPanel';
import { StatusBadge } from '../../platform/StatusBadge';
import { FormField, Input } from '../../platform/form';
import type { GatewayRecord, GatewayRequest } from '../../services/platformContracts';
import { gatewayFieldError, gatewayOperationId, wireHardwareId, wireId } from '../../services/gatewayWorkflow';
import type { NodeItem } from '../../types';

export interface GatewayDirectoryProps {
  gateways: GatewayRecord[];
  selectedGatewayId: number | null;
  onSelectGateway: (gatewayId: number) => void;
  nodeMap: Map<string, NodeItem>;
  site: number;
  blocked: boolean;
  registrationError: unknown;
  onRegister: (input: GatewayRequest) => void;
  resetSignal: number;
  clearRegistrationSignal: number;
}

export function GatewayDirectory({
  gateways,
  selectedGatewayId,
  onSelectGateway,
  nodeMap,
  site,
  blocked,
  registrationError,
  onRegister,
  resetSignal,
  clearRegistrationSignal,
}: GatewayDirectoryProps) {
  const [search, setSearch] = useState('');
  const [registerOpen, setRegisterOpen] = useState(false);
  const [nodeId, setNodeId] = useState('');
  const [hardwareId, setHardwareId] = useState('');

  useEffect(() => {
    setNodeId('');
    setHardwareId('');
  }, [clearRegistrationSignal]);

  useEffect(() => {
    if (resetSignal === 0) return;
    setNodeId('');
    setHardwareId('');
    setRegisterOpen(false);
    setSearch('');
  }, [resetSignal]);

  useEffect(() => {
    if (registrationError) setRegisterOpen(true);
  }, [registrationError]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return gateways;
    return gateways.filter((g) => g.node_id.toLowerCase().includes(q) || String(g.id).includes(q));
  }, [gateways, search]);

  const readyCount = useMemo(
    () => gateways.filter((g) => g.active && g.credentials_installed).length,
    [gateways],
  );

  const validRegistration = wireId.test(nodeId.trim()) && wireHardwareId.test(hardwareId.trim());

  return (
    <ControlPanel aria-labelledby="gateway-registry-heading" className="cp-directory-panel">
      <PanelHeader
        title="Registered gateways"
        titleId="gateway-registry-heading"
        subtitle={`${readyCount} ready of ${gateways.length} registered`}
        actions={
          <button
            type="button"
            className="button secondary cp-btn-compact"
            aria-expanded={registerOpen}
            disabled={blocked && !registerOpen}
            onClick={() => setRegisterOpen((open) => !open)}
          >
            {registerOpen ? <X size={14} aria-hidden="true" /> : <Plus size={14} aria-hidden="true" />}
            {registerOpen ? 'Close' : 'Register gateway'}
          </button>
        }
      />

      {registerOpen && (
        <div className="cp-register-drawer">
          <h3>Register a gateway</h3>
          <form
            className="cp-register-form"
            onSubmit={(event) => {
              event.preventDefault();
              if (validRegistration) {
                onRegister({
                  operation_id: gatewayOperationId(),
                  site,
                  node_id: nodeId.trim(),
                  hardware_id: hardwareId.trim(),
                });
              }
            }}
          >
            <FormField
              label="Gateway ID"
              size="sm"
              error={gatewayFieldError(registrationError, 'node_id')}
              helperText="1–23 letters, digits, underscores or hyphens."
            >
              <Input
                size="sm"
                required
                maxLength={23}
                disabled={blocked}
                placeholder="e.g. GW-NORTH-01"
                value={nodeId}
                onChange={(event) => setNodeId(event.target.value)}
              />
            </FormField>
            <FormField
              label="Hardware ID"
              size="sm"
              error={gatewayFieldError(registrationError, 'hardware_id')}
              helperText="1–32 letters, digits, underscores or hyphens."
            >
              <Input
                size="sm"
                required
                maxLength={32}
                disabled={blocked}
                placeholder="e.g. ESP32S3-90A1"
                value={hardwareId}
                onChange={(event) => setHardwareId(event.target.value)}
              />
            </FormField>
            <div className="cp-register-actions">
              <button className="button primary cp-btn-compact" disabled={blocked || !validRegistration}>
                Register
              </button>
            </div>
          </form>
        </div>
      )}

      {gateways.length > 0 && (
        <div className="cp-directory-search">
          <label className="cp-search-box">
            <Search size={14} aria-hidden="true" />
            <input
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Filter gateways…"
              aria-label="Filter gateways"
            />
          </label>
        </div>
      )}

      <div className="cp-directory-list-wrap">
        {gateways.length === 0 ? (
          <ActionEmptyState
            compact
            icon={<Radio size={20} />}
            title="No gateways registered"
            description="Register a border gateway for this site to enable credential installation and mesh commissioning."
            actions={
              !registerOpen && (
                <button type="button" className="button primary cp-btn-compact" disabled={blocked} onClick={() => setRegisterOpen(true)}>
                  <Plus size={14} aria-hidden="true" /> Register gateway
                </button>
              )
            }
          />
        ) : filtered.length === 0 ? (
          <ActionEmptyState
            compact
            icon={<Search size={20} />}
            title="No matching gateways"
            description="No registered gateways match the current search filter."
            actions={
              <button type="button" className="button secondary cp-btn-compact" onClick={() => setSearch('')}>
                Clear filter
              </button>
            }
          />
        ) : (
          <ul className="cp-gateway-list">
            {filtered.map((gateway) => {
              const isSelected = gateway.id === selectedGatewayId;
              const node = nodeMap.get(gateway.node_id);
              const badgeVariant = !gateway.active
                ? 'offline'
                : gateway.credentials_installed
                ? 'online'
                : 'warning';
              const badgeText = !gateway.active
                ? 'Revoked'
                : gateway.credentials_installed
                ? 'Credentials installed'
                : 'Awaiting local credential installation';

              return (
                <li
                  key={gateway.id}
                  className={isSelected ? 'cp-gateway-item is-selected' : 'cp-gateway-item'}
                >
                  <div className="cp-gateway-item-top">
                    <button
                      type="button"
                      className="cp-gateway-select-btn"
                      aria-label={`Inspect ${gateway.node_id}`}
                      aria-pressed={isSelected}
                      onClick={() => onSelectGateway(gateway.id)}
                    >
                      <span className="cp-gateway-select-label">Inspect {gateway.node_id}</span>
                    </button>
                    <Link
                      to={`/devices/${encodeURIComponent(gateway.node_id)}`}
                      className="cp-gateway-link"
                    >
                      {gateway.node_id}
                    </Link>
                    <span className="cp-version-chip tabular-nums">v{gateway.credential_version}</span>
                  </div>
                  <div className="cp-gateway-item-meta">
                    <StatusBadge variant={badgeVariant} size="sm" dot>
                      {badgeText}
                    </StatusBadge>
                    {node && (
                      <span className="cp-node-inline-state tabular-nums">
                        {node.status}
                      </span>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </ControlPanel>
  );
}
