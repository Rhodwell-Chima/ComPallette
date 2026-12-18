import { useEffect, useMemo, useRef, useSyncExternalStore } from 'react';
import { onlineManager, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowUpRight, RefreshCw } from 'lucide-react';
import { Link, useSearchParams } from 'react-router-dom';
import { usePlatform } from '../../platform/PlatformContext';
import { Pagination } from '../../platform/pagination';
import { EmptyState, ErrorState, LoadingState, StatusPill } from '../../platform/ui';
import { ApiError, platformApi } from '../../services/api';
import type { EnvironmentChannel, MeasurementReading, ObservationMetadata } from '../../types';
import { ageLabel, isCurrentObservation, trustedObservation } from '../../utils/observation';
import { monitoringTimeZone, numberValue, validTimestamp } from '../dashboard/dashboardModel';
import { SiteWideReadingsLedger } from './SiteWideReadingsLedger';
import './environment.css';

const pageSizes = [10, 25, 50, 100];
const previewSize = 100;
const streamPageSize = 8;
const noZone = 'Unassigned';
const subscribeOnline = (notify: () => void) => onlineManager.subscribe(notify);

const metricNotes: Record<string, string> = {
  temperature_c: 'Air temperature in degrees Celsius.',
  humidity_pct: 'Relative humidity as a percentage.',
  pressure_pa: 'Barometric pressure in pascals.',
  gas_resistance_ohm: 'Gas sensor resistance in ohms. The BME688 reports resistance as a sensor signal.',
  co_ppm: 'Reported carbon monoxide channel in parts per million. The sensor method and calibration are unavailable in this view.',
};

function accessDenied(error: unknown) {
  return error instanceof ApiError && [401, 403, 404].includes(error.status);
}

function zoneLabel(zone: string) {
  return !zone || zone === 'UNASSIGNED' ? noZone : zone;
}

function zoneKey(zone: string) {
  return !zone || zone === 'UNASSIGNED' ? 'unassigned' : `code:${zone}`;
}

function readingValue(value: unknown, unit: string) {
  if (value == null) return 'Not reported';
  return numberValue(value) ? `${value} ${unit}` : 'Invalid value';
}

function observationState(observation: ObservationMetadata) {
  if (isCurrentObservation(observation)) return 'Current at refresh';
  return trustedObservation(observation) ? 'Historical' : 'Capture unverified';
}

function captureTime(observation: ObservationMetadata, formatter: Intl.DateTimeFormat) {
  if (observation.time_quality === 'INVALID_FUTURE') return 'Invalid future capture';
  if (observation.time_quality === 'UNSYNCHRONIZED' || observation.clock_quality === 'UNSYNCHRONIZED') return 'Clock unsynchronized';
  const captured = observation.captured_at_ms;
  if (!trustedObservation(observation) || !validTimestamp(captured)) return 'Time not verified';
  return <time dateTime={new Date(captured).toISOString()}>{formatter.format(captured)}</time>;
}

function invalidSample(reading: MeasurementReading) {
  return reading.quality?.valid === false
    || (reading.measurement_key === 'gas_resistance_ohm' && reading.quality?.gas_valid === false);
}

function sampleQuality(reading: MeasurementReading | undefined) {
  if (!reading) return 'Validity unreported';
  if (invalidSample(reading)) return 'Invalid sample';
  const gas = reading.measurement_key === 'gas_resistance_ohm';
  if (gas && reading.quality?.warming === true) return 'Gas sensor warming';
  return reading.quality?.valid === true || (gas && reading.quality?.gas_valid === true)
    ? 'Valid when recorded' : 'Validity unreported';
}

function matchingSnapshotReading(channel: EnvironmentChannel, readings: MeasurementReading[]) {
  const matches = readings.filter(reading => reading.node_id === channel.node_id
    && reading.measurement_key === channel.measurement_key && reading.unit === channel.unit
    && reading.received_at === channel.latest_at && reading.captured_at_ms === channel.captured_at_ms);
  return matches.length === 1 ? matches[0] : undefined;
}

function receiptTime(value: unknown, formatter: Intl.DateTimeFormat, verifiedAt: number) {
  if (value == null) return 'Time not reported';
  if (!validTimestamp(value)) return 'Invalid timestamp';
  return (
    <>
      <time dateTime={new Date(value).toISOString()} title={new Date(value).toISOString()}>{formatter.format(value)}</time>
      {verifiedAt > 0 && value > verifiedAt && ' (future-dated)'}
    </>
  );
}

function receiptSeries(readings: MeasurementReading[], unit: string, fetchedAt: number) {
  const seen = new Set<number>();
  return readings.filter(reading => {
    if (seen.has(reading.id)) return false;
    seen.add(reading.id);
    return reading.unit === unit && !invalidSample(reading) && numberValue(reading.value) && validTimestamp(reading.received_at)
      && reading.received_at <= fetchedAt;
  });
}

function ReceiptPlot({ readings, total, formatter, unit, fetchedAt }: {
  readings: MeasurementReading[];
  total: number;
  formatter: Intl.DateTimeFormat;
  unit: string;
  fetchedAt: number;
}) {
  const points = receiptSeries(readings, unit, fetchedAt);
  if (!points.length) return <p className="muted">No usable values to plot in this sample.</p>;

  const values = points.map(point => point.value);
  const times = points.map(point => point.received_at);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const avg = values.reduce((sum, val) => sum + val, 0) / values.length;
  const first = Math.min(...times);
  const last = Math.max(...times);

  return (
    <figure className="env-plot">
      <figcaption>
        <strong>{points.length} plotted · {readings.length} loaded of {total} recorded</strong>
        <span>Individual readings by receipt time. Points remain separate because the expected reporting interval is unknown.</span>
        {points.length < readings.length && <span>Excluded points have duplicate IDs, incompatible units, invalid values or unusable timestamps.</span>}
      </figcaption>
      <div className="env-plot-grid">
        <div className="env-plot-axis" aria-hidden="true">
          <span>{readingValue(max, unit)}</span>
          {min !== max && <span>{readingValue(min, unit)}</span>}
        </div>
        <svg viewBox="0 0 600 140" preserveAspectRatio="none" role="img"
          aria-label={`${points.length} readings in ${unit}, from ${formatter.format(first)} to ${formatter.format(last)}. Minimum ${min}, maximum ${max}.`}>
          {[12, 41, 70, 99, 128].map(y => (
            <line key={y} x1="0" x2="600" y1={y} y2={y} strokeDasharray={y === 70 || y === 41 || y === 99 ? '3 3' : undefined} />
          ))}
          {points.map(point => (
            <circle key={point.id} r="3.4"
              cx={first === last ? 300 : 8 + 584 * (point.received_at - first) / (last - first)}
              cy={min === max ? 70 : 128 - 116 * (point.value - min) / (max - min)}>
              <title>{`${readingValue(point.value, unit)} · ${formatter.format(point.received_at)}`}</title>
            </circle>
          ))}
        </svg>
        <div className="env-plot-times" aria-hidden="true">
          <span>{formatter.format(first)}</span>
          {first !== last && <span>{formatter.format(last)}</span>}
        </div>
      </div>
      <dl className="env-plot-stats tabular-nums" aria-label="Sample summary">
        <div><dt>Min</dt><dd>{readingValue(Number(min.toFixed(2)), unit)}</dd></div>
        <div><dt>Avg</dt><dd>{readingValue(Number(avg.toFixed(2)), unit)}</dd></div>
        <div><dt>Max</dt><dd>{readingValue(Number(max.toFixed(2)), unit)}</dd></div>
      </dl>
    </figure>
  );
}

export function EnvironmentalPage() {
  const { selectedSiteId } = usePlatform();
  return <EnvironmentalSitePage key={selectedSiteId ?? 'none'} />;
}

function EnvironmentalSitePage() {
  const { selectedSiteId, selectedSite, sites, setSelectedSiteId, scopeUnverified } = usePlatform();
  const [params, setParams] = useSearchParams();
  const recordsHeading = useRef<HTMLHeadingElement>(null);
  const online = useSyncExternalStore(subscribeOnline, () => onlineManager.isOnline(), () => true);
  const timeZone = monitoringTimeZone(selectedSite?.timezone);
  const formatter = useMemo(() => new Intl.DateTimeFormat(undefined, {
    timeZone, year: 'numeric', month: 'short', day: 'numeric',
    hour: '2-digit', minute: '2-digit', second: '2-digit', timeZoneName: 'short',
  }), [timeZone]);
  const linkedSite = params.get('site');
  const siteMismatch = linkedSite !== null && linkedSite !== String(selectedSiteId);
  const availableLinkedSite = siteMismatch ? sites?.find(site => String(site.id) === linkedSite) : undefined;
  const requestedZone = siteMismatch ? null : params.get('zone');
  const requestedStream = siteMismatch ? null : params.get('stream');
  const viewMode = params.get('view') === 'ledger' ? 'ledger' : 'stream';
  const rawSize = Number(siteMismatch ? null : params.get('size'));
  const ledgerPageSizes = [20, 50, 100];
  const pageSize = viewMode === 'ledger'
    ? (ledgerPageSizes.includes(rawSize) ? rawSize : 20)
    : (pageSizes.includes(rawSize) ? rawSize : 25);
  const rawPage = Number(siteMismatch ? null : params.get('page'));
  const queryClient = useQueryClient();

  function updateParams(values: Record<string, string | number | null>, replace = false) {
    setParams(current => {
      const next = new URLSearchParams(current);
      if (siteMismatch) {
        for (const key of ['zone', 'stream', 'page', 'size', 'streams']) next.delete(key);
      }
      next.set('site', String(selectedSiteId));
      for (const [key, value] of Object.entries(values)) {
        if (value === null) next.delete(key);
        else next.set(key, String(value));
      }
      return next;
    }, { replace, preventScrollReset: true });
  }

  const overview = useQuery({
    queryKey: ['environment-overview', selectedSite?.organisation, selectedSiteId],
    queryFn: ({ signal }) => platformApi.environment(selectedSiteId, signal),
    enabled: Boolean(selectedSiteId),
    staleTime: 30_000,
  });
  const catalog = useMemo(() => {
    const channels = [...(overview.data?.channels ?? [])].sort(
      (a, b) => a.display_name.localeCompare(b.display_name) || a.key.localeCompare(b.key),
    );
    const zones = new Map<string, { label: string; channels: EnvironmentChannel[]; nodes: Set<string> }>();
    for (const channel of channels) {
      const key = zoneKey(channel.zone);
      const group = zones.get(key) ?? { label: zoneLabel(channel.zone), channels: [], nodes: new Set<string>() };
      group.channels.push(channel);
      group.nodes.add(channel.node_id);
      zones.set(key, group);
    }
    return { channels, zones: new Map([...zones].sort(([, a], [, b]) => a.label.localeCompare(b.label))) };
  }, [overview.data]);

  const zone = requestedZone ? catalog.zones.get(requestedZone) : undefined;
  const channels = zone?.channels ?? catalog.channels;
  const requestedChannel = channels.find(item => item.key === requestedStream);
  const invalidFilter = Boolean(overview.data && ((requestedZone && !zone) || (requestedStream && !requestedChannel)));
  const channel = requestedChannel ?? channels[0];
  const stream = channel?.key;
  const eligible = Boolean(selectedSiteId && stream && viewMode === 'stream' && !accessDenied(overview.error));
  const scopedPage = !invalidFilter && Number.isSafeInteger(rawPage) && rawPage > 1 ? rawPage : 1;
  const streamPages = Math.max(1, Math.ceil(channels.length / streamPageSize));
  const selectedStreamPage = channel ? Math.floor(channels.indexOf(channel) / streamPageSize) + 1 : 1;
  const rawStreamsPage = Number(siteMismatch || invalidFilter ? null : params.get('streams'));
  const streamsPage = Number.isSafeInteger(rawStreamsPage) && rawStreamsPage > 0
    ? Math.min(rawStreamsPage, streamPages) : selectedStreamPage;
  const readingsKey = ['environment-readings', selectedSite?.organisation, selectedSiteId, stream] as const;
  const read = (page: number, size: number, signal: AbortSignal) =>
    platformApi.readings(selectedSiteId, stream, { page, page_size: size }, signal);
  const historyOptions = {
    enabled: eligible, staleTime: 15_000, refetchOnWindowFocus: false, refetchOnReconnect: false,
  };
  const readings = useQuery({
    ...historyOptions,
    queryKey: [...readingsKey, scopedPage, pageSize],
    queryFn: ({ signal }) => read(scopedPage, pageSize, signal),
    placeholderData: (previous, previousQuery) => previousQuery?.queryKey.slice(0, 4).every(
      (part, index) => part === readingsKey[index],
    ) ? previous : undefined,
  });
  const preview = useQuery({
    ...historyOptions,
    queryKey: [...readingsKey, 1, previewSize],
    queryFn: ({ signal }) => read(1, previewSize, signal),
  });

  const outOfRange = readings.data && !readings.isPlaceholderData && scopedPage > readings.data.total_pages
    ? readings.data.total_pages : undefined;
  useEffect(() => {
    if (outOfRange === undefined) return;
    setParams(current => {
      const next = new URLSearchParams(current);
      next.set('page', String(outOfRange));
      return next;
    }, { replace: true, preventScrollReset: true });
  }, [outOfRange, setParams]);

  const denied = [overview.error, readings.error, preview.error].some(accessDenied);
  const refreshing = overview.isFetching || readings.isFetching || preview.isFetching;
  const refresh = () => {
    void overview.refetch();
    if (viewMode === 'ledger') {
      void queryClient.invalidateQueries({ queryKey: ['environment-readings', selectedSite?.organisation, selectedSiteId, '__ALL__'] });
      return;
    }
    if (!eligible) return;
    void readings.refetch();
    if (scopedPage !== 1 || pageSize !== previewSize) void preview.refetch();
  };
  const nodes = zone?.nodes ?? new Set(channels.map(item => item.node_id));
  const channelReading = channel && overview.data ? matchingSnapshotReading(channel, overview.data.readings) : undefined;
  const historyRows = readings.data?.readings ?? [];
  const uniqueRows = [...new Map(historyRows.map(item => [item.id, item])).values()];
  const historyMessage = readings.isPlaceholderData
    ? `Loading page ${scopedPage} · showing page ${readings.data?.page}`
    : readings.data ? `${readings.data.total} total recorded readings` : readings.isLoading ? 'Loading readings…' : '';

  return (
    <div className="env-workspace">
      <header className="page-header">
        <div>
          <h1>Environmental monitoring</h1>
          <p className="page-description">{selectedSite?.name ?? (selectedSiteId ? 'Selected site' : 'No site selected')} · {timeZone}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-md border border-[var(--border)] bg-[var(--surface-muted)] p-0.5" role="group" aria-label="View mode">
            <button
              type="button"
              aria-pressed={viewMode === 'stream'}
              onClick={() => updateParams({ view: null, page: null, size: null })}
              className={`rounded px-2.5 py-1 text-xs font-medium ${
                viewMode === 'stream'
                  ? 'bg-[var(--surface)] text-[var(--text)] shadow-xs'
                  : 'text-[var(--muted)] hover:text-[var(--text)]'
              }`}
            >
              Stream analysis
            </button>
            <button
              type="button"
              aria-pressed={viewMode === 'ledger'}
              onClick={() => updateParams({ view: 'ledger', page: null, size: null })}
              className={`rounded px-2.5 py-1 text-xs font-medium ${
                viewMode === 'ledger'
                  ? 'bg-[var(--surface)] text-[var(--text)] shadow-xs'
                  : 'text-[var(--muted)] hover:text-[var(--text)]'
              }`}
            >
              All site readings
            </button>
          </div>
          <button type="button" className="button secondary" onClick={refresh} disabled={!selectedSiteId || refreshing || !online}>
            <RefreshCw size={15} aria-hidden="true" /> {refreshing ? 'Refreshing…' : 'Refresh readings'}
          </button>
        </div>
      </header>
      {!online && <p className="env-notice" role="status">Browser offline. Previously loaded readings may still be available.</p>}
      {scopeUnverified && <p className="env-notice" role="status">Site access could not be refreshed.</p>}
      {!selectedSiteId ? <EmptyState title="No site selected" detail="Select a site to inspect its environmental readings." />
        : viewMode === 'ledger' ? (
          <SiteWideReadingsLedger
            siteId={selectedSiteId}
            organisationId={selectedSite?.organisation}
            channels={catalog.channels}
            formatter={formatter}
            timeZone={timeZone}
            page={Number.isSafeInteger(rawPage) && rawPage > 0 ? rawPage : 1}
            pageSize={pageSize}
            onPageChange={(nextPage) => updateParams({ page: nextPage })}
            onPageSizeChange={(nextSize) => updateParams({ size: nextSize, page: 1 })}
            onOpenStream={(streamKey) => updateParams({ view: null, stream: streamKey, page: null, size: null })}
          />
        )
        : denied ? <ErrorState message="Environmental data is outside your access or the site is no longer available." retry={refresh} />
        : overview.isPending ? <LoadingState label={online ? 'Loading environmental streams…' : 'Waiting for a connection…'} />
        : !overview.data ? <ErrorState message="Latest environmental readings could not be loaded." retry={() => void overview.refetch()} />
        : <>
          {overview.isError && <div role="alert"><ErrorState message="Latest readings could not be refreshed. Showing the previous snapshot." retry={() => void overview.refetch()} /></div>}
          {availableLinkedSite ? <div className="env-notice env-linked-site">
            <span>This link was opened for {availableLinkedSite.name}.</span>
            <button type="button" className="button secondary" onClick={() => setSelectedSiteId(availableLinkedSite.id)}>Switch to linked site</button>
          </div> : (siteMismatch || invalidFilter) &&
            <p className="env-notice" role="status">The linked filters are unavailable for this site. Showing available streams.</p>}
          <section className="panel env-scope" aria-label="Zone conditions">
            <label className="env-zone">
              <span>Latest recorded zone</span>
              <select value={zone ? requestedZone! : ''} onChange={event => updateParams({ zone: event.target.value || null, stream: null, page: null, streams: null })}>
                <option value="">All recorded zones</option>
                {[...catalog.zones].map(([key, group]) => (
                  <option key={key} value={key}>{group.label} ({group.nodes.size} {group.nodes.size === 1 ? 'source' : 'sources'})</option>
                ))}
              </select>
            </label>
            <div className="env-scope-info">
              <strong>{nodes.size} recorded {nodes.size === 1 ? 'source' : 'sources'} · {channels.length} {channels.length === 1 ? 'stream' : 'streams'}</strong>
              <span>Expected reporting coverage is unknown.</span>
            </div>
            <span className="env-fetched">Snapshot fetched {formatter.format(overview.dataUpdatedAt)}</span>
          </section>
          {!channel ? <EmptyState title="No environmental readings recorded" detail="Streams appear after a physical measurement is recorded for this site." />
            : <div className="env-layout">
              <section className="panel env-streams" aria-labelledby="env-stream-heading">
                <div className="panel-heading"><h2 id="env-stream-heading">Measurement streams</h2></div>
                <ul>
                  {channels.slice((streamsPage - 1) * streamPageSize, streamsPage * streamPageSize).map(item => (
                    <li key={item.key}>
                      <button type="button" aria-pressed={item.key === stream}
                        onClick={() => updateParams({ zone: zone ? requestedZone : null, stream: item.key, page: null, streams: streamsPage })}>
                        <strong>{item.display_name}</strong>
                        <b>{item.latest_value == null ? 'Unavailable' : readingValue(item.latest_value, item.unit)}</b>
                        <span>{item.node_id} · {zoneLabel(item.zone)}</span>
                        <span className="env-stream-evidence">{observationState(item)}</span>
                      </button>
                    </li>
                  ))}
                </ul>
                {streamPages > 1 && <Pagination variant="compact" currentPage={streamsPage} totalPages={streamPages}
                  enableKeyboardNavigation={false} onPageChange={page => updateParams({ streams: page })} />}
              </section>

              <section className="panel env-detail" aria-labelledby="env-detail-heading">
                <div className="env-detail-heading">
                  <div>
                    <h2 id="env-detail-heading">{channel.display_name}</h2>
                    <p>{channel.node_id} · Recorded zone {zoneLabel(channel.zone)}</p>
                  </div>
                  <Link className="button secondary" to={`/devices/${encodeURIComponent(channel.node_id)}`}>
                    Device details <ArrowUpRight size={14} aria-hidden="true" />
                  </Link>
                </div>
                <dl className="env-reading">
                  <div><dt>Latest value</dt><dd className="env-value">
                    <strong>{channel.latest_value == null ? 'Unavailable' : readingValue(channel.latest_value, channel.unit)}</strong>
                    <StatusPill value={observationState(channel)} tone={isCurrentObservation(channel) ? 'success' : 'warning'} />
                  </dd></div>
                  <div><dt>Captured</dt><dd>
                    {captureTime(channel, formatter)}
                    {trustedObservation(channel) && <small className="env-record-state">{ageLabel(channel.observation_age_ms)} at refresh</small>}
                  </dd></div>
                  <div><dt>Received by server</dt><dd>{receiptTime(channel.latest_at, formatter, overview.dataUpdatedAt)}</dd></div>
                  <div><dt>Recorded sample quality</dt><dd>{sampleQuality(channelReading)}</dd></div>
                </dl>
                <details className="env-method">
                  <summary>Measurement and data quality</summary>
                  <p>{metricNotes[channel.measurement_key ?? ''] ?? `The device reports this measurement in ${channel.unit}.`}</p>
                  <p>Receipt marks server acceptance. Capture marks when the device collected the reading. Current status reflects the last successful refresh. The recorded zone may vary over a stream’s history.</p>
                  <p>Latest stored node sensor flag · {channel.sensor_ok === true ? 'Reported OK' : 'Unconfirmed'}</p>
                </details>
                <section className="env-history" aria-labelledby="env-preview-heading">
                  <div className="env-widget-header">
                    <div>
                      <h3 id="env-preview-heading">Recent readings preview</h3>
                      <p className="muted">Latest {previewSize} records at most · {channel.unit} · {timeZone}</p>
                    </div>
                    <span className="env-unit-chip font-mono">{channel.unit}</span>
                  </div>
                  {preview.isError && <div role="alert"><ErrorState
                    message={preview.data ? 'Preview refresh failed. Showing previously loaded points.' : 'Preview could not be loaded.'}
                    retry={() => void preview.refetch()} /></div>}
                  {preview.data ? <>
                    <ReceiptPlot readings={preview.data.readings} total={preview.data.total} formatter={formatter}
                      unit={channel.unit} fetchedAt={preview.dataUpdatedAt} />
                    {preview.data.readings.length > 0 &&
                      <button type="button" className="button secondary"
                        onClick={() => {
                          if (scopedPage !== 1 || pageSize !== previewSize) updateParams({ page: null, size: previewSize });
                          recordsHeading.current?.focus();
                        }}>Show preview records in table</button>}
                  </> : preview.isPending && <p className="muted">Loading preview…</p>}
                </section>
                <section className="env-history env-records" aria-labelledby="env-records-heading">
                  <h3 id="env-records-heading" tabIndex={-1} ref={recordsHeading}>Reading history</h3>
                  <p className="muted">All recorded zones for this stream · newest receipt first</p>
                  <p className="muted" role="status">{historyMessage}</p>
                  {readings.isError && <div role="alert">
                    <ErrorState message={readings.data ? 'Refresh failed—showing previously loaded readings.' : 'Readings could not be loaded.'}
                      retry={() => void readings.refetch()} />
                    {readings.data && <p className="muted">Last successful fetch: {formatter.format(readings.dataUpdatedAt)}</p>}
                  </div>}
                  {readings.data && <>
                    {uniqueRows.length ? (
                      <div className="table-scroll env-table" role="region" aria-label="Historical readings" tabIndex={0}>
                        <table>
                          <thead><tr><th scope="col">Value</th><th scope="col">Captured</th><th scope="col">Received by server</th><th scope="col">Sample quality</th><th scope="col">Recorded zone</th><th scope="col">Source sequence</th></tr></thead>
                          <tbody>
                            {uniqueRows.map(item => <tr key={item.id}>
                              <td><b>{readingValue(item.value, item.unit)}</b></td>
                              <td>{captureTime(item, formatter)}<small className="env-record-state">{observationState(item)}</small></td>
                              <td>{receiptTime(item.received_at, formatter, readings.dataUpdatedAt)}</td>
                              <td>{sampleQuality(item)}</td>
                              <td>{zoneLabel(item.zone)}</td>
                              <td>{item.source_seq ?? 'Not reported'}</td>
                            </tr>)}
                          </tbody>
                        </table>
                      </div>
                    ) : outOfRange === undefined && <EmptyState title="No readings recorded" detail="This stream has no returned history." />}
                    <Pagination currentPage={scopedPage} totalPages={readings.data.total_pages}
                      pageSize={pageSize} pageSizeOptions={pageSizes} enableKeyboardNavigation={false}
                      onPageChange={page => updateParams({ page })}
                      onPageSizeChange={size => updateParams({ size, page: null })} />
                  </>}
                </section>
              </section>
            </div>}
        </>}
    </div>
  );
}
