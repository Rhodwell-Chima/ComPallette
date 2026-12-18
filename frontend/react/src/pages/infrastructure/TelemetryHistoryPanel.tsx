import { useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Activity, AlertTriangle, BatteryCharging, RotateCcw } from 'lucide-react';
import { platformApi } from '../../services/api';
import { ActionEmptyState, ControlPanel, PanelHeader } from '../../platform/ControlPanel';
import { StatusBadge } from '../../platform/StatusBadge';
import { SkeletonTable } from '../../platform/loading';
import { ErrorState } from '../../platform/ui';
import { ObservationText } from '../../utils/observation';
import { dashboardTimeFormatter } from '../dashboard/DashboardPanels';
import { numberValue } from '../dashboard/dashboardModel';
import {
  detectRebootTransitions,
  formatUptimeMs,
  sortHistoryChronological,
} from './telemetryHistoryModel';

export function TelemetryHistoryPanel({
  nodeId,
  siteId,
  timeZone,
}: {
  nodeId: string;
  siteId: number;
  timeZone: string;
}) {
  const [limit, setLimit] = useState<50 | 100>(50);
  const [packetFilter, setPacketFilter] = useState<'physical' | 'all'>('all');
  const format = useMemo(() => dashboardTimeFormatter(timeZone), [timeZone]);

  const historyQuery = useQuery({
    queryKey: ['node-history', siteId, nodeId, limit],
    queryFn: ({ signal }) => platformApi.nodeHistory(nodeId, limit, siteId, signal),
    enabled: Boolean(siteId && nodeId),
    staleTime: 15_000,
  });

  const rawPackets = useMemo(
    () => historyQuery.data?.history ?? [],
    [historyQuery.data?.history],
  );

  const visibleNewestFirst = useMemo(
    () =>
      packetFilter === 'physical'
        ? rawPackets.filter((item) => !item.is_simulated)
        : rawPackets,
    [rawPackets, packetFilter],
  );

  const chronological = useMemo(
    () => sortHistoryChronological(visibleNewestFirst),
    [visibleNewestFirst],
  );

  const reboots = useMemo(
    () => detectRebootTransitions(chronological),
    [chronological],
  );

  const batteryPoints = useMemo(() => {
    const valid = chronological.filter((item) => numberValue(item.battery_v) && item.battery_v > 0);
    if (!valid.length) return [];
    const minTs = valid[0].received_at;
    const maxTs = valid[valid.length - 1].received_at;
    const spanTs = Math.max(1, maxTs - minTs);
    const minV = 2.6;
    const maxV = 4.3;

    return valid.map((item, idx) => {
      const x = valid.length === 1 ? 300 : 32 + ((item.received_at - minTs) / spanTs) * 536;
      const clampedV = Math.min(maxV, Math.max(minV, item.battery_v!));
      const y = 130 - ((clampedV - minV) / (maxV - minV)) * 108;
      return {
        key: `${item.id}-${idx}`,
        x,
        y,
        volts: item.battery_v!,
        seq: item.seq,
        simulated: item.is_simulated,
        sensorOk: item.sensor_ok,
        receivedAt: item.received_at,
      };
    });
  }, [chronological]);

  const rebootMarkerXs = useMemo(() => {
    if (!batteryPoints.length) return [];
    const minTs = batteryPoints[0].receivedAt;
    const maxTs = batteryPoints[batteryPoints.length - 1].receivedAt;
    const spanTs = Math.max(1, maxTs - minTs);
    return reboots.map((rb, idx) => ({
      key: `rb-${rb.previousSeq}-${rb.nextSeq}-${idx}`,
      x: batteryPoints.length === 1 ? 300 : 32 + ((rb.receivedAt - minTs) / spanTs) * 536,
      label: `Reboot detected between seq #${rb.previousSeq} and #${rb.nextSeq}`,
    }));
  }, [batteryPoints, reboots]);

  return (
    <ControlPanel aria-labelledby="device-telemetry-history-heading">
      <PanelHeader
        title="Telemetry & power history"
        titleId="device-telemetry-history-heading"
        subtitle="Discrete packet records (heartbeats and BME688 pressure/gas readings are excluded)"
        badge={
          historyQuery.data ? (
            <StatusBadge variant="neutral" size="sm">
              {visibleNewestFirst.length} packets
            </StatusBadge>
          ) : undefined
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <div className="segmented" style={{ margin: 0 }} role="group" aria-label="Packet source filter">
              <button
                type="button"
                aria-pressed={packetFilter === 'all'}
                className={packetFilter === 'all' ? 'active' : ''}
                onClick={() => setPacketFilter('all')}
              >
                All
              </button>
              <button
                type="button"
                aria-pressed={packetFilter === 'physical'}
                className={packetFilter === 'physical' ? 'active' : ''}
                onClick={() => setPacketFilter('physical')}
              >
                Physical only
              </button>
            </div>
            <div className="segmented" style={{ margin: 0 }} role="group" aria-label="History packet limit">
              {([50, 100] as const).map((n) => (
                <button
                  key={n}
                  type="button"
                  aria-pressed={limit === n}
                  className={limit === n ? 'active' : ''}
                  onClick={() => setLimit(n)}
                >
                  {n}
                </button>
              ))}
            </div>
          </div>
        }
      />

      <div className="cp-panel-body grid gap-4">
        {historyQuery.isLoading ? (
          <SkeletonTable rows={4} columns={[60, 140, 80, 90, 90, 80]} />
        ) : historyQuery.isError ? (
          <ErrorState
            message="Device telemetry history could not be loaded."
            retry={() => void historyQuery.refetch()}
          />
        ) : visibleNewestFirst.length === 0 ? (
          <ActionEmptyState
            compact
            icon={<Activity size={18} />}
            title="No telemetry packets recorded"
            description="No telemetry packets recorded (heartbeats are excluded from telemetry history). Barometric pressure and gas resistance readings appear under Recent measurements and Environmental Monitoring."
          />
        ) : (
          <>
            {reboots.length > 0 && (
              <div
                role="status"
                className="flex flex-wrap items-center gap-2 rounded-md border border-[var(--warning)] bg-[color-mix(in_srgb,var(--warning)_10%,var(--surface))] px-3 py-2 text-xs text-[var(--text)]"
              >
                <RotateCcw size={14} className="shrink-0 text-[var(--warning)]" aria-hidden="true" />
                <span>
                  {reboots
                    .map((r) => `Reboot detected between seq #${r.previousSeq} and #${r.nextSeq}`)
                    .join(' · ')}
                </span>
              </div>
            )}

            <div className="rounded-md border border-[var(--border)] bg-[var(--surface-muted)] p-3">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--muted)]">
                <span className="inline-flex items-center gap-1.5 font-semibold text-[var(--text)]">
                  <BatteryCharging size={14} aria-hidden="true" />
                  Discrete battery voltage samples (non-interpolated)
                </span>
                <span className="flex flex-wrap items-center gap-3">
                  <span className="inline-flex items-center gap-1">
                    <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
                      <circle cx="5" cy="5" r="3.5" fill="var(--primary)" />
                    </svg>
                    Physical
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
                      <polygon points="5,1 9,5 5,9 1,5" fill="var(--surface)" stroke="var(--warning)" strokeWidth="1.5" />
                    </svg>
                    Simulated
                  </span>
                  {reboots.length > 0 && (
                    <span className="inline-flex items-center gap-1 text-[var(--warning)]">
                      <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
                        <line x1="5" y1="1" x2="5" y2="9" stroke="var(--warning)" strokeWidth="1.5" strokeDasharray="2 2" />
                      </svg>
                      Reboot
                    </span>
                  )}
                </span>
              </div>

              {batteryPoints.length > 0 ? (
                <svg
                  viewBox="0 0 600 156"
                  className="h-36 w-full"
                  role="img"
                  aria-label={`Discrete battery voltage scatter plot across ${batteryPoints.length} telemetry packets${reboots.length ? ` with ${reboots.length} detected reboot(s)` : ''}`}
                >
                  {[4.2, 3.7, 3.0].map((refV) => {
                    const y = 130 - ((refV - 2.6) / (4.3 - 2.6)) * 108;
                    return (
                      <g key={refV}>
                        <line
                          x1={32}
                          y1={y}
                          x2={568}
                          y2={y}
                          stroke="var(--border)"
                          strokeDasharray="3 3"
                        />
                        <text
                          x={4}
                          y={y + 4}
                          fill="var(--muted)"
                          fontSize="10"
                          className="tabular-nums"
                        >
                          {refV.toFixed(1)}V
                        </text>
                      </g>
                    );
                  })}

                  {rebootMarkerXs.map((marker) => (
                    <line
                      key={marker.key}
                      x1={marker.x}
                      y1={16}
                      x2={marker.x}
                      y2={136}
                      stroke="var(--warning)"
                      strokeWidth="1.5"
                      strokeDasharray="4 3"
                    >
                      <title>{marker.label}</title>
                    </line>
                  ))}

                  {batteryPoints.map((pt) =>
                    pt.simulated ? (
                      <polygon
                        key={pt.key}
                        points={`${pt.x},${pt.y - 4} ${pt.x + 4},${pt.y} ${pt.x},${pt.y + 4} ${pt.x - 4},${pt.y}`}
                        fill="var(--surface)"
                        stroke="var(--warning)"
                        strokeWidth="1.5"
                      >
                        <title>{`Seq #${pt.seq} (Simulated): ${pt.volts.toFixed(2)} V`}</title>
                      </polygon>
                    ) : (
                      <circle
                        key={pt.key}
                        cx={pt.x}
                        cy={pt.y}
                        r={3.5}
                        fill={pt.sensorOk ? 'var(--primary)' : 'var(--danger)'}
                      >
                        <title>{`Seq #${pt.seq}: ${pt.volts.toFixed(2)} V`}</title>
                      </circle>
                    ),
                  )}
                </svg>
              ) : (
                <p className="m-0 text-xs text-[var(--muted)]">
                  No positive battery voltage samples in the selected packets.
                </p>
              )}
            </div>

            <div className="table-scroll" role="region" aria-label="Telemetry packet table" tabIndex={0}>
              <table>
                <thead>
                  <tr>
                    <th scope="col">Seq</th>
                    <th scope="col">Received</th>
                    <th scope="col">Capture provenance</th>
                    <th scope="col">Battery</th>
                    <th scope="col">Uptime</th>
                    <th scope="col">Sensor</th>
                    <th scope="col">Fall</th>
                    <th scope="col">Zone</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleNewestFirst.map((item) => (
                    <tr key={item.id}>
                      <td className="font-mono tabular-nums">
                        #{item.seq}
                        {item.is_simulated && (
                          <StatusBadge variant="warning" size="sm" className="ml-1.5">
                            Sim
                          </StatusBadge>
                        )}
                      </td>
                      <td className="whitespace-nowrap tabular-nums">{format(item.received_at)}</td>
                      <td>
                        <ObservationText observation={item} formatTime={format} />
                      </td>
                      <td className="tabular-nums">
                        {numberValue(item.battery_v) && item.battery_v > 0
                          ? `${item.battery_v.toFixed(2)} V`
                          : '—'}
                      </td>
                      <td className="tabular-nums">{formatUptimeMs(item.uptime_ms)}</td>
                      <td>
                        <StatusBadge variant={item.sensor_ok ? 'online' : 'offline'} size="sm">
                          {item.sensor_ok ? 'OK' : 'Fault'}
                        </StatusBadge>
                      </td>
                      <td>
                        {item.fall_detected ? (
                          <StatusBadge
                            variant="critical"
                            size="sm"
                            icon={<AlertTriangle size={11} />}
                          >
                            Fall
                          </StatusBadge>
                        ) : (
                          'No'
                        )}
                      </td>
                      <td className="font-mono">{item.zone || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </ControlPanel>
  );
}
