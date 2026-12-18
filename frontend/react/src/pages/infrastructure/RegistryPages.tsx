import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Activity, ArrowRight, Cpu, Eye, Plus, Radio, RefreshCw, Search, ShieldAlert, WifiOff } from 'lucide-react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { CommissioningModal } from '../../components/CommissioningModal';
import { usePlatform } from '../../platform/PlatformContext';
import { navigation } from '../../platform/navigation/config';
import { POLL_OPERATIONAL_MS } from '../../platform/queryKeys';
import { Pagination } from '../../platform/pagination';
import { ActionEmptyState, ControlPanel, MetricStrip, PanelHeader } from '../../platform/ControlPanel';
import { SlideOverDrawer } from '../../platform/SlideOverDrawer';
import { StatusBadge, type StatusBadgeVariant } from '../../platform/StatusBadge';
import { ErrorState, LoadingState, LocationLabel, PageHeader, formatTimestamp } from '../../platform/ui';
import { platformApi } from '../../services/api';
import { ageLabel, currentLocation } from '../../utils/observation';
import { dashboardTimeFormatter } from '../dashboard/DashboardPanels';
import { monitoringTimeZone, numberValue, validTimestamp } from '../dashboard/dashboardModel';
import { deniedDeviceAccess, recordScope, reportingLabels, reportingStatus, roleLabels, useDeviceRegistry, type ReportingStatus } from './registry';
import type { NodeItem } from '../../types';
import './infrastructure.css';

const statuses = Object.keys(reportingLabels) as ReportingStatus[];
const pageSizes = [10, 25, 50, 100];
let returnFocus: { key: string; site?: number; nodeId: string } | undefined;

export function rememberDeviceFocus(key: string, site: number | undefined, nodeId: string) {
  returnFocus = { key, site, nodeId };
}

function reportingTone(state: ReportingStatus): StatusBadgeVariant {
  switch (state) {
    case 'online':
      return 'online';
    case 'stale':
      return 'stale';
    case 'offline':
      return 'offline';
    case 'never':
      return 'neutral';
    default:
      return 'warning';
  }
}

function RegistryWorkspace({ overview = false }: { overview?: boolean }) {
  const { selectedSiteId, selectedSite, sites, setSelectedSiteId, can, scopeUnverified } = usePlatform();
  const { query, online } = useDeviceRegistry();
  const summaryQuery = useQuery({
    queryKey: ['system-summary', selectedSiteId],
    queryFn: ({ signal }) => platformApi.systemSummary(selectedSiteId!, signal),
    enabled: Boolean(overview && selectedSiteId),
    refetchInterval: POLL_OPERATIONAL_MS,
    retry: 1,
  });
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const list = useRef<HTMLElement>(null);
  const [commissionOpen, setCommissionOpen] = useState(false);
  const [inspectedId, setInspectedId] = useState<string | null>(null);
  const timeZone = monitoringTimeZone(selectedSite?.timezone);
  const formatTime = dashboardTimeFormatter(timeZone);
  const linkedSite = params.get('site');
  const siteMatches = linkedSite === null || linkedSite === String(selectedSiteId);
  const requestedSite = siteMatches ? undefined : sites?.find(site => String(site.id) === linkedSite);
  const filters = siteMatches ? params : new URLSearchParams();
  const registrySearch = new URLSearchParams({ ...Object.fromEntries(filters), site: String(selectedSiteId) }).toString();
  const statusParam = filters.get('status') as ReportingStatus;
  const status = statuses.includes(statusParam) ? statusParam : '';
  const roleParam = filters.get('role') ?? '';
  const role = Object.keys(roleLabels).includes(roleParam) ? roleParam : '';
  const scopeParam = filters.get('scope');
  const scope = scopeParam === 'archived' || scopeParam === 'simulated' ? scopeParam : 'active';
  const search = (filters.get('q') ?? '').slice(0, 64);
  const searchTerm = search.trim().toLowerCase();
  const sizeParam = Number(filters.get('size'));
  const pageSize = pageSizes.includes(sizeParam) ? sizeParam : 25;
  const pageParam = Number(filters.get('page'));
  const requestedPage = Number.isSafeInteger(pageParam) && pageParam > 1 ? pageParam : 1;
  const denied = deniedDeviceAccess(query.error);
  const nodes = denied ? undefined : query.data?.nodes;

  const { counts, matching, roleCounts, activeTotal } = useMemo(() => {
    const nextCounts = { online: 0, stale: 0, offline: 0, never: 0, unknown: 0 };
    const nextRoles = new Map<string, number>();
    let nextActiveTotal = 0;
    const nextMatching = (nodes ?? []).filter(node => {
      const nodeScope = recordScope(node, query.dataUpdatedAt);
      const nodeStatus = reportingStatus(node, query.dataUpdatedAt);
      if (nodeScope === 'active') {
        nextCounts[nodeStatus] += 1;
        nextActiveTotal += 1;
        const roleKey = node.role || 'UNKNOWN';
        nextRoles.set(roleKey, (nextRoles.get(roleKey) ?? 0) + 1);
      }
      return !overview && nodeScope === scope && (!status || nodeStatus === status)
        && (!role || node.role === role) && node.node_id.toLowerCase().includes(searchTerm);
    }).sort((a, b) => a.node_id.localeCompare(b.node_id));
    return {
      counts: nextCounts,
      matching: nextMatching,
      roleCounts: [...nextRoles.entries()].sort((a, b) => b[1] - a[1]),
      activeTotal: nextActiveTotal,
    };
  }, [nodes, overview, query.dataUpdatedAt, role, scope, searchTerm, status]);

  const totalPages = Math.max(1, Math.ceil(matching.length / pageSize));
  const page = Math.min(requestedPage, totalPages);
  const allowCommission = !!selectedSiteId && can('manage_devices') && !scopeUnverified && !denied;

  const inspectedNode = useMemo<NodeItem | undefined>(
    () => nodes?.find(n => n.node_id === inspectedId),
    [nodes, inspectedId],
  );

  useEffect(() => {
    if (!nodes || page === requestedPage) return;
    setParams(current => {
      const next = new URLSearchParams(current);
      if (page === 1) next.delete('page');
      else next.set('page', String(page));
      return next;
    }, { replace: true, preventScrollReset: true });
  }, [nodes, page, requestedPage, setParams]);

  useEffect(() => {
    if (!allowCommission) setCommissionOpen(false);
  }, [allowCommission]);

  useEffect(() => {
    if (denied) setInspectedId(null);
  }, [denied]);

  useEffect(() => {
    if (overview || !nodes || !returnFocus || returnFocus.site !== selectedSiteId || returnFocus.key !== location.key) return;
    const nodeId = returnFocus.nodeId;
    const frame = requestAnimationFrame(() => {
      returnFocus = undefined;
      const row = [...(list.current?.querySelectorAll<HTMLAnchorElement>('[data-registry-device]') ?? [])]
        .find(anchor => anchor.dataset.registryDevice === nodeId);
      (row ?? list.current?.querySelector<HTMLInputElement>('input'))?.focus();
    });
    return () => cancelAnimationFrame(frame);
  }, [location.key, nodes, overview, selectedSiteId]);

  function update(values: Record<string, string>, replace = false) {
    const next = new URLSearchParams(params);
    if (!siteMatches) {
      for (const key of ['q', 'status', 'role', 'scope', 'page', 'size']) next.delete(key);
    }
    next.set('site', String(selectedSiteId));
    for (const [key, value] of Object.entries(values)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setParams(next, { replace, preventScrollReset: true });
  }

  const hasFilters = Boolean(search || status || role || scope !== 'active');

  return (
    <div className="infra-workspace cp-devices-workspace">
      <PageHeader
        title={overview ? 'Infrastructure' : 'Devices'}
        description={`${selectedSite?.name ?? (selectedSiteId ? 'Selected site' : 'No site selected')} · ${timeZone}`}
        actions={
          selectedSiteId ? (
            <div className="cp-header-actions">
              {overview && selectedSiteId && (
                <span className="cp-refresh-pill muted tabular-nums">
                  {summaryQuery.isError
                    ? 'Site packet receipt unavailable'
                    : summaryQuery.data?.last_packet_received_ms
                    ? `Last site packet (server receipt): ${formatTimestamp(summaryQuery.data.last_packet_received_ms)}`
                    : summaryQuery.data
                    ? 'No packets recorded for this site'
                    : 'Checking site ingress…'}
                </span>
              )}
              {nodes && (
                <span className="cp-refresh-pill muted tabular-nums">
                  Registry fetched {formatTime(query.dataUpdatedAt)}
                </span>
              )}
              <button
                type="button"
                className="button secondary cp-btn-compact"
                disabled={query.isFetching || !online}
                onClick={() => void query.refetch()}
              >
                <RefreshCw size={14} className={query.isFetching ? 'spin' : undefined} aria-hidden="true" />
                {query.isFetching ? 'Refreshing…' : 'Refresh registry'}
              </button>
              {!overview && allowCommission && (
                <button
                  type="button"
                  className="button primary cp-btn-compact"
                  onClick={() => setCommissionOpen(true)}
                >
                  <Plus size={15} aria-hidden="true" /> Commission Device
                </button>
              )}
            </div>
          ) : undefined
        }
      />

      {!online && <p className="infra-notice cp-notice-warning" role="status">Browser offline. Previously loaded registry records may still be available.</p>}
      {scopeUnverified && <p className="infra-notice cp-notice-warning" role="status">Site access could not be refreshed.</p>}
      {!overview && !siteMatches && (requestedSite
        ? <div className="infra-notice infra-site-link cp-notice-banner"><span>This link was opened for {requestedSite.name}.</span>
          <button type="button" className="button secondary cp-btn-compact" onClick={() => setSelectedSiteId(requestedSite.id)}>Switch to linked site</button></div>
        : <p className="infra-notice cp-notice-banner" role="status">The linked site is unavailable. Showing devices for the selected site.</p>)}
      {nodes && query.isError && <p className="infra-notice cp-notice-warning" role="alert">Registry refresh failed. Showing previously loaded records.</p>}

      {!selectedSiteId ? (
        <ActionEmptyState
          icon={<Cpu size={22} />}
          title="No site selected"
          description="Select a site in the top bar to inspect its device registry."
        />
      ) : denied ? (
        <ErrorState message="The registry is outside your access or the site is no longer available." />
      ) : !nodes ? (
        query.isError ? (
          <ErrorState message="The device registry could not be loaded." retry={() => void query.refetch()} />
        ) : (
          <LoadingState label={online ? 'Loading device registry…' : 'Waiting for a connection…'} />
        )
      ) : overview ? (
        <div className="infra-overview-stack">
          <ControlPanel aria-labelledby="reporting-heading" className="infra-reporting">
            <PanelHeader
              title="Device reporting"
              titleId="reporting-heading"
              subtitle={`Active registry (${activeTotal} nodes) · Excludes archived records and simulated reports`}
            />
            <ul className="infra-counts">
              {statuses.map(key => {
                const share = activeTotal > 0 ? Math.round((counts[key] / activeTotal) * 100) : 0;
                const StatusIcon = key === 'online' ? Activity : key === 'offline' ? WifiOff : key === 'stale' ? ShieldAlert : Cpu;
                return (
                  <li key={key} data-status={key}>
                    <Link to={`/devices?site=${selectedSiteId}&status=${key}`}>
                      <span className="infra-kpi-label">{reportingLabels[key]}</span>
                      <strong className="tabular-nums">{counts[key]}</strong>
                      <StatusIcon size={18} className="infra-kpi-icon" aria-hidden="true" />
                      <div className="infra-kpi-meter" aria-hidden="true">
                        <div className="capsule-meter">
                          <div className="capsule-meter-fill" style={{ width: `${share}%` }} />
                        </div>
                        <span className="tabular-nums">{share}%</span>
                      </div>
                    </Link>
                  </li>
                );
              })}
            </ul>
          </ControlPanel>

          <div className="infra-overview-grid">
            <ControlPanel aria-labelledby="role-breakdown-heading">
              <PanelHeader
                title="Hardware by role"
                titleId="role-breakdown-heading"
                subtitle="Distribution across active nodes at this site"
              />
              {roleCounts.length > 0 ? (
                <ul className="infra-role-bars">
                  {roleCounts.map(([roleKey, count]) => {
                    const pct = activeTotal > 0 ? Math.round((count / activeTotal) * 100) : 0;
                    const label = (roleLabels as Record<string, string>)[roleKey] ?? roleKey;
                    return (
                      <li key={roleKey}>
                        <Link to={`/devices?site=${selectedSiteId}&role=${encodeURIComponent(roleKey)}`}>
                          <div className="infra-role-meta">
                            <span>{label}</span>
                            <strong className="tabular-nums">{count} ({pct}%)</strong>
                          </div>
                          <div className="capsule-meter" aria-hidden="true">
                            <div className="capsule-meter-fill" style={{ width: `${pct}%` }} />
                          </div>
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="p-4 text-sm text-[var(--muted)]">No active nodes registered for this site.</p>
              )}
            </ControlPanel>

            <ControlPanel aria-labelledby="infra-workspaces-heading" className="infra-destinations">
              <PanelHeader
                title="Infrastructure workspaces"
                titleId="infra-workspaces-heading"
                subtitle="Direct management routes"
              />
              <ul>
                <li>
                  <Link to={`/devices?site=${selectedSiteId}`}>
                    <Cpu size={16} aria-hidden="true" />
                    <span>All Registered Devices</span>
                    <ArrowRight size={15} aria-hidden="true" />
                  </Link>
                </li>
                <li>
                  <Link to={`/devices?site=${selectedSiteId}&status=online`}>
                    <Activity size={16} aria-hidden="true" />
                    <span>Healthy Online Nodes</span>
                    <ArrowRight size={15} aria-hidden="true" />
                  </Link>
                </li>
                <li>
                  <Link to={`/devices?site=${selectedSiteId}&status=offline`}>
                    <WifiOff size={16} aria-hidden="true" />
                    <span>Offline Nodes Requiring Review</span>
                    <ArrowRight size={15} aria-hidden="true" />
                  </Link>
                </li>
                <li>
                  <Link to={`/devices?site=${selectedSiteId}&scope=archived`}>
                    <Eye size={16} aria-hidden="true" />
                    <span>Archived Hardware Records</span>
                    <ArrowRight size={15} aria-hidden="true" />
                  </Link>
                </li>
              </ul>
            </ControlPanel>
          </div>
        </div>
      ) : (
        <>
          <MetricStrip aria-label="Active fleet reporting summary" className="cp-devices-summary-strip">
            {statuses.map(key => {
              const active = scope === 'active' && status === key;
              return (
                <button
                  key={key}
                  type="button"
                  aria-pressed={active}
                  className={active ? 'cp-device-stat-pill is-active' : 'cp-device-stat-pill'}
                  onClick={() => update({ scope: '', status: active ? '' : key, page: '' })}
                >
                  <span className="cp-device-stat-top">
                    <StatusBadge variant={reportingTone(key)} size="sm" dot>
                      {reportingLabels[key]}
                    </StatusBadge>
                  </span>
                  <strong className="tabular-nums">{counts[key]}</strong>
                </button>
              );
            })}
          </MetricStrip>

          <section className="panel cp-panel infra-registry" aria-label="Device registry" ref={list}>
            <PanelHeader
              title="Device registry"
              subtitle={
                <span role="status">
                  {matching.length} {matching.length === 1 ? 'device' : 'devices'} · Page {page} of {totalPages}
                </span>
              }
              actions={
                hasFilters ? (
                  <button
                    type="button"
                    className="button secondary cp-btn-compact"
                    onClick={() => update({ q: '', status: '', role: '', scope: '', page: '' })}
                  >
                    Clear filters
                  </button>
                ) : undefined
              }
            />

            <div className="infra-filters cp-devices-filters">
              <label>
                Device ID
                <input
                  type="search"
                  maxLength={64}
                  value={search}
                  placeholder="Search device IDs"
                  onChange={event => update({ q: event.target.value, page: '' }, true)}
                />
              </label>
              <label>
                Reporting status
                <select value={status} onChange={event => update({ status: event.target.value, page: '' })}>
                  <option value="">All statuses</option>
                  {statuses.map(key => <option key={key} value={key}>{reportingLabels[key]}</option>)}
                </select>
              </label>
              <label>
                Role
                <select value={role} onChange={event => update({ role: event.target.value, page: '' })}>
                  <option value="">All roles</option>
                  {Object.entries(roleLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                </select>
              </label>
              <label>
                Records
                <select
                  value={scope}
                  onChange={event => update({ scope: event.target.value === 'active' ? '' : event.target.value, page: '' })}
                >
                  <option value="active">Active registry</option>
                  <option value="archived">Archived</option>
                  <option value="simulated">Simulated reports</option>
                </select>
              </label>
            </div>

            {matching.length ? (
              <div className="table-scroll infra-table cp-devices-table-wrap" role="region" aria-label="Device results" tabIndex={0}>
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Device ID</th>
                      <th scope="col">Reporting status</th>
                      <th scope="col">Last report</th>
                      <th scope="col">Role</th>
                      <th scope="col">Recorded zone</th>
                      <th scope="col">Power / Heap</th>
                      <th scope="col" className="cp-col-actions">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {matching.slice((page - 1) * pageSize, page * pageSize).map(node => {
                      const state = reportingStatus(node, query.dataUpdatedAt);
                      const hasValidReport = validTimestamp(node.last_seen_ts) && node.last_seen_ts <= query.dataUpdatedAt;
                      const batt = hasValidReport && numberValue(node.battery_v) && node.battery_v > 0
                        ? `${node.battery_v.toFixed(2)} V`
                        : 'Unavailable';
                      const heap = hasValidReport && Number.isFinite(node.free_heap) && node.free_heap > 0
                        ? `${Math.round(node.free_heap / 1024)} KiB`
                        : 'Unavailable';

                      return (
                        <tr key={node.node_id}>
                          <th scope="row">
                            <Link
                              data-registry-device={node.node_id}
                              to={`/devices/${encodeURIComponent(node.node_id)}`}
                              state={{ registrySearch, registrySite: selectedSiteId, registryKey: location.key }}
                              onClick={() => rememberDeviceFocus(location.key, selectedSiteId, node.node_id)}
                            >
                              {node.node_id}
                            </Link>
                            {node.hardware_id && <small className="muted cp-command-uuid">{node.hardware_id}</small>}
                          </th>
                          <td>
                            <ReportingLabel state={state} />
                            <small>{ageLabel(node.communication_observation_age_ms)} · As of last refresh</small>
                          </td>
                          <td className="tabular-nums">
                            {hasValidReport
                              ? <time dateTime={new Date(node.last_seen_ts).toISOString()}>{formatTime(node.last_seen_ts)}</time>
                              : 'Unavailable'}
                          </td>
                          <td>
                            <StatusBadge variant="neutral" size="sm">{roleLabels[node.role] ?? node.role}</StatusBadge>
                          </td>
                          <td>
                            <LocationLabel
                              evidence={node.location_evidence ?? 'UNKNOWN'}
                              zone={node.zone_name || node.current_zone}
                              isCurrent={currentLocation(node)}
                            />
                          </td>
                          <td className="tabular-nums">
                            <div className="cp-cell-primary">{batt}</div>
                            <small className="muted">Heap {heap}</small>
                          </td>
                          <td className="cp-col-actions">
                            <button
                              type="button"
                              className="button ghost cp-btn-compact"
                              aria-label={`Inspect ${node.node_id}`}
                              onClick={() => setInspectedId(node.node_id)}
                            >
                              <Eye size={13} aria-hidden="true" /> Inspect
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="cp-panel-body">
                <ActionEmptyState
                  icon={<Search size={20} />}
                  title="No matching devices"
                  description={nodes.length ? 'Adjust the registry filters to find other devices.' : 'This site has no device records.'}
                  actions={
                    <>
                      {hasFilters && (
                        <button
                          type="button"
                          className="button secondary cp-btn-compact"
                          onClick={() => update({ q: '', status: '', role: '', scope: '', page: '' })}
                        >
                          Reset registry filters
                        </button>
                      )}
                      {allowCommission && (
                        <button type="button" className="button primary cp-btn-compact" onClick={() => setCommissionOpen(true)}>
                          Commission discovered hardware
                        </button>
                      )}
                    </>
                  }
                />
              </div>
            )}

            <div className="infra-pagination">
              <Pagination
                currentPage={page}
                totalPages={totalPages}
                pageSize={pageSize}
                totalItems={matching.length}
                pageSizeOptions={pageSizes}
                enableKeyboardNavigation={false}
                onPageChange={value => update({ page: value === 1 ? '' : String(value) })}
                onPageSizeChange={value => update({ size: String(value), page: '' })}
              />
            </div>
          </section>
        </>
      )}

      {overview && (
        <ControlPanel aria-labelledby="destinations-heading" className="infra-destinations">
          <PanelHeader title="Infrastructure tools" titleId="destinations-heading" />
          <ul>
            {[navigation.gateways, navigation.sites, navigation.integrations].map(item => {
              if ('capability' in item && (!can(item.capability) || scopeUnverified || denied)) return null;
              const Icon = item.icon;
              return (
                <li key={item.id}>
                  <Link to={item.to}>
                    <Icon size={18} aria-hidden="true" />
                    <span>{item.label}</span>
                    <ArrowRight size={16} aria-hidden="true" />
                  </Link>
                </li>
              );
            })}
          </ul>
        </ControlPanel>
      )}

      {allowCommission && commissionOpen && (
        <CommissioningModal isOpen onClose={() => setCommissionOpen(false)} />
      )}

      <SlideOverDrawer
        isOpen={Boolean(inspectedNode)}
        onClose={() => setInspectedId(null)}
        title={inspectedNode?.node_id ?? 'Device'}
        subtitle={inspectedNode ? `${roleLabels[inspectedNode.role] ?? inspectedNode.role}${inspectedNode.hardware_id ? ` · Hardware ${inspectedNode.hardware_id}` : ''}` : undefined}
        badge={
          inspectedNode ? (
            <ReportingLabel state={reportingStatus(inspectedNode, query.dataUpdatedAt)} />
          ) : undefined
        }
        footer={
          inspectedNode ? (
            <>
              <Link
                to="/gateways"
                className="button secondary cp-btn-compact"
                onClick={() => setInspectedId(null)}
              >
                Gateways &amp; diagnostics
              </Link>
              <Link
                to={`/devices/${encodeURIComponent(inspectedNode.node_id)}`}
                state={{ registrySearch, registrySite: selectedSiteId, registryKey: location.key }}
                className="button primary cp-btn-compact"
                onClick={() => {
                  rememberDeviceFocus(location.key, selectedSiteId, inspectedNode.node_id);
                  setInspectedId(null);
                }}
              >
                Open full evidence
              </Link>
            </>
          ) : undefined
        }
      >
        {inspectedNode && (() => {
          const hasReport = validTimestamp(inspectedNode.last_seen_ts) && inspectedNode.last_seen_ts <= query.dataUpdatedAt;
          return (
            <div className="cp-drawer-sections">
              <dl className="cp-drawer-dl">
                <div>
                  <dt>Last report</dt>
                  <dd className="tabular-nums">
                    {hasReport ? formatTime(inspectedNode.last_seen_ts) : 'Unavailable'}
                  </dd>
                </div>
                <div>
                  <dt>Observation age</dt>
                  <dd className="tabular-nums">{ageLabel(inspectedNode.communication_observation_age_ms)}</dd>
                </div>
                <div>
                  <dt>Commissioning</dt>
                  <dd>
                    {inspectedNode.archived
                      ? 'Archived'
                      : inspectedNode.commissioned === true
                      ? 'Commissioned'
                      : inspectedNode.commissioned === false
                      ? 'Not commissioned'
                      : 'Unknown'}
                  </dd>
                </div>
                <div>
                  <dt>Sensor flag</dt>
                  <dd>{hasReport && inspectedNode.sensor_ok === true ? 'OK in last report' : 'Unconfirmed'}</dd>
                </div>
                <div>
                  <dt>Battery voltage</dt>
                  <dd className="tabular-nums">
                    {hasReport && numberValue(inspectedNode.battery_v) && inspectedNode.battery_v > 0
                      ? `${inspectedNode.battery_v.toFixed(2)} V`
                      : 'Unavailable'}
                  </dd>
                </div>
                <div>
                  <dt>Free heap</dt>
                  <dd className="tabular-nums">
                    {hasReport && Number.isFinite(inspectedNode.free_heap) && inspectedNode.free_heap > 0
                      ? `${inspectedNode.free_heap.toLocaleString()} B`
                      : 'Unavailable'}
                  </dd>
                </div>
                <div>
                  <dt>Temperature</dt>
                  <dd className="tabular-nums">
                    {hasReport && numberValue(inspectedNode.latest_temp) ? `${inspectedNode.latest_temp.toFixed(1)} °C` : 'Unavailable'}
                  </dd>
                </div>
                <div>
                  <dt>Humidity</dt>
                  <dd className="tabular-nums">
                    {hasReport && numberValue(inspectedNode.latest_hum) ? `${inspectedNode.latest_hum.toFixed(1)} %` : 'Unavailable'}
                  </dd>
                </div>
                {hasReport && numberValue(inspectedNode.latest_pressure) && (
                  <div>
                    <dt>Pressure</dt>
                    <dd className="tabular-nums">{`${Math.round(inspectedNode.latest_pressure).toLocaleString()} Pa`}</dd>
                  </div>
                )}
                {hasReport && numberValue(inspectedNode.latest_gas_resistance) && (
                  <div>
                    <dt>Gas resistance</dt>
                    <dd className="tabular-nums">{`${Math.round(inspectedNode.latest_gas_resistance).toLocaleString()} Ω`}</dd>
                  </div>
                )}
              </dl>

              <div className="cp-drawer-json-block">
                <h3>Recorded zone</h3>
                <p className="cp-drawer-zone">
                  <LocationLabel
                    evidence={inspectedNode.location_evidence ?? 'UNKNOWN'}
                    zone={inspectedNode.zone_name || inspectedNode.current_zone}
                    isCurrent={currentLocation(inspectedNode)}
                  />
                </p>
              </div>
            </div>
          );
        })()}
      </SlideOverDrawer>
    </div>
  );
}

export function ReportingLabel({ state }: { state: ReportingStatus }) {
  return (
    <StatusBadge variant={reportingTone(state)} size="sm" dot>
      {reportingLabels[state]}
    </StatusBadge>
  );
}

export function InfrastructurePage() {
  return <RegistryWorkspace overview />;
}

export function DevicesPage() {
  const { selectedSiteId } = usePlatform();
  return <RegistryWorkspace key={selectedSiteId ?? 'none'} />;
}
