import { useEffect, useMemo, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Plus, RefreshCw } from 'lucide-react';
import { ApiError, platformApi } from '../services/api';
import { usePlatform } from '../platform/PlatformContext';
import { PageHeader, LoadingState, ErrorState } from '../platform/ui';
import { MasterDetailSplit } from '../platform/ControlPanel';
import { StatusBadge } from '../platform/StatusBadge';
import { useLocation } from 'react-router-dom';
import type {
  CommandMutationResult,
  CommandRequest,
  GatewaysResponse,
  GatewayMutationResult,
  GatewayRequest,
} from '../services/platformContracts';
import {
  commandLabels,
  gatewayAccessLost,
  gatewayOutcomeUncertain,
  useGatewayOnline,
} from '../services/gatewayWorkflow';
import { CommissioningModal } from '../components/CommissioningModal';
import { POLL_OPERATIONAL_MS, POLL_TRACKING_MS } from '../platform/queryKeys';
import { ProcessingEvidence } from './infrastructure/ProcessingEvidence';
import { GatewayDirectory } from './infrastructure/GatewayDirectory';
import { GatewayDetailWorkspace } from './infrastructure/GatewayDetailWorkspace';
import { CommandHistoryTable } from './infrastructure/CommandHistoryTable';
import type { NodeItem } from '../types';
import './infrastructure/infrastructure.css';

const stamp = (value: string | null | undefined) => value && Number.isFinite(Date.parse(value))
  ? <time dateTime={value}>{new Date(value).toLocaleString()}</time> : 'Unavailable';

export function WorkerProgress({ health }: { health?: GatewaysResponse['worker_health'] }) {
  return (
    <section className="cp-panel cp-worker-strip" aria-labelledby="worker-progress-heading">
      <div className="cp-worker-strip-head">
        <h2 id="worker-progress-heading">Service worker progress</h2>
        <p className="cp-worker-disclaimer">
          As of the last successful refresh. Reports describe the last reporting process; missing or stale progress does not establish current health.
        </p>
      </div>
      <div className="cp-worker-cards">
        {(['mqtt', 'watchdog'] as const).map((role) => {
          const worker = health?.[role];
          const reported = worker?.reported === true;
          const reportLabel = !reported ? 'Missing' : worker.fresh === true ? 'Recent loop report' : 'Stale loop report';
          const reportTone = !reported ? 'neutral' : worker.fresh === true ? 'online' : 'stale';
          const connLabel = !reported || typeof worker.connected !== 'boolean'
            ? 'Unknown'
            : worker.connected
            ? 'Connected'
            : 'Disconnected';
          const connTone = connLabel === 'Connected' ? 'online' : connLabel === 'Disconnected' ? 'offline' : 'neutral';
          const mqttMetrics = role === 'mqtt' && worker?.metrics?.version === 1 && worker.metrics.scope === 'SINCE_PROCESS_START'
            ? worker.metrics
            : undefined;

          return (
            <div className="cp-worker-card" key={role}>
              <h3>{role === 'mqtt' ? 'MQTT ingestion' : 'Watchdog evaluator'}</h3>
              <dl className="cp-worker-dl">
                <div>
                  <dt>Progress report</dt>
                  <dd>
                    <StatusBadge variant={reportTone} size="sm" dot>{reportLabel}</StatusBadge>
                  </dd>
                </div>
                <div>
                  <dt>Connection in last report</dt>
                  <dd>
                    <StatusBadge variant={connTone} size="sm" dot>{connLabel}</StatusBadge>
                  </dd>
                </div>
                <div>
                  <dt>Process state in last report</dt>
                  <dd>{reported ? worker.state ?? 'Unavailable' : 'Unavailable'}</dd>
                </div>
                <div>
                  <dt>Last loop</dt>
                  <dd className="tabular-nums">{reported ? stamp(worker.last_loop_at) : 'Unavailable'}</dd>
                </div>
                <div>
                  <dt>Last successful progress</dt>
                  <dd className="tabular-nums">{reported ? stamp(worker.last_success_at) : 'Unavailable'}</dd>
                </div>
                {mqttMetrics && (
                  <div className="cp-worker-metrics-cell">
                    <dt>Ingestion counters</dt>
                    <dd className="cp-worker-pills tabular-nums">
                      <span>Accepted: <strong>{mqttMetrics.counts?.accepted ?? 'Unavailable'}</strong></span>
                      <span>Duplicate: <strong>{mqttMetrics.counts?.duplicate ?? 'Unavailable'}</strong></span>
                      <span>Rejected: <strong>{mqttMetrics.counts?.rejected ?? 'Unavailable'}</strong></span>
                    </dd>
                  </div>
                )}
              </dl>
            </div>
          );
        })}
      </div>
    </section>
  );
}

type GatewayOperation = { type: 'gateway'; data: GatewayRequest } | { type: 'command'; data: CommandRequest };

export function GatewaysPage() {
  const { selectedSiteId, can } = usePlatform();
  if (!selectedSiteId || !can('manage_devices')) {
    return <p>Device-management access is required for the selected site.</p>;
  }
  return <GatewaysContent key={selectedSiteId} site={selectedSiteId} />;
}

function GatewaysContent({ site }: { site: number }) {
  const { scopeUnverified } = usePlatform();
  const online = useGatewayOnline();
  const client = useQueryClient();
  const { hash } = useLocation();
  const commandHistory = useRef<HTMLHeadingElement>(null);
  const diagnosticsRef = useRef<HTMLDivElement>(null);
  const submitting = useRef(false);

  const [selectedGatewayId, setSelectedGatewayId] = useState<number | null>(null);
  const [commissioning, setCommissioning] = useState(false);
  const [preselectedDiscoveryId, setPreselectedDiscoveryId] = useState<number | undefined>();
  const [diagnosticNode, setDiagnosticNode] = useState('');
  const [diagnosticGateway, setDiagnosticGateway] = useState('');
  const [retry, setRetry] = useState<GatewayOperation>();
  const [message, setMessage] = useState('');
  const [reply, setReply] = useState<CommandMutationResult>();
  const [writeDenied, setWriteDenied] = useState(false);
  const [resetSignal, setResetSignal] = useState(0);
  const [clearRegistrationSignal, setClearRegistrationSignal] = useState(0);

  const records = useQuery({
    queryKey: ['gateways', site],
    queryFn: ({ signal }) => platformApi.gateways(site, signal),
    retry: (count, error) => !gatewayAccessLost(error, true) && count < 1,
    refetchInterval: (query) =>
      writeDenied || gatewayAccessLost(query.state.error, true) ? false : POLL_TRACKING_MS,
  });

  const accessLost = writeDenied || gatewayAccessLost(records.error, true);

  // Optional non-blocking node registry enrichment for live status dots and contact age
  const devicesQuery = useQuery({
    queryKey: ['devices', site],
    queryFn: ({ signal }) => platformApi.devices(site, undefined, signal),
    enabled: Boolean(site) && !accessLost && Boolean(records.data),
    staleTime: POLL_OPERATIONAL_MS,
    retry: false,
  });

  const nodeMap = useMemo(() => {
    const map = new Map<string, NodeItem>();
    for (const node of devicesQuery.data?.nodes ?? []) {
      map.set(node.node_id, node);
    }
    return map;
  }, [devicesQuery.data]);

  const historyAvailable = Boolean(records.data) && !accessLost;
  useEffect(() => {
    if (hash !== '#command-history' || !historyAvailable) return;
    const frame = requestAnimationFrame(() => commandHistory.current?.focus());
    return () => cancelAnimationFrame(frame);
  }, [hash, historyAvailable]);

  // Keep a default gateway selected when gateways load or change
  useEffect(() => {
    const list = records.data?.gateways ?? [];
    if (!list.length) {
      setSelectedGatewayId(null);
      return;
    }
    if (selectedGatewayId !== null && list.some((g) => g.id === selectedGatewayId)) return;
    const preferred = list.find((g) => g.active && g.credentials_installed) ?? list[0];
    setSelectedGatewayId(preferred.id);
  }, [records.data?.gateways, selectedGatewayId]);

  const mutation = useMutation<GatewayMutationResult | CommandMutationResult, Error, GatewayOperation>({
    mutationFn: (input) =>
      input.type === 'gateway' ? platformApi.gatewayAction(input.data) : platformApi.command(input.data, site),
    onSuccess: async (result, input) => {
      setRetry(undefined);
      if ('command_id' in result) {
        setReply(result);
        setMessage('');
      } else {
        setMessage(result.notice ?? 'Gateway record saved.');
        if (input.type === 'gateway' && !input.data.action) {
          setClearRegistrationSignal((n) => n + 1);
          if (typeof result.gateway_id === 'number') setSelectedGatewayId(result.gateway_id);
        }
      }
      await Promise.all([
        client.invalidateQueries({ queryKey: ['gateways', site] }),
        client.invalidateQueries({ queryKey: ['devices', site] }),
      ]);
    },
    onError: async (error, input) => {
      if (gatewayAccessLost(error)) {
        setWriteDenied(true);
        return;
      }
      const uncertain = gatewayOutcomeUncertain(error);
      setMessage(uncertain ? 'Outcome not confirmed. Review the refreshed records or retry the same request.' : error.message);
      setRetry(uncertain ? input : undefined);
      if (error instanceof ApiError && [404, 409].includes(error.status)
          && input.type === 'command' && input.data.kind === 'DIAGNOSTIC') {
        setDiagnosticNode('');
      }
      await records.refetch();
    },
    onSettled: () => {
      submitting.current = false;
    },
  });

  const { reset } = mutation;
  useEffect(() => {
    if (!accessLost) return;
    setRetry(undefined);
    setReply(undefined);
    setMessage('');
    setSelectedGatewayId(null);
    setPreselectedDiscoveryId(undefined);
    setDiagnosticGateway('');
    setDiagnosticNode('');
    setCommissioning(false);
    setResetSignal((n) => n + 1);
    reset();
  }, [accessLost, reset]);

  const writesBlocked = accessLost || scopeUnverified || !online || records.isError || records.isPaused || !records.data;
  const blocked = writesBlocked || mutation.isPending || Boolean(retry);

  const submit = (input: GatewayOperation) => {
    if (writesBlocked || submitting.current || (retry && input !== retry)) return;
    submitting.current = true;
    setReply(undefined);
    setMessage('');
    mutation.mutate(input);
  };

  if (accessLost) return <ErrorState message="Device-management access could not be verified for this site." />;
  if (records.isLoading) return <LoadingState label="Loading gateways…" />;
  if (!records.data) return <ErrorState message="Gateways could not be loaded." retry={() => void records.refetch()} />;

  const readyGateways = records.data.gateways.filter((gateway) => gateway.active && gateway.credentials_installed);
  const selectedGateway = records.data.gateways.find((g) => g.id === selectedGatewayId) ?? records.data.gateways[0];
  const registrationError = mutation.variables?.type === 'gateway' && !mutation.variables.data.action ? mutation.error : undefined;
  const diagnosticError = mutation.variables?.type === 'command' && mutation.variables.data.kind === 'DIAGNOSTIC' ? mutation.error : undefined;
  const recovered = retry?.type === 'command' ? records.data.commands.find((command) => command.id === retry.data.operation_id) : undefined;
  const replyState = reply && (records.data.commands.find((command) => command.id === reply.command_id)?.state ?? reply.state);

  const handleSelectGateway = (gatewayId: number) => {
    setSelectedGatewayId(gatewayId);
    const target = readyGateways.find((g) => g.id === gatewayId);
    if (target) setDiagnosticGateway(String(target.id));
  };

  return (
    <div className="infra-workspace cp-gateways-workspace">
      <PageHeader
        title="Gateways and commissioning"
        description="Manage gateway credentials, commission discovered hardware, and verify live device diagnostics."
        actions={
          <div className="cp-header-actions">
            <span className="cp-refresh-pill muted tabular-nums">
              Refreshed {stamp(new Date(records.dataUpdatedAt).toISOString())}
            </span>
            <button
              type="button"
              className="button secondary cp-btn-compact"
              disabled={records.isFetching || !online}
              onClick={() => void records.refetch()}
            >
              <RefreshCw size={14} className={records.isFetching ? 'spin' : undefined} aria-hidden="true" />
              Refresh
            </button>
            <button
              type="button"
              className="button primary cp-btn-compact"
              disabled={blocked}
              onClick={() => {
                setPreselectedDiscoveryId(undefined);
                setCommissioning(true);
              }}
            >
              <Plus size={15} aria-hidden="true" /> Commission Device
            </button>
          </div>
        }
      />

      <WorkerProgress health={records.data.worker_health} />

      {writesBlocked && (
        <div className="infra-notice infra-site-link cp-notice-warning">
          <p role="status">Showing the last received gateway records. Verify the connection and site access before submitting.</p>
          <button
            type="button"
            className="button secondary cp-btn-compact"
            disabled={records.isFetching}
            onClick={() => void records.refetch()}
          >
            Refresh gateway records
          </button>
        </div>
      )}

      {(message || reply || retry) && (
        <div className="infra-notice infra-site-link cp-notice-banner">
          {message && <p role={mutation.isError ? 'alert' : 'status'}>{message}</p>}
          {reply && replyState && <p role="status">Command {reply.command_id}: {commandLabels[replyState] ?? replyState}.</p>}
          {recovered && (
            <button
              type="button"
              className="button secondary cp-btn-compact"
              onClick={() => {
                setReply({ command_id: recovered.id, state: recovered.state });
                setRetry(undefined);
                setMessage('');
                reset();
                commandHistory.current?.focus();
              }}
            >
              Review recovered command
            </button>
          )}
          {retry && (
            <button
              type="button"
              className="button secondary cp-btn-compact"
              disabled={writesBlocked || mutation.isPending || records.isFetching}
              onClick={() => submit(retry)}
            >
              Retry same request
            </button>
          )}
        </div>
      )}

      <MasterDetailSplit
        master={
          <GatewayDirectory
            gateways={records.data.gateways}
            selectedGatewayId={selectedGateway?.id ?? null}
            onSelectGateway={handleSelectGateway}
            nodeMap={nodeMap}
            site={site}
            blocked={blocked}
            registrationError={registrationError}
            onRegister={(data) => submit({ type: 'gateway', data })}
            resetSignal={resetSignal}
            clearRegistrationSignal={clearRegistrationSignal}
          />
        }
        detail={
          <GatewayDetailWorkspace
            site={site}
            selectedGateway={selectedGateway}
            readyGateways={readyGateways}
            devices={records.data.devices}
            discoveries={records.data.discoveries}
            commands={records.data.commands}
            nodeMap={nodeMap}
            diagnosticGateway={diagnosticGateway}
            onDiagnosticGatewayChange={setDiagnosticGateway}
            diagnosticNode={diagnosticNode}
            onDiagnosticNodeChange={setDiagnosticNode}
            diagnosticError={diagnosticError}
            reply={reply}
            blocked={blocked}
            onGatewayAction={(data) => submit({ type: 'gateway', data })}
            onRunDiagnostic={(data) => submit({ type: 'command', data })}
            onCommissionDiscovery={(discoveryId) => {
              setPreselectedDiscoveryId(discoveryId);
              setCommissioning(true);
            }}
            diagnosticInputRef={diagnosticsRef}
          />
        }
      />

      <CommandHistoryTable
        commands={records.data.commands}
        gateways={records.data.gateways}
        blocked={blocked}
        headingRef={commandHistory}
        onRetryCommand={(data) => submit({ type: 'command', data })}
        onOpenCommission={() => {
          setPreselectedDiscoveryId(undefined);
          setCommissioning(true);
        }}
        onFocusDiagnostics={() => {
          const target = diagnosticsRef.current?.querySelector<HTMLElement>('button[role="combobox"]');
          target?.focus();
          diagnosticsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }}
      />

      <ProcessingEvidence
        data={records.data.processing_diagnostics}
        mqtt={records.data.worker_health?.mqtt?.metrics}
        collapsible
        defaultOpen={false}
      />

      <CommissioningModal
        isOpen={commissioning}
        preselectedDiscoveryId={preselectedDiscoveryId}
        onClose={() => {
          setCommissioning(false);
          setPreselectedDiscoveryId(undefined);
        }}
        onQueued={() => {
          setCommissioning(false);
          setPreselectedDiscoveryId(undefined);
          requestAnimationFrame(() => commandHistory.current?.focus());
        }}
      />
    </div>
  );
}
