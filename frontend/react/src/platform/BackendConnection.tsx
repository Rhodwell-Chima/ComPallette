import * as Popover from '@radix-ui/react-popover';
import { CircleCheck, CircleHelp, CircleX, LoaderCircle } from 'lucide-react';
import { type BackendHealth } from '../services/api';
import { formatTimestamp } from './ui';
import { POLL_OPERATIONAL_MS } from './queryKeys';
import { cn, navigationControl } from './navigation/styles';

export function BackendConnection({
  data,
  isError,
  dataUpdatedAt,
  routeKey,
  siteName,
  lastPacketReceivedMs,
  summaryError,
}: {
  data?: BackendHealth;
  isError: boolean;
  dataUpdatedAt: number;
  routeKey?: string;
  siteName?: string;
  lastPacketReceivedMs?: number | null;
  summaryError?: boolean;
}) {
  const label = isError
    ? data ? 'Status unverified' : 'Connection failed'
    : data?.status === 'healthy' ? 'Connected' : data ? 'Status unverified' : 'Checking';
  const Icon = label === 'Connected' ? CircleCheck
    : label === 'Checking' ? LoaderCircle
    : label === 'Connection failed' ? CircleX : CircleHelp;

  const details = [
    ['Service', data?.service || 'Unavailable'],
    ['Database', data?.database || 'Unavailable'],
    ['Version', data?.version || 'Unavailable'],
    ['Revision', data?.build_revision || 'Unavailable'],
    ['Last response', dataUpdatedAt > 0 ? formatTimestamp(dataUpdatedAt) : 'No response yet'],
  ];

  const showSiteIngress =
    siteName !== undefined || lastPacketReceivedMs !== undefined || summaryError !== undefined;

  const packetLabel = summaryError
    ? 'Unavailable'
    : lastPacketReceivedMs && lastPacketReceivedMs > 0
    ? formatTimestamp(lastPacketReceivedMs)
    : 'No packets recorded for this site';

  return (
    <>
      <span className="sr-only" role="status">Backend telemetry link: {label}</span>
      <Popover.Root key={routeKey}>
        <Popover.Trigger
          className={cn(navigationControl({ layout: 'utility' }), 'nav-connection')}
          data-connection={label}
          aria-label={`Backend telemetry link: ${label}`}
          title={`Backend telemetry link: ${label}`}
        >
          <Icon size={20} aria-hidden="true" />
          <span className="nav-connection-label" aria-hidden="true">{label}</span>
        </Popover.Trigger>
        <Popover.Portal>
          <Popover.Content className="nav-floating nav-diagnostics" align="end" sideOffset={8} collisionPadding={8} aria-label="Backend diagnostics">
            <h2 className="nav-dialog-title">Backend diagnostics</h2>
            <p className="nav-diagnostics-status">{label}</p>
            <dl>
              {details.map(([key, value]) => (
                <div key={key}><dt>{key}</dt><dd className="tabular-nums">{value}</dd></div>
              ))}
            </dl>
            {showSiteIngress && (
              <div className="mt-2.5 border-t border-[var(--border)] pt-2.5">
                <h3 className="m-0 text-xs font-bold uppercase tracking-wider text-[var(--muted)]">
                  Site telemetry ingress
                </h3>
                {data?.status === 'healthy' && !summaryError && lastPacketReceivedMs === 0 && (
                  <p className="mt-1 mb-1 text-[11px] font-medium text-[var(--warning)]">
                    API connected · No site packets recorded
                  </p>
                )}
                <dl>
                  {siteName && (
                    <div><dt>Active site</dt><dd>{siteName}</dd></div>
                  )}
                  <div>
                    <dt>Last site packet (server receipt)</dt>
                    <dd className="tabular-nums">{packetLabel}</dd>
                  </div>
                </dl>
                <p className="mb-0 mt-1.5 text-[11px] leading-snug text-[var(--muted)]">
                  Measures server packet receipt for this site (may include simulated traffic); API connectivity is independent of gateway uplink.
                </p>
              </div>
            )}
            <p className="nav-diagnostics-poll">Checked every {POLL_OPERATIONAL_MS / 1000} seconds</p>
          </Popover.Content>
        </Popover.Portal>
      </Popover.Root>
    </>
  );
}
