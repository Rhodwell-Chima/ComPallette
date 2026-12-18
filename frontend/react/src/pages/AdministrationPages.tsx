import { useQuery } from '@tanstack/react-query';
import { platformApi } from '../services/api';
import { usePlatform } from '../platform/PlatformContext';
import { EmptyState, ErrorState, LoadingState, PageHeader } from '../platform/ui';

export { AccessPage } from './access/AccessPage';
export { AuditPage } from './audit/AuditPage';
export { SitesZonesPage } from './sites/SitesZonesPage';

const reportLabels: Record<string, string> = {
  alerts_total: 'Incidents',
  personnel_total: 'Personnel records',
  assets_total: 'Asset records',
  telemetry_records: 'Telemetry records',
  measurement_records: 'Measurement readings',
};

export function ReportsPage() {
  const { selectedSiteId } = usePlatform();
  const report = useQuery({
    queryKey: ['reports', selectedSiteId],
    queryFn: () => platformApi.reports(selectedSiteId),
    enabled: Boolean(selectedSiteId),
  });
  if (!selectedSiteId) {
    return <EmptyState title="No site selected" detail="Select a site to view its reporting summary." />;
  }
  if (report.isLoading) return <LoadingState label="Loading report summary…" />;
  if (report.isError || !report.data) {
    return <ErrorState message="The report summary could not be loaded." retry={() => void report.refetch()} />;
  }
  const { site, summary } = report.data;
  const totals = Object.entries(summary);
  return (
    <>
      <PageHeader title="Reports" description={site?.name} />
      <section className="panel" aria-labelledby="report-totals">
        <div className="panel-heading">
          <h2 id="report-totals">Stored record totals</h2>
        </div>
        {totals.length ? (
          <dl className="record-totals">
            {totals.map(([key, value]) => (
              <div key={key}>
                <dt>{reportLabels[key] ?? key.replace(/_/g, ' ')}</dt>
                <dd>{value.toLocaleString()}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <EmptyState title="No summary available" detail="The server returned no totals for the selected site." />
        )}
      </section>
    </>
  );
}

export function IntegrationsPage() {
  const integrations = useQuery({
    queryKey: ['integrations'],
    queryFn: platformApi.integrations,
    staleTime: 60_000,
  });
  if (integrations.isLoading) return <LoadingState label="Checking configured integrations…" />;
  if (integrations.isError || !integrations.data) {
    return (
      <ErrorState
        message="Integration configuration could not be loaded."
        retry={() => void integrations.refetch()}
      />
    );
  }
  const { integrations: connections, message } = integrations.data;
  return (
    <>
      <PageHeader title="Integrations" />
      <section className="panel" aria-labelledby="integration-status">
        <div className="panel-heading">
          <h2 id="integration-status">External connections</h2>
        </div>
        <dl className="record-totals">
          <div>
            <dt>Configured integrations</dt>
            <dd>{connections.length}</dd>
          </div>
        </dl>
        {message && <p className="record-totals-message muted">{message}</p>}
      </section>
    </>
  );
}

export { SettingsPage } from './settings';
