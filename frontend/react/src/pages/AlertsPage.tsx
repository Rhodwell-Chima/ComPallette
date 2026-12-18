import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Check, ClipboardCheck, Clock3, ShieldAlert, UserRoundCheck, X } from 'lucide-react';
import { useSearchParams } from 'react-router-dom';
import { ApiError, platformApi } from '../services/api';
import { AlertSeverity, AlertStatus } from '../types';
import { usePlatform } from '../platform/PlatformContext';
import { useAlertSession } from '../platform/AlertSessionContext';
import { Modal } from '../platform/Modal';
import { EmptyState, ErrorState, LoadingState, StatusPill, formatTimestamp, severityClass } from '../platform/ui';
import { POLL_TRACKING_MS, queryKeys } from '../platform/queryKeys';
import { ObservationText } from '../utils/observation';
import './alerts.css';

const filters: Array<'ALL' | AlertStatus> = ['ALL', 'NEW', 'ACKNOWLEDGED', 'INVESTIGATING', 'RESOLVED'];
const severityFilters: Array<'ALL' | AlertSeverity> = ['ALL', 'CRITICAL', 'WARNING', 'INFO'];

export function AlertsPage() {
  const { selectedSiteId, can } = usePlatform();
  const session = useAlertSession();
  const [params, setParams] = useSearchParams();
  const statusParam = params.get('status') as 'ALL' | AlertStatus | null;
  const severityParam = params.get('severity') as 'ALL' | AlertSeverity | null;
  const filter: 'ALL' | AlertStatus = statusParam && filters.includes(statusParam) ? statusParam : 'ALL';
  const severityFilter: 'ALL' | AlertSeverity =
    severityParam && severityFilters.includes(severityParam) ? severityParam : 'ALL';
  const [confirmationKey, setConfirmationKey] = useState<string>();
  const cancelRef = useRef<HTMLButtonElement>(null);
  const requestedParam = params.get('alert');
  const requestedId = requestedParam ? Number(requestedParam) : null;
  const review = params.get('review') === '1';
  const initialRequestedIdRef = useRef<number | null>(review ? null : requestedId);
  const autoOpenedRef = useRef(false);

  const updateFilter = (key: 'status' | 'severity', value: string) => {
    const next = new URLSearchParams(params);
    if (value === 'ALL') next.delete(key);
    else next.set(key, value);
    setParams(next, { replace: true });
  };

  const clearFilters = () => {
    const next = new URLSearchParams(params);
    next.delete('status');
    next.delete('severity');
    setParams(next, { replace: true });
  };

  const alerts = useQuery({
    queryKey: queryKeys.alerts(selectedSiteId, filter, severityFilter),
    queryFn: ({ signal }) =>
      platformApi.alerts(
        selectedSiteId,
        filter === 'ALL' ? undefined : filter,
        100,
        signal,
        severityFilter === 'ALL' ? undefined : severityFilter,
      ),
    enabled: Boolean(selectedSiteId),
    refetchInterval: query => query.state.error instanceof ApiError && query.state.error.status === 403 ? false : POLL_TRACKING_MS,
    refetchIntervalInBackground: false,
  });

  const listed = alerts.data?.alerts.find(alert => alert.id === requestedId);
  const directReview = review && requestedId !== null && Number.isSafeInteger(requestedId) && requestedId > 0;
  const detail = useQuery({
    queryKey: queryKeys.alertDetail(selectedSiteId, requestedId ?? undefined),
    queryFn: ({ signal }) => platformApi.alertDetail(selectedSiteId!, requestedId!, signal),
    enabled: Boolean(selectedSiteId && directReview && !listed && !alerts.isPending),
    refetchInterval: query => query.state.error instanceof ApiError && [403, 404].includes(query.state.error.status) ? false : POLL_TRACKING_MS,
    refetchIntervalInBackground: false,
  });
  const denied = alerts.error instanceof ApiError && alerts.error.status === 403;
  const detailDenied = detail.error instanceof ApiError && [401, 403, 404].includes(detail.error.status);
  const selected = denied ? undefined : directReview ? listed ?? (detailDenied ? undefined : detail.data) : listed ?? alerts.data?.alerts[0];
  const key = selectedSiteId && selected ? session.keyFor(selectedSiteId, selected.id) : '';
  const selectedStatus = selected?.status;
  useEffect(() => {
    if (!alerts.isSuccess || directReview) return;
    if (selected?.id === requestedId || (!selected && !params.has('alert'))) return;
    const next = new URLSearchParams(params);
    if (selected) next.set('alert', String(selected.id)); else next.delete('alert');
    setParams(next, { replace: true });
  }, [alerts.isSuccess, directReview, selected?.id, requestedId, params, setParams]);

  useEffect(() => {
    if (
      !autoOpenedRef.current &&
      initialRequestedIdRef.current &&
      selected?.id === initialRequestedIdRef.current &&
      selectedStatus !== 'RESOLVED' &&
      key
    ) {
      autoOpenedRef.current = true;
      setConfirmationKey(key);
    }
  }, [key, selected?.id, selectedStatus]);

  useEffect(() => {
    setConfirmationKey(current => current === key && selectedStatus !== 'RESOLVED' ? current : undefined);
  }, [key, selectedStatus]);

  if (!selectedSiteId) return <EmptyState title="No site selected" detail="Select a permitted site to review its alerts." />;
  if (denied) return <ErrorState message="Incident data is outside your access. Select a permitted site." />;
  const notices = Object.entries(session.feedback).filter(([key]) => key.startsWith(`${selectedSiteId}:`));
  const feedback = <div aria-label="Alert action feedback">{notices.map(([key, notice]) => <div key={key} className={notice.error ? 'form-error' : 'muted'} role={notice.error ? 'alert' : 'status'}>
    <p>{notice.message}</p>
    {notice.uncertain && <button className="button secondary" disabled={Boolean(session.pending[key])} onClick={() => void session.reconcile(selectedSiteId, Number(key.split(':')[1]))}>Refresh server state</button>}
  </div>)}</div>;
  if (alerts.isLoading) return <>{feedback}<LoadingState label="Loading site alerts…" /></>;
  if (alerts.isError && !alerts.data) return <>{feedback}<ErrorState message="Site alerts could not be loaded." retry={() => void alerts.refetch()} /></>;
  const draft = session.drafts[key];
  const notes = draft?.text ?? (selected?.investigation_notes || selected?.resolution_notes || '');
  const pending = session.pending[key];
  const blocked = Boolean(pending || session.feedback[key]?.uncertain || alerts.isError || (directReview && !listed && detail.isError));
  const action = async (kind: 'acknowledge' | 'assign' | 'resolve') => {
    if (!selected || blocked || !can('operate_alerts') || (kind === 'resolve' && !notes.trim())) return;
    const ok = await session.run(selectedSiteId, selected.id, kind, notes);
    if (ok && kind === 'resolve') setConfirmationKey(current => current === key ? undefined : current);
  };

  return <>
    <header className="page-header"><h1>Alerts & incidents</h1></header>
    {feedback}
    <div className="panel alert-refresh" data-degraded={alerts.isError || alerts.isPaused || undefined}>
      <Clock3 size={16} aria-hidden="true" />
      <p className="muted">Last successful incident refresh: {alerts.dataUpdatedAt > 0
        ? <time dateTime={new Date(alerts.dataUpdatedAt).toISOString()}>{formatTimestamp(alerts.dataUpdatedAt)}</time> : 'No successful response yet'}</p>
      {alerts.isPaused && <p role="status">Connection unavailable. Incident polling is paused; showing the last received information.</p>}
      {alerts.isError && <div className="alert-refresh-error">
        <p role="alert">Refresh failed. Showing previously loaded alerts; refresh before taking action.</p>
        <button type="button" className="button secondary" onClick={() => void alerts.refetch()}>Try again</button>
      </div>}
    </div>
    <div className="incident-layout">
      <section className="panel alert-queue" aria-labelledby="alert-queue-title">
        <div className="panel-heading">
          <h2 id="alert-queue-title">Incident queue</h2>
          {(filter !== 'ALL' || severityFilter !== 'ALL') && (
            <button type="button" className="button ghost cp-btn-compact" onClick={clearFilters}>
              Clear filters
            </button>
          )}
        </div>
        <div className="segmented alert-filters" role="group" aria-label="Alert status filter">
          {filters.map(item => (
            <button
              type="button"
              aria-pressed={filter === item}
              className={filter === item ? 'active' : ''}
              key={item}
              onClick={() => updateFilter('status', item)}
            >
              {item.replace(/_/g, ' ')}
            </button>
          ))}
        </div>
        <div className="segmented alert-filters" role="group" aria-label="Alert severity filter">
          {severityFilters.map(item => (
            <button
              type="button"
              aria-pressed={severityFilter === item}
              className={severityFilter === item ? 'active' : ''}
              key={item}
              onClick={() => updateFilter('severity', item)}
            >
              {item === 'ALL' ? 'All severities' : item}
            </button>
          ))}
        </div>
        {(filter !== 'ALL' || severityFilter !== 'ALL') && (
          <div className="alert-active-chips" aria-label="Active filters">
            {filter !== 'ALL' && (
              <button type="button" className="alert-filter-chip" onClick={() => updateFilter('status', 'ALL')}>
                <span>status: <strong>{filter}</strong></span>
                <X size={12} aria-hidden="true" />
              </button>
            )}
            {severityFilter !== 'ALL' && (
              <button type="button" className="alert-filter-chip" onClick={() => updateFilter('severity', 'ALL')}>
                <span>severity: <strong>{severityFilter}</strong></span>
                <X size={12} aria-hidden="true" />
              </button>
            )}
          </div>
        )}
        {(alerts.data?.alerts.length ?? 0) >= 100 && (
          <p role="status" className="mx-[18px] mb-3 mt-0 rounded border border-[var(--border)] bg-[var(--surface-muted)] px-3 py-2 text-xs text-[var(--muted)]">
            Showing the 100 most recent matching incidents. Narrow by status or severity to inspect older records.
          </p>
        )}
        {alerts.data?.alerts.length ? <ul className="alert-queue-list">{alerts.data.alerts.map(alert => <li key={alert.id} data-severity={alert.severity}>
          <button type="button" className="alert-queue-item" aria-pressed={selected?.id === alert.id} onClick={() => { const next = new URLSearchParams(params); next.set('alert', String(alert.id)); setParams(next); }}>
            <div className="flex items-baseline justify-between gap-2">
              <strong>{alert.alert_code}</strong>
              <span className="muted tabular-nums text-[0.72rem] shrink-0">{formatTimestamp(alert.created_at)}</span>
            </div>
            <span className="alert-badges"><StatusPill value={alert.severity} tone={severityClass(alert.severity)} /><StatusPill value={alert.status} tone="neutral" /></span>
            <span className="muted text-[0.78rem]">{alert.zone || 'Zone not reported'} · <span className="font-mono">{alert.node_id}</span></span>
          </button>
        </li>)}</ul> : <EmptyState
          title="No matching alerts"
          detail={
            filter !== 'ALL' || severityFilter !== 'ALL'
              ? 'No alerts match the active status and severity filters for this site.'
              : 'There are no alerts recorded for the active site.'
          }
          action={(filter !== 'ALL' || severityFilter !== 'ALL')
            ? <button type="button" className="button secondary" onClick={clearFilters}>Clear filters</button>
            : undefined}
        />}
      </section>
      <section className="panel incident-detail" aria-label="Selected incident">{selected ? <>
        <div className="panel-heading alert-detail-heading">
          <div><h2>{selected.alert_code}</h2><p className="muted">Incident #{selected.id}</p></div>
          <div className="alert-badges"><StatusPill value={selected.severity} tone={severityClass(selected.severity)} /><StatusPill value={selected.status} tone="neutral" /></div>
        </div>
        <dl className="detail-grid alert-evidence">
          <div><dt>Source</dt><dd>{selected.node_id}</dd></div>
          <div><dt>Reported zone</dt><dd>{selected.zone || 'Zone not reported'}</dd></div>
          <div><dt>Recorded by server</dt><dd>{formatTimestamp(selected.created_at)}</dd></div>
          <div><dt>Alert value</dt><dd>{selected.trigger_value}</dd></div>
          <div className="alert-observation"><dt>Source observation</dt><dd><ObservationText observation={selected} /></dd></div>
        </dl>
        {directReview && !listed && detail.dataUpdatedAt > 0 && !detailDenied && <p className="muted alert-detail-refresh">Selected incident last refreshed: {formatTimestamp(detail.dataUpdatedAt)}</p>}
        <p className="incident-description">{selected.details || 'No additional device context was supplied with this alert.'}</p>
        <label className="field-label">Investigation / resolution notes<textarea value={notes} onChange={event => session.setDraft(selectedSiteId, selected.id, event.target.value)} placeholder="Record actions, observations or handover context." disabled={!can('operate_alerts') || selected.status === 'RESOLVED'} /></label>
        {draft && <p className="muted">Unsaved notes{selected.status === 'RESOLVED' ? ' — retained for reference; this alert is resolved.' : ''}</p>}
        {can('operate_alerts') && <div className="incident-actions">
          {selected.status === 'NEW' && <button className="button secondary" disabled={blocked} onClick={() => void action('acknowledge')}><Check size={16} />{pending === 'acknowledge' ? 'Acknowledging…' : 'Acknowledge'}</button>}
          {selected.status !== 'RESOLVED' && <><button className="button secondary" disabled={blocked} onClick={() => void action('assign')}><UserRoundCheck size={16} />{pending === 'assign' ? 'Assigning…' : 'Assign to me'}</button><button className="button danger" disabled={blocked} onClick={() => setConfirmationKey(key)}><ClipboardCheck size={16} />Resolve</button></>}
        </div>}
        <div className="incident-history"><h3><ShieldAlert size={16} /> Workflow context</h3><p>{selected.acknowledged_by ? `Acknowledged by ${selected.acknowledged_by} on ${formatTimestamp(selected.acknowledged_at)}.` : 'Awaiting acknowledgement.'}</p><p>{selected.assigned_to_username ? `Assigned to ${selected.assigned_to_username} on ${formatTimestamp(selected.assigned_at)}.` : 'Not assigned to an investigator.'}</p>{selected.resolved_by && <p>Resolved by {selected.resolved_by} on {formatTimestamp(selected.resolved_at)}.</p>}{selected.resolution_notes && <p>Recorded resolution: {selected.resolution_notes}</p>}</div>
        <Modal isOpen={confirmationKey === key && selectedStatus !== 'RESOLVED'} onClose={() => setConfirmationKey(undefined)} title={`Resolve alert #${selected.id}`} subtitle={`${selected.node_id} · ${selected.severity} · ${selected.alert_code}`} initialFocusRef={cancelRef}>
          <form onSubmit={event => { event.preventDefault(); void action('resolve'); }}>
            <p>Confirm resolution only after reviewing the hazard and recording your actions.</p>
            <label className="field-label">Resolution notes<textarea required value={notes} onChange={event => session.setDraft(selectedSiteId, selected.id, event.target.value)} /></label>
            {!notes.trim() && <p className="form-error">Resolution notes are required.</p>}
            {session.feedback[key] && <p role={session.feedback[key].error ? 'alert' : 'status'}>{session.feedback[key].message}</p>}
            <div className="incident-actions"><button type="button" className="button secondary" ref={cancelRef} onClick={() => setConfirmationKey(undefined)}>Cancel</button><button className="button danger" disabled={blocked || !notes.trim() || selected.status === 'RESOLVED'}>{pending === 'resolve' ? 'Resolving…' : 'Confirm resolution'}</button></div>
          </form>
        </Modal>
      </> : directReview && detail.isFetching ? <LoadingState label="Loading selected alert…" />
        : directReview && detail.isError ? <ErrorState message="The requested alert could not be loaded for this site." retry={() => void detail.refetch()} />
        : <EmptyState title="Select an alert" detail="Choose an alert from the queue to inspect its evidence and workflow history." />}</section>
    </div>
  </>;
}
