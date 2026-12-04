import { useEffect, useRef, useState } from 'react';
import { ArrowRight, RefreshCw } from 'lucide-react';
import { Link, useLocation, useSearchParams } from 'react-router-dom';
import { CommissioningModal } from '../../components/CommissioningModal';
import { usePlatform } from '../../platform/PlatformContext';
import { navigation } from '../../platform/navigation/config';
import { Pagination } from '../../platform/pagination';
import { EmptyState, ErrorState, LoadingState, LocationLabel } from '../../platform/ui';
import { ageLabel, currentLocation } from '../../utils/observation';
import { dashboardTimeFormatter } from '../dashboard/DashboardPanels';
import { monitoringTimeZone, validTimestamp } from '../dashboard/dashboardModel';
import { deniedDeviceAccess, recordScope, reportingLabels, reportingStatus, roleLabels, useDeviceRegistry, type ReportingStatus } from './registry';
import './infrastructure.css';

const statuses = Object.keys(reportingLabels) as ReportingStatus[];
const pageSizes = [10, 25, 50, 100];
let returnFocus: { key: string; site?: number; nodeId: string } | undefined;

export function rememberDeviceFocus(key: string, site: number | undefined, nodeId: string) {
  returnFocus = { key, site, nodeId };
}

function RegistryWorkspace({ overview = false }: { overview?: boolean }) {
  const { selectedSiteId, selectedSite, sites, setSelectedSiteId, can, scopeUnverified } = usePlatform();
  const { query, online } = useDeviceRegistry();
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const list = useRef<HTMLElement>(null);
  const [commissionOpen, setCommissionOpen] = useState(false);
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
  const counts = { online: 0, stale: 0, offline: 0, never: 0, unknown: 0 };
  const matching = (nodes ?? []).filter(node => {
    const nodeScope = recordScope(node, query.dataUpdatedAt);
    const nodeStatus = reportingStatus(node, query.dataUpdatedAt);
    if (nodeScope === 'active') counts[nodeStatus] += 1;
    return !overview && nodeScope === scope && (!status || nodeStatus === status)
      && (!role || node.role === role) && node.node_id.toLowerCase().includes(searchTerm);
  }).sort((a, b) => a.node_id.localeCompare(b.node_id));
  const totalPages = Math.max(1, Math.ceil(matching.length / pageSize));
  const page = Math.min(requestedPage, totalPages);
  const allowCommission = !!selectedSiteId && can('manage_devices') && !scopeUnverified && !denied;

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

  return <div className="infra-workspace">
    <header className="page-header">
      <div><h1>{overview ? 'Infrastructure' : 'Devices'}</h1>
        <p className="page-description">{selectedSite?.name ?? (selectedSiteId ? 'Selected site' : 'No site selected')} · {timeZone}</p>
      </div>
      {selectedSiteId && <div className="page-actions">
        <button type="button" className="button secondary" disabled={query.isFetching || !online} onClick={() => void query.refetch()}>
          <RefreshCw size={15} aria-hidden="true" /> {query.isFetching ? 'Refreshing…' : 'Refresh registry'}
        </button>
        {!overview && allowCommission && <button type="button" className="button primary" onClick={() => setCommissionOpen(true)}>Commission Device</button>}
      </div>}
    </header>
    {!online && <p className="infra-notice" role="status">Browser offline. Previously loaded registry records may still be available.</p>}
    {scopeUnverified && <p className="infra-notice" role="status">Site access could not be refreshed.</p>}
    {!overview && !siteMatches && (requestedSite
      ? <div className="infra-notice infra-site-link"><span>This link was opened for {requestedSite.name}.</span>
        <button type="button" className="button secondary" onClick={() => setSelectedSiteId(requestedSite.id)}>Switch to linked site</button></div>
      : <p className="infra-notice" role="status">The linked site is unavailable. Showing devices for the selected site.</p>)}
    {nodes && <p className="infra-snapshot muted">Registry fetched {formatTime(query.dataUpdatedAt)}</p>}
    {nodes && query.isError && <p className="infra-notice" role="alert">Registry refresh failed. Showing previously loaded records.</p>}
    {!selectedSiteId ? <EmptyState title="No site selected" detail="Select a site to inspect its device registry." />
      : denied ? <ErrorState message="The registry is outside your access or the site is no longer available." />
      : !nodes ? query.isError
        ? <ErrorState message="The device registry could not be loaded." retry={() => void query.refetch()} />
        : <LoadingState label={online ? 'Loading device registry…' : 'Waiting for a connection…'} />
      : overview ? <section className="panel infra-reporting" aria-labelledby="reporting-heading">
        <div className="panel-heading"><div><h2 id="reporting-heading">Device reporting</h2>
          <p>Active registry · Excludes archived records and simulated reports</p></div></div>
        <ul className="infra-counts">
          {statuses.map(key => <li key={key}>
            <Link to={`/devices?site=${selectedSiteId}&status=${key}`}>
              <span>{reportingLabels[key]}</span><strong>{counts[key]}</strong>
              <ArrowRight size={16} aria-hidden="true" />
            </Link>
          </li>)}
        </ul>
      </section> : <section className="panel infra-registry" aria-label="Device registry" ref={list}>
        <div className="infra-filters">
          <label>Device ID <input type="search" maxLength={64} value={search} placeholder="Search device IDs"
            onChange={event => update({ q: event.target.value, page: '' }, true)} /></label>
          <label>Reporting status <select value={status} onChange={event => update({ status: event.target.value, page: '' })}>
            <option value="">All statuses</option>
            {statuses.map(key => <option key={key} value={key}>{reportingLabels[key]}</option>)}
          </select></label>
          <label>Role <select value={role} onChange={event => update({ role: event.target.value, page: '' })}>
            <option value="">All roles</option>
            {Object.entries(roleLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select></label>
          <label>Records <select value={scope} onChange={event => update({ scope: event.target.value === 'active' ? '' : event.target.value, page: '' })}>
            <option value="active">Active registry</option><option value="archived">Archived</option><option value="simulated">Simulated reports</option>
          </select></label>
          {(search || status || role || scope !== 'active') && <button type="button" className="button secondary"
            onClick={() => update({ q: '', status: '', role: '', scope: '', page: '' })}>Clear filters</button>}
        </div>
        <p className="infra-results muted" role="status">{matching.length} {matching.length === 1 ? 'device' : 'devices'} · Page {page} of {totalPages}</p>
        {matching.length ? <div className="table-scroll infra-table" role="region" aria-label="Device results" tabIndex={0}>
          <table><thead><tr>
            <th scope="col">Device ID</th><th scope="col">Reporting status</th><th scope="col">Last report</th>
            <th scope="col">Role</th><th scope="col">Recorded zone</th>
          </tr></thead><tbody>
            {matching.slice((page - 1) * pageSize, page * pageSize).map(node => {
              const state = reportingStatus(node, query.dataUpdatedAt);
              return <tr key={node.node_id}>
                <th scope="row"><Link data-registry-device={node.node_id} to={`/devices/${encodeURIComponent(node.node_id)}`}
                  state={{ registrySearch, registrySite: selectedSiteId, registryKey: location.key }}
                  onClick={() => rememberDeviceFocus(location.key, selectedSiteId, node.node_id)}>{node.node_id}</Link></th>
                <td><ReportingLabel state={state} /><small>{ageLabel(node.communication_observation_age_ms)} · As of last refresh</small></td>
                <td>{validTimestamp(node.last_seen_ts) && node.last_seen_ts <= query.dataUpdatedAt
                  ? <time dateTime={new Date(node.last_seen_ts).toISOString()}>{formatTime(node.last_seen_ts)}</time> : 'Unavailable'}</td>
                <td>{roleLabels[node.role] ?? node.role}</td>
                <td><LocationLabel evidence={node.location_evidence ?? 'UNKNOWN'} zone={node.zone_name || node.current_zone} isCurrent={currentLocation(node)} /></td>
              </tr>;
            })}
          </tbody></table>
        </div> : <EmptyState title="No matching devices" detail={nodes.length ? 'Adjust the registry filters to find other devices.' : 'This site has no device records.'} />}
        <div className="infra-pagination"><Pagination currentPage={page} totalPages={totalPages} pageSize={pageSize}
          totalItems={matching.length} pageSizeOptions={pageSizes} enableKeyboardNavigation={false}
          onPageChange={value => update({ page: value === 1 ? '' : String(value) })}
          onPageSizeChange={value => update({ size: String(value), page: '' })} /></div>
      </section>}
    {overview && <section className="panel infra-destinations" aria-labelledby="destinations-heading">
      <div className="panel-heading"><h2 id="destinations-heading">Infrastructure tools</h2></div>
      <ul>
        {[navigation.gateways, navigation.sites, navigation.integrations].map(item => {
          if ('capability' in item && (!can(item.capability) || scopeUnverified || denied)) return null;
          const Icon = item.icon;
          return <li key={item.id}><Link to={item.to}>
            <Icon size={18} aria-hidden="true" /><span>{item.label}</span><ArrowRight size={16} aria-hidden="true" />
          </Link></li>;
        })}
      </ul>
    </section>}
    {allowCommission && commissionOpen && <CommissioningModal isOpen onClose={() => setCommissionOpen(false)} />}
  </div>;
}

export function ReportingLabel({ state }: { state: ReportingStatus }) {
  return <span className={`infra-status infra-status--${state}`}>{reportingLabels[state]}</span>;
}

export function InfrastructurePage() {
  return <RegistryWorkspace overview />;
}

export function DevicesPage() {
  const { selectedSiteId } = usePlatform();
  return <RegistryWorkspace key={selectedSiteId ?? 'none'} />;
}
