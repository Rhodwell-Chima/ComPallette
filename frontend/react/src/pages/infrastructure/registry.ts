import { onlineManager, useQuery } from '@tanstack/react-query';
import { useSyncExternalStore } from 'react';
import { usePlatform } from '../../platform/PlatformContext';
import { POLL_OPERATIONAL_MS } from '../../platform/queryKeys';
import { ApiError, platformApi } from '../../services/api';
import type { NodeItem } from '../../types';
import { validTimestamp } from '../dashboard/dashboardModel';
import { knownAge, observationTimestamp } from '../../utils/observation';

export const reportingLabels = {
  online: 'Online',
  stale: 'Stale',
  offline: 'Offline',
  never: 'Never reported',
  unknown: 'Unknown',
} as const;

export type ReportingStatus = keyof typeof reportingLabels;

export const roleLabels = { WEARABLE: 'Wearable', ANCHOR: 'Anchor', GATEWAY: 'Gateway' };

export function reportingStatus(node: NodeItem, fetchedAt: number): ReportingStatus {
  if (node.last_seen_ts === 0) return 'never';
  if (!validTimestamp(node.last_seen_ts) || node.last_seen_ts > fetchedAt) return 'unknown';
  switch (node.status) {
    case 'ONLINE': return observationTimestamp(node.communication_observed_at_ms)
      && knownAge(node.communication_observation_age_ms) ? 'online' : 'unknown';
    case 'STALE': return 'stale';
    case 'OFFLINE': return 'offline';
    default: return 'unknown';
  }
}

export function recordScope(node: NodeItem, fetchedAt: number) {
  if (node.archived) return 'archived';
  if (node.is_simulated === true && validTimestamp(node.last_seen_ts) && node.last_seen_ts <= fetchedAt) return 'simulated';
  return 'active';
}

export function deniedDeviceAccess(error: unknown) {
  return error instanceof ApiError && [401, 403, 404].includes(error.status);
}

const subscribeOnline = (notify: () => void) => onlineManager.subscribe(notify);

export function useDeviceRegistry() {
  const { selectedSiteId, selectedSite } = usePlatform();
  const online = useSyncExternalStore(subscribeOnline, () => onlineManager.isOnline(), () => true);
  const query = useQuery({
    queryKey: ['devices', selectedSiteId, selectedSite?.organisation],
    queryFn: ({ signal }) => platformApi.devices(selectedSiteId, undefined, signal),
    enabled: !!selectedSiteId,
    staleTime: POLL_OPERATIONAL_MS,
    refetchInterval: query => deniedDeviceAccess(query.state.error) ? false : POLL_OPERATIONAL_MS,
  });

  return { query, online };
}
