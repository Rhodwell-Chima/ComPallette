import { useEffect, useMemo, useState } from 'react';
import { Eye, RotateCcw, Search, Terminal, Timer } from 'lucide-react';
import { Link } from 'react-router-dom';
import { ActionEmptyState, ControlPanel, PanelHeader } from '../../platform/ControlPanel';
import { StatusBadge } from '../../platform/StatusBadge';
import { SlideOverDrawer } from '../../platform/SlideOverDrawer';
import type { CommandRecord, CommandRequest, GatewayRecord } from '../../services/platformContracts';
import {
  commandLabels,
  commandRemainingMs,
  commandTone,
  formatCountdown,
  gatewayOperationId,
  isCommandActive,
} from '../../services/gatewayWorkflow';

export interface CommandHistoryTableProps {
  commands: CommandRecord[];
  gateways: GatewayRecord[];
  blocked: boolean;
  headingRef: React.Ref<HTMLHeadingElement>;
  onRetryCommand: (input: CommandRequest) => void;
  onOpenCommission: () => void;
  onFocusDiagnostics: () => void;
}

type KindFilter = 'ALL' | 'DIAGNOSTIC' | 'PROVISION';
type StateFilter = 'ALL' | 'ACTIVE' | 'CONFIRMED' | 'FAILED';

const stamp = (value: string | null | undefined) =>
  value && Number.isFinite(Date.parse(value))
    ? <time dateTime={value}>{new Date(value).toLocaleString()}</time>
    : 'Unavailable';

export function CommandHistoryTable({
  commands,
  gateways,
  blocked,
  headingRef,
  onRetryCommand,
  onOpenCommission,
  onFocusDiagnostics,
}: CommandHistoryTableProps) {
  const [kindFilter, setKindFilter] = useState<KindFilter>('ALL');
  const [stateFilter, setStateFilter] = useState<StateFilter>('ALL');
  const [search, setSearch] = useState('');
  const [inspectedId, setInspectedId] = useState<string | null>(null);
  const [nowMs, setNowMs] = useState(() => Date.now());

  const hasActive = useMemo(() => commands.some((c) => isCommandActive(c.state)), [commands]);

  useEffect(() => {
    setNowMs(Date.now());
    if (!hasActive) return;
    const timer = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [hasActive, commands]);

  const gatewayById = useMemo(() => {
    const map = new Map<number, GatewayRecord>();
    for (const gw of gateways) map.set(gw.id, gw);
    return map;
  }, [gateways]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return commands.filter((cmd) => {
      if (kindFilter !== 'ALL' && cmd.kind !== kindFilter) return false;
      const active = isCommandActive(cmd.state);
      if (stateFilter === 'ACTIVE' && !active) return false;
      if (stateFilter === 'CONFIRMED' && cmd.state !== 'DEVICE_CONFIRMED') return false;
      if (stateFilter === 'FAILED' && cmd.state !== 'EXPIRED' && cmd.state !== 'REJECTED') return false;
      if (q) {
        const gwName = gatewayById.get(cmd.gateway_id)?.node_id ?? '';
        const text = `${cmd.node_id} ${cmd.id} ${gwName}`.toLowerCase();
        if (!text.includes(q)) return false;
      }
      return true;
    });
  }, [commands, kindFilter, stateFilter, search, gatewayById]);

  const inspectedCommand = useMemo(
    () => commands.find((cmd) => cmd.id === inspectedId),
    [commands, inspectedId],
  );

  const hasFilters = kindFilter !== 'ALL' || stateFilter !== 'ALL' || search.trim().length > 0;

  return (
    <>
      <ControlPanel aria-labelledby="command-history" className="cp-history-panel">
        <PanelHeader
          title="Command history"
          titleId="command-history"
          titleRef={headingRef}
          titleTabIndex={-1}
          subtitle="Device confirmation establishes execution. An expired command reached its deadline before confirmation."
          badge={<StatusBadge variant="neutral" size="sm">{filtered.length} / {commands.length}</StatusBadge>}
        />

        {commands.length > 0 && (
          <div className="cp-history-toolbar">
            <div className="segmented" role="group" aria-label="Filter by command kind">
              {([
                ['ALL', 'All'],
                ['DIAGNOSTIC', 'Diagnostics'],
                ['PROVISION', 'Provisioning'],
              ] as const).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  className={kindFilter === key ? 'active' : undefined}
                  onClick={() => setKindFilter(key)}
                >
                  {label}
                </button>
              ))}
            </div>

            <div className="cp-history-toolbar-right">
              <select
                aria-label="Filter by command state"
                className="cp-compact-select"
                value={stateFilter}
                onChange={(event) => setStateFilter(event.target.value as StateFilter)}
              >
                <option value="ALL">All states</option>
                <option value="ACTIVE">In progress</option>
                <option value="CONFIRMED">Confirmed</option>
                <option value="FAILED">Expired / Rejected</option>
              </select>

              <label className="cp-search-box cp-history-search">
                <Search size={14} aria-hidden="true" />
                <input
                  type="search"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="Search node or command ID…"
                  aria-label="Search commands"
                />
              </label>
            </div>
          </div>
        )}

        {commands.length === 0 ? (
          <div className="cp-panel-body">
            <ActionEmptyState
              icon={<Terminal size={22} />}
              title="No commands recorded for this site"
              description="Dispatch a 30-second device diagnostic probe or commission discovered hardware to track execution and confirmation receipts here."
              actions={
                <>
                  <button type="button" className="button primary cp-btn-compact" disabled={blocked} onClick={onOpenCommission}>
                    Commission discovered hardware
                  </button>
                  <button type="button" className="button secondary cp-btn-compact" onClick={onFocusDiagnostics}>
                    Run diagnostic
                  </button>
                </>
              }
            />
          </div>
        ) : filtered.length === 0 ? (
          <div className="cp-panel-body">
            <ActionEmptyState
              compact
              icon={<Search size={20} />}
              title="No matching commands"
              description="No commands match your active kind, state, or search filters."
              actions={
                <button
                  type="button"
                  className="button secondary cp-btn-compact"
                  onClick={() => {
                    setKindFilter('ALL');
                    setStateFilter('ALL');
                    setSearch('');
                  }}
                >
                  Clear filters
                </button>
              }
            />
          </div>
        ) : (
          <div className="table-scroll cp-history-table-wrap">
            <table className="cp-history-table">
              <thead>
                <tr>
                  <th scope="col">Timestamp / Deadline</th>
                  <th scope="col">Gateway / Device</th>
                  <th scope="col">Command</th>
                  <th scope="col">Confirmation Status / TTL</th>
                  <th scope="col" className="cp-col-actions">Actions</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((command) => {
                  const gw = gatewayById.get(command.gateway_id);
                  const remaining = commandRemainingMs(command.expires_at, nowMs);
                  const active = isCommandActive(command.state);
                  const deadlineElapsed = active && remaining !== null && remaining <= 0;

                  return (
                    <tr key={command.id} className="cp-history-row">
                      <td className="tabular-nums">
                        <div className="cp-cell-primary">
                          {command.created_at ? stamp(command.created_at) : stamp(command.expires_at)}
                        </div>
                        <small className="muted">Expires {stamp(command.expires_at)}</small>
                      </td>
                      <td>
                        <div className="cp-cell-primary">
                          <Link to={`/devices/${encodeURIComponent(command.node_id)}`} className="cp-inline-link">
                            {command.node_id}
                          </Link>
                        </div>
                        <small className="muted">via {gw?.node_id ?? `Gateway #${command.gateway_id}`}</small>
                      </td>
                      <td>
                        <div className="cp-cell-primary">
                          {command.kind === 'PROVISION' ? 'Provisioning' : 'Diagnostics'}
                        </div>
                        <small className="muted cp-command-uuid">· Command {command.id}</small>
                      </td>
                      <td>
                        <div className="cp-status-ttl-cell">
                          <StatusBadge
                            variant={deadlineElapsed ? 'timeout' : commandTone(command.state)}
                            size="sm"
                            dot
                            pulse={active && !deadlineElapsed}
                          >
                            {commandLabels[command.state] ?? command.state}
                          </StatusBadge>
                          {active && remaining !== null && (
                            <span className="cp-ttl-inline tabular-nums">
                              <Timer size={12} aria-hidden="true" />{' '}
                              {remaining > 0 ? `${formatCountdown(remaining)} left` : 'Deadline elapsed'}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="cp-col-actions">
                        <div className="cp-row-actions">
                          {command.can_retry_provisioning && (
                            <button
                              type="button"
                              className="button secondary cp-btn-compact"
                              disabled={blocked}
                              onClick={() =>
                                onRetryCommand({
                                  operation_id: gatewayOperationId(),
                                  kind: 'PROVISION',
                                  gateway_id: command.gateway_id,
                                  retry_command_id: command.id,
                                })
                              }
                            >
                              <RotateCcw size={13} aria-hidden="true" /> Retry provisioning{' '}
                              <span className="sr-only">for {command.node_id}</span>
                            </button>
                          )}
                          <button
                            type="button"
                            className="button ghost cp-btn-compact"
                            onClick={() => setInspectedId(command.id)}
                          >
                            <Eye size={13} aria-hidden="true" /> Inspect
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {hasFilters && filtered.length > 0 && (
          <div className="cp-history-footer">
            <span className="muted">Showing {filtered.length} of {commands.length} recorded commands</span>
            <button
              type="button"
              className="button ghost cp-btn-compact"
              onClick={() => {
                setKindFilter('ALL');
                setStateFilter('ALL');
                setSearch('');
              }}
            >
              Reset filters
            </button>
          </div>
        )}
      </ControlPanel>

      <SlideOverDrawer
        isOpen={Boolean(inspectedCommand)}
        onClose={() => setInspectedId(null)}
        title={inspectedCommand ? `${inspectedCommand.kind === 'PROVISION' ? 'Provisioning' : 'Diagnostic'} Command` : 'Command'}
        subtitle={inspectedCommand ? `Command ${inspectedCommand.id}` : undefined}
        badge={
          inspectedCommand ? (
            <StatusBadge variant={commandTone(inspectedCommand.state)} dot>
              {commandLabels[inspectedCommand.state] ?? inspectedCommand.state}
            </StatusBadge>
          ) : undefined
        }
        footer={
          inspectedCommand?.can_retry_provisioning ? (
            <button
              type="button"
              className="button primary cp-btn-compact"
              disabled={blocked}
              onClick={() => {
                onRetryCommand({
                  operation_id: gatewayOperationId(),
                  kind: 'PROVISION',
                  gateway_id: inspectedCommand.gateway_id,
                  retry_command_id: inspectedCommand.id,
                });
                setInspectedId(null);
              }}
            >
              <RotateCcw size={14} aria-hidden="true" /> Retry provisioning
            </button>
          ) : undefined
        }
      >
        {inspectedCommand && (
          <div className="cp-drawer-sections">
            <dl className="cp-drawer-dl">
              <div>
                <dt>Target device</dt>
                <dd>
                  <Link to={`/devices/${encodeURIComponent(inspectedCommand.node_id)}`} className="cp-inline-link">
                    {inspectedCommand.node_id}
                  </Link>
                </dd>
              </div>
              <div>
                <dt>Routing gateway</dt>
                <dd>{gatewayById.get(inspectedCommand.gateway_id)?.node_id ?? `Gateway #${inspectedCommand.gateway_id}`}</dd>
              </div>
              <div>
                <dt>Created at</dt>
                <dd>{stamp(inspectedCommand.created_at)}</dd>
              </div>
              <div>
                <dt>Sent at</dt>
                <dd>{stamp(inspectedCommand.sent_at)}</dd>
              </div>
              <div>
                <dt>Expires at</dt>
                <dd>{stamp(inspectedCommand.expires_at)}</dd>
              </div>
              <div>
                <dt>Delivery attempts</dt>
                <dd className="tabular-nums">
                  {typeof inspectedCommand.attempts === 'number' ? inspectedCommand.attempts : 'Unavailable'}
                </dd>
              </div>
            </dl>

            <div className="cp-drawer-json-block">
              <h3>Command payload</h3>
              <pre>{JSON.stringify(inspectedCommand.payload ?? {}, null, 2)}</pre>
            </div>

            <div className="cp-drawer-json-block">
              <h3>Device confirmation result</h3>
              <pre>{JSON.stringify(inspectedCommand.result ?? {}, null, 2)}</pre>
            </div>
          </div>
        )}
      </SlideOverDrawer>
    </>
  );
}
