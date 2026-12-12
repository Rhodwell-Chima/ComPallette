import { useSyncExternalStore } from 'react';
import { onlineManager } from '@tanstack/react-query';
import { ApiError } from './api';
import type { CommandState } from './platformContracts';

export const wireId = /^[A-Za-z0-9_-]{1,23}$/;
export const wireHardwareId = /^[A-Za-z0-9_-]{1,32}$/;

const subscribeOnline = (notify: () => void) => onlineManager.subscribe(notify);
export function useGatewayOnline() {
  return useSyncExternalStore(subscribeOnline, () => onlineManager.isOnline());
}

export function gatewayOperationId() {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export function gatewayFieldError(error: unknown, field: string) {
  if (!(error instanceof ApiError) || !error.details || typeof error.details !== 'object') return;
  const value = (error.details as Record<string, unknown>)[field];
  if (typeof value === 'string') return value;
  if (Array.isArray(value)) return value.find((item): item is string => typeof item === 'string');
}

export function gatewayAccessLost(error: unknown, read = false) {
  return error instanceof ApiError && (error.status === 401
    || (error.status === 403 && error.code !== 'CSRF_REJECTED' && !error.code?.startsWith('ENROLLMENT_'))
    || (read && error.status === 404));
}

export function gatewayOutcomeUncertain(error: unknown) {
  return !(error instanceof ApiError) || error.status === 0 || error.status >= 500 || error.status === 408;
}

export const commandLabels: Record<CommandState, string> = {
  QUEUED: 'Queued',
  SENT: 'Sent to gateway',
  GATEWAY_RECEIVED: 'Received by gateway',
  DEVICE_CONFIRMED: 'Confirmed by device',
  REJECTED: 'Rejected by device',
  EXPIRED: 'Expired before confirmation',
};

export function isCommandActive(state: CommandState): boolean {
  return state === 'QUEUED' || state === 'SENT' || state === 'GATEWAY_RECEIVED';
}

export function commandTone(state: CommandState): 'confirmed' | 'queued' | 'timeout' | 'critical' {
  switch (state) {
    case 'DEVICE_CONFIRMED':
      return 'confirmed';
    case 'EXPIRED':
      return 'timeout';
    case 'REJECTED':
      return 'critical';
    default:
      return 'queued';
  }
}

export function commandRemainingMs(expiresAt: string | null | undefined, nowMs: number): number | null {
  if (!expiresAt) return null;
  const parsed = Date.parse(expiresAt);
  if (!Number.isFinite(parsed)) return null;
  return parsed - nowMs;
}

export function formatCountdown(ms: number): string {
  const clamped = Math.max(0, Math.ceil(ms / 1000));
  if (clamped < 60) return `${clamped}s`;
  const mins = Math.floor(clamped / 60);
  const secs = clamped % 60;
  return `${mins}m ${String(secs).padStart(2, '0')}s`;
}
