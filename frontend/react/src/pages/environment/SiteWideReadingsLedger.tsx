import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ArrowUpRight } from 'lucide-react';
import { Link } from 'react-router-dom';
import { platformApi } from '../../services/api';
import { Pagination } from '../../platform/pagination';
import { EmptyState, ErrorState, LoadingState, StatusPill } from '../../platform/ui';
import type { EnvironmentChannel, MeasurementReading } from '../../types';
import { numberValue, validTimestamp } from '../dashboard/dashboardModel';

const LEDGER_PAGE_SIZES = [20, 50, 100];

function readingQualityInfo(reading: MeasurementReading): { label: string; tone: 'good' | 'warn' | 'bad' | 'neutral' } {
  const isInvalid =
    reading.quality?.valid === false ||
    (reading.measurement_key === 'gas_resistance_ohm' && reading.quality?.gas_valid === false);
  if (isInvalid) return { label: 'Invalid', tone: 'bad' };
  if (reading.measurement_key === 'gas_resistance_ohm' && reading.quality?.warming === true) {
    return { label: 'Warming', tone: 'warn' };
  }
  if (reading.quality?.valid === true || reading.quality?.gas_valid === true) {
    return { label: 'Valid', tone: 'good' };
  }
  return { label: 'Unreported', tone: 'neutral' };
}

export function SiteWideReadingsLedger({
  siteId,
  organisationId,
  channels,
  formatter,
  timeZone,
  page,
  pageSize,
  onPageChange,
  onPageSizeChange,
  onOpenStream,
}: {
  siteId: number;
  organisationId?: number;
  channels: EnvironmentChannel[];
  formatter: Intl.DateTimeFormat;
  timeZone: string;
  page: number;
  pageSize: number;
  onPageChange: (page: number) => void;
  onPageSizeChange: (size: number) => void;
  onOpenStream: (streamKey: string) => void;
}) {
  const [measurementFilter, setMeasurementFilter] = useState('');

  // Keep selectedSiteId at index 2 so PlatformContext.queryBelongsToSite clears on site switch
  const ledgerQuery = useQuery({
    queryKey: ['environment-readings', organisationId, siteId, '__ALL__', page, pageSize],
    queryFn: ({ signal }) => platformApi.readings(siteId, undefined, { page, page_size: pageSize }, signal),
    enabled: Boolean(siteId),
    staleTime: 15_000,
    refetchOnWindowFocus: false,
  });

  const outOfRange =
    ledgerQuery.data && !ledgerQuery.isPlaceholderData && ledgerQuery.data.total_pages > 0 && page > ledgerQuery.data.total_pages
      ? ledgerQuery.data.total_pages
      : undefined;

  useEffect(() => {
    if (outOfRange !== undefined) onPageChange(outOfRange);
  }, [outOfRange, onPageChange]);

  const rows = ledgerQuery.data?.readings ?? [];
  const measurementKeys = Array.from(
    new Set(rows.map((r) => r.measurement_key).filter((k): k is string => Boolean(k))),
  ).sort();
  const visibleRows = measurementFilter ? rows.filter((r) => r.measurement_key === measurementFilter) : rows;

  const findMatchingChannel = (reading: MeasurementReading): EnvironmentChannel | undefined => {
    if (!reading.measurement_key) return undefined;
    return (
      channels.find((c) => c.node_id === reading.node_id && c.measurement_key === reading.measurement_key) ??
      channels.find((c) => c.measurement_key === reading.measurement_key)
    );
  };

  if (ledgerQuery.isPending) {
    return <LoadingState label="Loading all site readings..." />;
  }

  if (ledgerQuery.isError && !ledgerQuery.data) {
    return <ErrorState message="Site-wide readings ledger could not be loaded." retry={() => void ledgerQuery.refetch()} />;
  }

  return (
    <section className="panel" aria-labelledby="site-readings-ledger-heading">
      <div className="panel-heading">
        <div>
          <h2 id="site-readings-ledger-heading">All site readings ledger</h2>
          <p className="panel-subtitle m-0">
            Paginated physical measurements across all site streams · {timeZone}. Units are preserved per row without mixing chart axes.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-1.5 text-xs text-[var(--muted)]">
            <span>Filter key (this page)</span>
            <select
              aria-label="Filter measurement key on current page"
              value={measurementFilter}
              onChange={(e) => setMeasurementFilter(e.target.value)}
              className="rounded border border-[var(--border)] bg-[var(--surface-muted)] px-2 py-1 text-xs text-[var(--text)]"
            >
              <option value="">All keys</option>
              {measurementKeys.map((key) => (
                <option key={key} value={key}>
                  {key}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-1.5 text-xs text-[var(--muted)]">
            <span>Rows</span>
            <select
              aria-label="Ledger rows per page"
              value={pageSize}
              onChange={(e) => onPageSizeChange(Number(e.target.value))}
              className="rounded border border-[var(--border)] bg-[var(--surface-muted)] px-2 py-1 text-xs tabular-nums text-[var(--text)]"
            >
              {LEDGER_PAGE_SIZES.map((size) => (
                <option key={size} value={size}>
                  {size}
                </option>
              ))}
            </select>
          </label>
        </div>
      </div>

      {ledgerQuery.isError && (
        <div role="alert" className="mx-4 mb-3 rounded-md border border-[var(--warning)] bg-[color-mix(in_srgb,var(--warning)_10%,var(--surface))] px-3 py-2 text-xs text-[var(--text)]">
          Refresh failed—showing previously loaded readings.
        </div>
      )}

      {rows.length === 0 ? (
        <EmptyState
          title="No site-wide readings recorded"
          detail="Raw physical telemetry packets will appear in this ledger once nodes report measurements."
        />
      ) : (
        <>
          <div className="px-4 pb-2 text-xs tabular-nums text-[var(--muted)]">
            Showing <strong className="text-[var(--text)]">{visibleRows.length}</strong> of{' '}
            <strong className="text-[var(--text)]">{ledgerQuery.data?.total ?? rows.length}</strong> total recorded site readings
          </div>

          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Received</th>
                  <th>Stream / Key</th>
                  <th>Node</th>
                  <th>Zone</th>
                  <th className="text-right">Value</th>
                  <th>Quality</th>
                  <th className="text-right">Inspect</th>
                </tr>
              </thead>
              <tbody>
                {visibleRows.map((reading) => {
                  const quality = readingQualityInfo(reading);
                  const matchedChannel = findMatchingChannel(reading);
                  const zoneText = !reading.zone || reading.zone === 'UNASSIGNED' ? 'Unassigned' : reading.zone;
                  return (
                    <tr key={reading.id}>
                      <td className="tabular-nums text-xs text-[var(--muted)]">
                        {validTimestamp(reading.received_at) ? (
                          <time dateTime={new Date(reading.received_at).toISOString()}>
                            {formatter.format(reading.received_at)}
                          </time>
                        ) : (
                          'Time not reported'
                        )}
                      </td>
                      <td className="font-mono text-xs text-[var(--text)]">
                        {reading.measurement_key ?? 'unkeyed'}
                      </td>
                      <td className="font-mono text-xs">
                        <Link to={`/devices/${encodeURIComponent(reading.node_id)}`} className="inline-flex items-center gap-1 hover:underline">
                          {reading.node_id}
                          <ArrowUpRight size={12} aria-hidden="true" />
                        </Link>
                      </td>
                      <td className="text-xs text-[var(--muted)]">{zoneText}</td>
                      <td className="text-right font-mono text-xs font-semibold tabular-nums text-[var(--text)]">
                        {reading.value == null
                          ? 'Not reported'
                          : numberValue(reading.value)
                            ? `${reading.value} ${reading.unit}`
                            : 'Invalid'}
                      </td>
                      <td>
                        <StatusPill value={quality.label} tone={quality.tone} />
                      </td>
                      <td className="text-right">
                        {matchedChannel ? (
                          <button
                            type="button"
                            className="button ghost cp-btn-compact"
                            onClick={() => onOpenStream(matchedChannel.key)}
                          >
                            Open stream
                          </button>
                        ) : (
                          <Link
                            to={`/devices/${encodeURIComponent(reading.node_id)}`}
                            className="button ghost cp-btn-compact"
                          >
                            Open node
                          </Link>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {ledgerQuery.data && ledgerQuery.data.total_pages > 1 && (
            <div className="border-t border-[var(--border)] px-4 py-3">
              <Pagination
                currentPage={ledgerQuery.data.page}
                totalPages={ledgerQuery.data.total_pages}
                onPageChange={onPageChange}
              />
            </div>
          )}
        </>
      )}
    </section>
  );
}
