import { useQuery } from '@tanstack/react-query';
import { ArrowUpRight, Gauge } from 'lucide-react';
import { Link } from 'react-router-dom';
import { platformApi } from '../../services/api';
import { ActionEmptyState, ControlPanel, PanelHeader } from '../../platform/ControlPanel';
import { StatusBadge } from '../../platform/StatusBadge';
import { SkeletonText } from '../../platform/loading';
import { ErrorState } from '../../platform/ui';
import type { DeviceDetail } from '../../types';
import { liveChannelReading } from './telemetryHistoryModel';

export function SensorCapabilitiesPanel({
  device,
  siteId,
  hasReport,
}: {
  device: DeviceDetail;
  siteId: number;
  hasReport: boolean;
}) {
  const capQuery = useQuery({
    queryKey: ['node-capabilities', siteId, device.node_id],
    queryFn: ({ signal }) => platformApi.nodeCapabilities(device.node_id, siteId, signal),
    enabled: Boolean(siteId && device.node_id),
    staleTime: 30_000,
  });

  const siteMatches = capQuery.data?.site === siteId;
  const capabilities = siteMatches ? capQuery.data?.capabilities ?? [] : [];

  return (
    <ControlPanel aria-labelledby="device-capabilities-heading">
      <PanelHeader
        title="Registered sensor capabilities"
        titleId="device-capabilities-heading"
        subtitle="Active channels reported by this node"
        badge={
          siteMatches ? (
            <StatusBadge variant="neutral" size="sm">
              {capabilities.length}
            </StatusBadge>
          ) : undefined
        }
      />

      <div className="cp-panel-body">
        {capQuery.isLoading ? (
          <SkeletonText lines={3} />
        ) : capQuery.isError ? (
          <ErrorState
            message="Registered capabilities could not be loaded."
            retry={() => void capQuery.refetch()}
          />
        ) : !siteMatches || capabilities.length === 0 ? (
          <ActionEmptyState
            compact
            icon={<Gauge size={18} />}
            title="No sensor capabilities registered"
            description="Channels register automatically once this node transmits physical environmental telemetry."
          />
        ) : (
          <ul className="m-0 grid list-none gap-2.5 p-0">
            {capabilities.map((cap) => {
              const liveValue = liveChannelReading(device, cap.measurement_key, hasReport);
              const thresholds =
                cap.warning_threshold != null || cap.critical_threshold != null
                  ? `Warn ${cap.warning_threshold ?? '—'} / Crit ${cap.critical_threshold ?? '—'} ${cap.unit}`
                  : 'Thresholds: Not configured';
              const streamParam = encodeURIComponent(`${device.node_id}:${cap.measurement_key}`);

              return (
                <li
                  key={cap.id}
                  className="grid gap-1.5 rounded-md border border-[var(--border)] bg-[var(--surface-muted)] p-2.5 text-xs"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <strong className="block text-[var(--text)]">{cap.display_name}</strong>
                      <span className="font-mono text-[11px] text-[var(--muted)]">
                        {cap.measurement_key} · {cap.unit}
                      </span>
                    </div>
                    <strong className="tabular-nums text-[var(--text)]">{liveValue}</strong>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[var(--muted)]">
                    <span className="tabular-nums">{thresholds}</span>
                    <Link
                      className="inline-flex items-center gap-1 font-semibold text-[var(--primary)] underline underline-offset-2"
                      to={`/environment?site=${siteId}&stream=${streamParam}`}
                    >
                      Open stream <ArrowUpRight size={12} aria-hidden="true" />
                    </Link>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </ControlPanel>
  );
}
