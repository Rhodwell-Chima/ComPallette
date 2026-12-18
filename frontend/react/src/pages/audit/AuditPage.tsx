import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { Download, FileJson } from 'lucide-react';
import { platformApi } from '../../services/api';
import { usePlatform } from '../../platform/PlatformContext';
import { LoadingButton, SkeletonTable } from '../../platform/loading';
import { Pagination } from '../../platform/pagination';
import { EmptyState, ErrorState, PageHeader, StatusPill, formatTimestamp } from '../../platform/ui';
import { buildAuditExport, downloadExportPayload } from '../../utils/auditExport';

const AUDIT_PAGE_SIZES = [20, 50, 100];
const MAX_AUDIT_EXPORT_LIMIT = 500;

export function AuditPage() {
  const { selectedSiteId } = usePlatform();
  return <AuditContent key={selectedSiteId ?? 'none'} />;
}

function AuditContent() {
  const { selectedSite, selectedSiteId } = usePlatform();
  const [params, setParams] = useSearchParams();
  const [exportingFormat, setExportingFormat] = useState<'csv' | 'json' | null>(null);
  const [exportNotice, setExportNotice] = useState<{ text: string; isError?: boolean } | null>(null);

  const rawSize = Number(params.get('size'));
  const pageSize = AUDIT_PAGE_SIZES.includes(rawSize) ? rawSize : 20;
  const rawPage = Number(params.get('page'));
  const page = Number.isSafeInteger(rawPage) && rawPage > 1 ? rawPage : 1;
  const offset = (page - 1) * pageSize;

  const updateParams = (nextPage: number, nextSize: number) => {
    const next = new URLSearchParams(params);
    if (nextPage <= 1) next.delete('page');
    else next.set('page', String(nextPage));
    if (nextSize === 20) next.delete('size');
    else next.set('size', String(nextSize));
    setParams(next, { replace: true });
  };

  const audit = useQuery({
    queryKey: ['audit', selectedSiteId, page, pageSize],
    queryFn: ({ signal }) => platformApi.audit(selectedSiteId, { limit: pageSize, offset }, signal),
    enabled: Boolean(selectedSiteId),
    placeholderData: (previous, previousQuery) =>
      previousQuery?.queryKey[0] === 'audit' && previousQuery?.queryKey[1] === selectedSiteId
        ? previous
        : undefined,
  });

  if (!selectedSiteId) {
    return (
      <EmptyState
        title="No site selected"
        detail="Select a site to view its audit trail."
      />
    );
  }

  const total = audit.data?.total ?? audit.data?.audit_log.length ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = Math.min(page, totalPages);

  const handleExport = async (format: 'csv' | 'json') => {
    if (!selectedSiteId) return;
    setExportingFormat(format);
    setExportNotice(null);
    try {
      const exportLimit = total > 0 ? Math.min(total, MAX_AUDIT_EXPORT_LIMIT) : MAX_AUDIT_EXPORT_LIMIT;
      const data = await platformApi.audit(selectedSiteId, { limit: exportLimit, offset: 0 });
      const records = data.audit_log ?? [];
      const totalAvailable = data.total ?? records.length;
      const payload = buildAuditExport(records, totalAvailable, format, selectedSite);
      downloadExportPayload(payload);

      setExportNotice({
        text: payload.truncated
          ? `Exported ${payload.exportedCount.toLocaleString()} of ${payload.totalAvailable.toLocaleString()} recorded audit entries (latest ${payload.exportedCount.toLocaleString()}) to ${payload.filename}.`
          : `Exported all ${payload.exportedCount.toLocaleString()} recorded audit entries to ${payload.filename}.`,
      });
    } catch (error) {
      setExportNotice({
        text: error instanceof Error ? error.message : 'Failed to export audit records.',
        isError: true,
      });
    } finally {
      setExportingFormat(null);
    }
  };

  return (
    <>
      <PageHeader
        title="Audit log"
        description="Safety events and operator actions recorded for the selected site."
        actions={
          <div className="flex flex-wrap gap-2">
            <LoadingButton
              type="button"
              className="secondary"
              isLoading={exportingFormat === 'csv'}
              loadingText="Exporting CSV..."
              disabled={audit.isLoading || total === 0 || exportingFormat !== null}
              icon={<Download size={15} aria-hidden="true" />}
              onClick={() => void handleExport('csv')}
            >
              Export CSV
            </LoadingButton>
            <LoadingButton
              type="button"
              className="secondary"
              isLoading={exportingFormat === 'json'}
              loadingText="Exporting JSON..."
              disabled={audit.isLoading || total === 0 || exportingFormat !== null}
              icon={<FileJson size={15} aria-hidden="true" />}
              onClick={() => void handleExport('json')}
            >
              Export JSON
            </LoadingButton>
          </div>
        }
      />

      {exportNotice && (
        <p
          role={exportNotice.isError ? 'alert' : 'status'}
          className={`mb-3 rounded-md border px-3.5 py-2 text-xs font-medium ${
            exportNotice.isError
              ? 'border-[var(--danger)] bg-[color-mix(in_srgb,var(--danger)_10%,var(--surface))] text-[var(--danger)]'
              : 'border-[var(--border)] bg-[var(--surface)] text-[var(--text)]'
          }`}
        >
          {exportNotice.text}
        </p>
      )}

      <section className="panel overflow-hidden">
        {audit.isLoading ? (
          <div className="p-4">
            <SkeletonTable rows={6} columns={[160, 140, 120, 260]} />
          </div>
        ) : audit.isError || !audit.data ? (
          <ErrorState
            message="Audit history could not be loaded."
            retry={() => void audit.refetch()}
          />
        ) : audit.data.audit_log.length ? (
          <>
            <div className="table-scroll" role="region" aria-label="Audit entries" tabIndex={0}>
              <table>
                <thead>
                  <tr>
                    <th scope="col">Time</th>
                    <th scope="col">Action</th>
                    <th scope="col">Actor</th>
                    <th scope="col">Detail</th>
                  </tr>
                </thead>
                <tbody>
                  {audit.data.audit_log.map((entry) => (
                    <tr key={entry.id}>
                      <td className="whitespace-nowrap tabular-nums">{formatTimestamp(entry.timestamp)}</td>
                      <td>
                        <StatusPill value={entry.action} tone="neutral" />
                      </td>
                      <td>{entry.actor}</td>
                      <td>{entry.details}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="px-[18px] pb-[18px]">
              <Pagination
                currentPage={safePage}
                totalPages={totalPages}
                totalItems={total}
                pageSize={pageSize}
                pageSizeOptions={AUDIT_PAGE_SIZES}
                onPageChange={(nextPage) => updateParams(nextPage, pageSize)}
                onPageSizeChange={(nextSize) => updateParams(1, nextSize)}
              />
            </div>
          </>
        ) : (
          <EmptyState
            title="No audit entries"
            detail="No events or operator actions have been recorded for this site."
          />
        )}
      </section>
    </>
  );
}
