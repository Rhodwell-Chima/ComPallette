import { useEffect, useMemo, useState } from 'react';
import { Activity, Cpu, KeyRound, Plus, Radio, ShieldAlert, ShieldCheck, Timer, Wrench } from 'lucide-react';
import { Link } from 'react-router-dom';
import { ActionEmptyState, ControlPanel, PanelHeader } from '../../platform/ControlPanel';
import { StatusBadge } from '../../platform/StatusBadge';
import { Combobox, type ComboboxOption, FormField } from '../../platform/form';
import type {
  CommandMutationResult,
  CommandRecord,
  CommandRequest,
  DiagnosticDevice,
  DiscoveryRecord,
  GatewayRecord,
  GatewayRequest,
} from '../../services/platformContracts';
import {
  commandLabels,
  commandRemainingMs,
  commandTone,
  formatCountdown,
  gatewayFieldError,
  gatewayOperationId,
  isCommandActive,
} from '../../services/gatewayWorkflow';
import type { NodeItem } from '../../types';
import { ageLabel } from '../../utils/observation';

export interface GatewayDetailWorkspaceProps {
  site: number;
  selectedGateway: GatewayRecord | undefined;
  readyGateways: GatewayRecord[];
  devices: DiagnosticDevice[];
  discoveries: DiscoveryRecord[];
  commands: CommandRecord[];
  nodeMap: Map<string, NodeItem>;
  diagnosticGateway: string;
  onDiagnosticGatewayChange: (value: string) => void;
  diagnosticNode: string;
  onDiagnosticNodeChange: (value: string) => void;
  diagnosticError: unknown;
  reply?: CommandMutationResult;
  blocked: boolean;
  onGatewayAction: (input: GatewayRequest) => void;
  onRunDiagnostic: (input: CommandRequest) => void;
  onCommissionDiscovery: (discoveryId: number) => void;
  diagnosticInputRef?: React.RefObject<HTMLDivElement>;
}

const DIAGNOSTIC_STEPS = ['QUEUED', 'SENT', 'GATEWAY_RECEIVED', 'DEVICE_CONFIRMED'] as const;

export function GatewayDetailWorkspace({
  site,
  selectedGateway,
  readyGateways,
  devices,
  discoveries,
  commands,
  nodeMap,
  diagnosticGateway,
  onDiagnosticGatewayChange,
  diagnosticNode,
  onDiagnosticNodeChange,
  diagnosticError,
  reply,
  blocked,
  onGatewayAction,
  onRunDiagnostic,
  onCommissionDiscovery,
  diagnosticInputRef,
}: GatewayDetailWorkspaceProps) {
  const [showAllDiscoveries, setShowAllDiscoveries] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());

  const diagnosticTarget = devices.find((device) => device.node_id === diagnosticNode);
  const diagnosticRoute = readyGateways.find((gateway) => String(gateway.id) === diagnosticGateway);

  const gatewayOptions = useMemo<ComboboxOption[]>(() => {
    return readyGateways.map((gateway) => {
      const node = nodeMap.get(gateway.node_id);
      const statusTone = node?.status === 'ONLINE'
        ? 'online'
        : node?.status === 'STALE'
        ? 'stale'
        : node?.status === 'OFFLINE'
        ? 'offline'
        : 'online';
      return {
        value: String(gateway.id),
        label: gateway.node_id,
        meta: `v${gateway.credential_version} · Ready`,
        badge: node?.status ?? 'Ready',
        statusTone,
        statusLabel: node?.status ?? 'Credentials installed',
        keywords: `${gateway.id} ${gateway.node_id}`,
      };
    });
  }, [readyGateways, nodeMap]);

  const deviceOptions = useMemo<ComboboxOption[]>(() => {
    return devices.map((device) => {
      const node = nodeMap.get(device.node_id);
      const statusTone = node?.status === 'ONLINE'
        ? 'online'
        : node?.status === 'STALE'
        ? 'stale'
        : node?.status === 'OFFLINE'
        ? 'offline'
        : 'neutral';
      return {
        value: device.node_id,
        label: device.node_id,
        meta: `${device.role}${device.hardware_id ? ` · ${device.hardware_id}` : ''}`,
        badge: node?.status ?? device.role,
        statusTone,
        statusLabel: node?.status ?? 'Commissioned',
        keywords: `${device.node_id} ${device.hardware_id ?? ''} ${device.role}`,
      };
    });
  }, [devices, nodeMap]);

  // Identify the active or most recent diagnostic command to drive the live result card
  const activeDiagnostic = useMemo<CommandRecord | undefined>(() => {
    const diagnostics = commands.filter((cmd) => cmd.kind === 'DIAGNOSTIC');
    if (reply) {
      const matchedReply = diagnostics.find((cmd) => cmd.id === reply.command_id);
      if (matchedReply) return matchedReply;
    }
    if (diagnosticTarget) {
      const matchedTarget = diagnostics.find(
        (cmd) => cmd.node_id === diagnosticTarget.node_id && (!diagnosticRoute || cmd.gateway_id === diagnosticRoute.id),
      );
      if (matchedTarget) return matchedTarget;
    }
    if (selectedGateway) {
      const matchedGw = diagnostics.find((cmd) => cmd.gateway_id === selectedGateway.id);
      if (matchedGw) return matchedGw;
    }
    return diagnostics[0];
  }, [commands, reply, diagnosticTarget, diagnosticRoute, selectedGateway]);

  const activeReplyOnly = !activeDiagnostic && reply ? reply : undefined;
  const isTrackingTtl = Boolean(activeDiagnostic && isCommandActive(activeDiagnostic.state));

  useEffect(() => {
    setNowMs(Date.now());
    if (!isTrackingTtl) return;
    const interval = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(interval);
  }, [isTrackingTtl, activeDiagnostic?.id, activeDiagnostic?.expires_at]);

  const remainingMs = activeDiagnostic ? commandRemainingMs(activeDiagnostic.expires_at, nowMs) : null;
  const effectiveState = activeDiagnostic
    ? (isCommandActive(activeDiagnostic.state) && remainingMs !== null && remainingMs <= 0 ? 'EXPIRED' : activeDiagnostic.state)
    : activeReplyOnly?.state;

  const visibleDiscoveries = useMemo(() => {
    if (showAllDiscoveries || !selectedGateway) return discoveries;
    return discoveries.filter((item) => item.gateway_id === selectedGateway.id);
  }, [discoveries, selectedGateway, showAllDiscoveries]);

  const selectedNodeTelemetry = selectedGateway ? nodeMap.get(selectedGateway.node_id) : undefined;
  const targetTelemetry = activeDiagnostic
    ? nodeMap.get(activeDiagnostic.node_id)
    : diagnosticTarget
    ? nodeMap.get(diagnosticTarget.node_id)
    : undefined;

  const confirmedHeap = activeDiagnostic?.result && typeof activeDiagnostic.result.free_heap === 'number'
    ? `${Math.round(activeDiagnostic.result.free_heap / 1024)} KiB (${activeDiagnostic.result.free_heap.toLocaleString()} B)`
    : targetTelemetry && Number.isFinite(targetTelemetry.free_heap) && targetTelemetry.free_heap > 0
    ? `${Math.round(targetTelemetry.free_heap / 1024)} KiB (cached)`
    : 'Unavailable';

  const ttlProgressPct = remainingMs === null
    ? 0
    : Math.max(0, Math.min(100, Math.round((remainingMs / 30_000) * 100)));

  return (
    <div className="cp-detail-stack">
      {/* 1. Selected Gateway Control Card */}
      <ControlPanel aria-label="Selected gateway controls">
        {selectedGateway ? (
          <>
            <PanelHeader
              title={selectedGateway.node_id}
              subtitle={
                <>
                  <Link to={`/devices/${encodeURIComponent(selectedGateway.node_id)}`} className="cp-inline-link">
                    Open device evidence
                  </Link>
                  <span> · Credential version {selectedGateway.credential_version}</span>
                </>
              }
              badge={
                <StatusBadge
                  variant={!selectedGateway.active ? 'offline' : selectedGateway.credentials_installed ? 'online' : 'warning'}
                  dot
                >
                  {!selectedGateway.active
                    ? 'Revoked'
                    : selectedGateway.credentials_installed
                    ? 'Credentials installed'
                    : 'Awaiting local credential installation'}
                </StatusBadge>
              }
              actions={
                <div className="cp-action-cluster">
                  <button
                    type="button"
                    className="button secondary cp-btn-compact"
                    disabled={blocked || !selectedGateway.active}
                    onClick={() =>
                      onGatewayAction({
                        operation_id: gatewayOperationId(),
                        expected_version: selectedGateway.credential_version,
                        site,
                        gateway_id: selectedGateway.id,
                        action: 'rotate',
                      })
                    }
                  >
                    <KeyRound size={14} aria-hidden="true" /> Rotate credential
                  </button>
                  <button
                    type="button"
                    className="button danger cp-btn-compact"
                    disabled={blocked || !selectedGateway.active}
                    onClick={() =>
                      onGatewayAction({
                        operation_id: gatewayOperationId(),
                        expected_version: selectedGateway.credential_version,
                        site,
                        gateway_id: selectedGateway.id,
                        action: 'revoke',
                      })
                    }
                  >
                    <ShieldAlert size={14} aria-hidden="true" /> Revoke
                  </button>
                </div>
              }
            />
            <div className="cp-kv-strip">
              <div className="cp-kv-cell">
                <span>Link status</span>
                <strong>{selectedNodeTelemetry?.status ?? 'Unavailable'}</strong>
              </div>
              <div className="cp-kv-cell">
                <span>Last contact</span>
                <strong className="tabular-nums">
                  {selectedNodeTelemetry ? ageLabel(selectedNodeTelemetry.communication_observation_age_ms) : 'Unavailable'}
                </strong>
              </div>
              <div className="cp-kv-cell">
                <span>Credential status</span>
                <strong>{selectedGateway.credentials_installed ? 'Installed' : 'Pending local install'}</strong>
              </div>
              <div className="cp-kv-cell">
                <span>Pending discoveries</span>
                <strong className="tabular-nums">
                  {discoveries.filter((d) => d.gateway_id === selectedGateway.id).length}
                </strong>
              </div>
            </div>
          </>
        ) : (
          <ActionEmptyState
            compact
            icon={<Radio size={20} />}
            title="Select a gateway to inspect"
            description="Choose a registered gateway from the directory or register a new border gateway to manage credentials and diagnostics."
          />
        )}
      </ControlPanel>

      {/* 2. Device Diagnostics Deck & Live Result Card */}
      <ControlPanel aria-labelledby="gateway-diagnostics-heading">
        <PanelHeader
          title="Device diagnostics"
          titleId="gateway-diagnostics-heading"
          subtitle="Diagnostics expire after 30 seconds. A timeout does not establish device health."
          badge={
            effectiveState ? (
              <StatusBadge variant={commandTone(effectiveState)} dot pulse={isCommandActive(effectiveState)}>
                {commandLabels[effectiveState] ?? effectiveState}
              </StatusBadge>
            ) : undefined
          }
        />

        <div className="cp-panel-body" ref={diagnosticInputRef}>
          <form
            className="cp-diag-control-bar"
            onSubmit={(event) => {
              event.preventDefault();
              if (diagnosticTarget && diagnosticRoute) {
                onRunDiagnostic({
                  operation_id: gatewayOperationId(),
                  gateway_id: diagnosticRoute.id,
                  kind: 'DIAGNOSTIC',
                  node_id: diagnosticTarget.node_id,
                  expected_version: diagnosticTarget.version,
                });
              }
            }}
          >
            <FormField
              label="Gateway"
              error={gatewayFieldError(diagnosticError, 'gateway_id')}
              className="cp-diag-field"
            >
              <Combobox
                required
                disabled={blocked}
                value={diagnosticRoute ? diagnosticGateway : ''}
                onChange={onDiagnosticGatewayChange}
                options={gatewayOptions}
                placeholder="Select gateway"
                searchPlaceholder="Filter ready gateways…"
                emptyText="No ready gateways with installed credentials"
              />
            </FormField>

            <FormField
              label="Device"
              error={gatewayFieldError(diagnosticError, 'node_id')}
              className="cp-diag-field"
            >
              <Combobox
                required
                disabled={blocked}
                value={diagnosticTarget ? diagnosticNode : ''}
                onChange={onDiagnosticNodeChange}
                options={deviceOptions}
                placeholder="Select device"
                searchPlaceholder="Filter commissioned devices…"
                emptyText="No commissioned devices found"
              />
            </FormField>

            <div className="cp-diag-submit-wrap">
              <button
                type="submit"
                className="button primary cp-diag-submit"
                disabled={blocked || !diagnosticTarget || !diagnosticRoute}
              >
                <Activity size={15} aria-hidden="true" /> Request status
              </button>
            </div>
          </form>

          {/* Interactive Diagnostic Result Card */}
          {(activeDiagnostic || activeReplyOnly) ? (
            <div className="cp-diag-result-card" data-state={effectiveState}>
              <div className="cp-diag-result-top">
                <div className="cp-diag-result-title">
                  <ShieldCheck size={16} aria-hidden="true" />
                  <span>
                    {activeDiagnostic ? (
                      <>
                        Diagnostic probe for{' '}
                        <Link to={`/devices/${encodeURIComponent(activeDiagnostic.node_id)}`} className="cp-inline-link">
                          {activeDiagnostic.node_id}
                        </Link>
                      </>
                    ) : (
                      <>Command {activeReplyOnly?.command_id}</>
                    )}
                  </span>
                </div>
                {effectiveState && isCommandActive(effectiveState) && remainingMs !== null && (
                  <div className="cp-ttl-pill tabular-nums" role="timer" aria-live="off">
                    <Timer size={13} aria-hidden="true" />
                    <span>TTL {formatCountdown(remainingMs)}</span>
                  </div>
                )}
              </div>

              {/* Progress Steps */}
              <ol className="cp-stage-track" aria-label="Command lifecycle">
                {DIAGNOSTIC_STEPS.map((step, index) => {
                  const activeIndex = effectiveState === 'EXPIRED' || effectiveState === 'REJECTED'
                    ? -1
                    : DIAGNOSTIC_STEPS.indexOf(effectiveState as typeof DIAGNOSTIC_STEPS[number]);
                  const completed = activeIndex >= index;
                  const current = effectiveState === step;
                  return (
                    <li
                      key={step}
                      className={
                        completed
                          ? 'cp-stage-step is-complete'
                          : current
                          ? 'cp-stage-step is-active'
                          : 'cp-stage-step'
                      }
                    >
                      <span className="cp-stage-dot" aria-hidden="true" />
                      <span>{commandLabels[step]}</span>
                    </li>
                  );
                })}
              </ol>

              {effectiveState && isCommandActive(effectiveState) && remainingMs !== null && (
                <div className="cp-ttl-bar" aria-hidden="true">
                  <div className="cp-ttl-bar-fill" style={{ width: `${ttlProgressPct}%` }} />
                </div>
              )}

              {effectiveState === 'EXPIRED' && (
                <p className="cp-diag-timeout-note" role="status">
                  The 30-second confirmation window elapsed before the device responded. Check gateway connectivity or re-run the diagnostic.
                </p>
              )}

              <div className="cp-diag-metrics">
                <div className="cp-diag-metric">
                  <span>Confirmation</span>
                  <strong>{effectiveState ? (commandLabels[effectiveState] ?? effectiveState) : 'Unavailable'}</strong>
                </div>
                <div className="cp-diag-metric">
                  <span>Attempts</span>
                  <strong className="tabular-nums">
                    {typeof activeDiagnostic?.attempts === 'number' ? activeDiagnostic.attempts : 'Unavailable'}
                  </strong>
                </div>
                <div className="cp-diag-metric">
                  <span>Free heap</span>
                  <strong className="tabular-nums">{confirmedHeap}</strong>
                </div>
                <div className="cp-diag-metric">
                  <span>Node contact</span>
                  <strong className="tabular-nums">
                    {targetTelemetry ? `${targetTelemetry.status} · ${ageLabel(targetTelemetry.communication_observation_age_ms)}` : 'Unavailable'}
                  </strong>
                </div>
                <div className="cp-diag-metric">
                  <span>RF signal / Loss</span>
                  <strong className="muted">Unavailable</strong>
                </div>
                <div className="cp-diag-metric">
                  <span>Firmware build</span>
                  <strong className="muted">Unavailable</strong>
                </div>
              </div>
            </div>
          ) : (
            <ActionEmptyState
              compact
              icon={<Wrench size={18} />}
              title="Ready to run live diagnostics"
              description="Choose an active gateway and commissioned device above to dispatch a signed 30-second diagnostic probe."
            />
          )}
        </div>
      </ControlPanel>

      {/* 3. Discovered Hardware Queue */}
      <ControlPanel aria-labelledby="gateway-commission-heading">
        <PanelHeader
          title="Discovered hardware"
          titleId="gateway-commission-heading"
          subtitle="Uncommissioned mesh nodes observed by site gateways"
          badge={<StatusBadge variant="neutral" size="sm">{visibleDiscoveries.length}</StatusBadge>}
          actions={
            selectedGateway && discoveries.length > visibleDiscoveries.length ? (
              <button
                type="button"
                className="button ghost cp-btn-compact"
                onClick={() => setShowAllDiscoveries((v) => !v)}
              >
                {showAllDiscoveries ? `Only ${selectedGateway.node_id}` : `Show all (${discoveries.length})`}
              </button>
            ) : selectedGateway && showAllDiscoveries ? (
              <button
                type="button"
                className="button ghost cp-btn-compact"
                onClick={() => setShowAllDiscoveries(false)}
              >
                Only {selectedGateway.node_id}
              </button>
            ) : undefined
          }
        />

        <div className="cp-panel-body">
          {visibleDiscoveries.length === 0 ? (
            <ActionEmptyState
              compact
              icon={<Cpu size={18} />}
              title="No uncommissioned hardware queued"
              description="When a wearable or anchor powers on in setup mode near a ready gateway, it appears here for one-click commissioning."
            />
          ) : (
            <ul className="cp-discovery-list">
              {visibleDiscoveries.map((item) => {
                const eligible = item.provisionable !== false
                  && readyGateways.some((gw) => gw.id === item.gateway_id);
                const gatewayName = readyGateways.find((gw) => gw.id === item.gateway_id)?.node_id ?? `Gateway #${item.gateway_id}`;
                const payloadEntries =
                  item.payload && typeof item.payload === 'object' && !Array.isArray(item.payload)
                    ? Object.entries(item.payload)
                    : [];
                return (
                  <li key={item.id} className="cp-discovery-row">
                    <div className="cp-discovery-main">
                      <strong>Chip #{item.hardware_id}</strong>
                      <span className="muted">
                        via {gatewayName} · Sender {item.sender_id}
                        {item.last_seen && Number.isFinite(Date.parse(item.last_seen))
                          ? ` · Seen ${new Date(item.last_seen).toLocaleTimeString()}`
                          : ''}
                      </span>
                      {payloadEntries.length > 0 && (
                        <details className="mt-1 text-xs">
                          <summary className="cursor-pointer text-[var(--muted)]">Beacon metadata</summary>
                          <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 font-mono text-[11px] tabular-nums">
                            {payloadEntries.map(([key, value]) => (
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
                    </div>
                    <div className="cp-discovery-actions">
                      <StatusBadge variant={eligible ? 'online' : 'warning'} size="sm" dot>
                        {eligible ? 'Provisionable' : 'Pending / Reserved'}
                      </StatusBadge>
                      <button
                        type="button"
                        className="button secondary cp-btn-compact"
                        disabled={blocked || !eligible}
                        onClick={() => onCommissionDiscovery(item.id)}
                      >
                        <Plus size={14} aria-hidden="true" /> Commission
                      </button>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </ControlPanel>
    </div>
  );
}
