import type { DeviceDetail, TelemetryItem } from '../../types';
import { numberValue } from '../dashboard/dashboardModel';

export interface RebootMarker {
  previousSeq: number;
  nextSeq: number;
  previousUptimeMs: number;
  nextUptimeMs: number;
  receivedAt: number;
}

export function sortHistoryChronological(items: TelemetryItem[]): TelemetryItem[] {
  return [...items].sort((a, b) => a.received_at - b.received_at || a.seq - b.seq || a.id - b.id);
}

/**
 * Detects firmware reboot transitions where `uptime_ms` decreases between
 * sequential telemetry packets.
 */
export function detectRebootTransitions(chronological: TelemetryItem[]): RebootMarker[] {
  const markers: RebootMarker[] = [];
  for (let i = 1; i < chronological.length; i += 1) {
    const prev = chronological[i - 1];
    const next = chronological[i];
    if (
      typeof prev.uptime_ms === 'number' &&
      typeof next.uptime_ms === 'number' &&
      prev.uptime_ms > 0 &&
      next.uptime_ms < prev.uptime_ms
    ) {
      markers.push({
        previousSeq: prev.seq,
        nextSeq: next.seq,
        previousUptimeMs: prev.uptime_ms,
        nextUptimeMs: next.uptime_ms,
        receivedAt: next.received_at,
      });
    }
  }
  return markers;
}

export function formatUptimeMs(uptimeMs: number | null | undefined): string {
  if (typeof uptimeMs !== 'number' || !Number.isFinite(uptimeMs) || uptimeMs < 0) return '—';
  const totalSeconds = Math.floor(uptimeMs / 1000);
  const days = Math.floor(totalSeconds / 86400);
  const hours = Math.floor((totalSeconds % 86400) / 3600);
  const minutes = Math.floor((totalSeconds % 3600) / 60);
  const seconds = totalSeconds % 60;
  if (days > 0) return `${days}d ${hours}h ${minutes}m`;
  if (hours > 0) return `${hours}h ${minutes}m ${seconds}s`;
  if (minutes > 0) return `${minutes}m ${seconds}s`;
  return `${seconds}s`;
}

export function liveChannelReading(
  device: DeviceDetail,
  measurementKey: string,
  hasReport: boolean,
): string {
  if (!hasReport) return 'Unavailable';
  switch (measurementKey) {
    case 'co_ppm':
      return numberValue(device.latest_co) ? `${device.latest_co.toFixed(1)} ppm` : 'Unavailable';
    case 'temperature_c':
      return numberValue(device.latest_temp) ? `${device.latest_temp.toFixed(1)} °C` : 'Unavailable';
    case 'humidity_pct':
      return numberValue(device.latest_hum) ? `${device.latest_hum.toFixed(0)} %` : 'Unavailable';
    case 'pressure_pa':
      return numberValue(device.latest_pressure) ? `${Math.round(device.latest_pressure).toLocaleString()} Pa` : 'Unavailable';
    case 'gas_resistance_ohm':
      return numberValue(device.latest_gas_resistance)
        ? `${Math.round(device.latest_gas_resistance).toLocaleString()} Ω`
        : 'Unavailable';
    default: {
      const matching = device.measurements?.find((m) => m.measurement_key === measurementKey);
      if (matching && numberValue(matching.value)) {
        return `${matching.value} ${matching.unit}`.trim();
      }
      return 'Unavailable';
    }
  }
}
