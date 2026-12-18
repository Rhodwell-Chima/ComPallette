import type { GatewaysResponse, GatewayMutationResult, CommandMutationResult, GatewayRequest, CommandRequest, CommissionRequest } from './platformContracts';
import type { DeviceDetail } from '../types';
import {
  AlertItem,
  AlertSeverity,
  AuditItem,
  DeviceCapability,
  Level,
  NodeItem,
  SystemSummary,
  TelemetryItem,
  AssetItem,
  AssetFields,
  AssetRegistry,
  AssetDetail,
  AssetImpact,
  DashboardData,
  EnhancedDashboardData,
  EnvironmentChannel,
  FacilityLayout,
  MeasurementReading,
  Organisation,
  PersonnelItem,
  PersonnelFields,
  PersonnelRoster,
  PersonDetail,
  PlatformPreset,
  SearchResult,
  Site,
  Structure,
  SiteMembership,
  TwinData,
  Zone,
  AdminUserItem,
  AdminUserListResponse,
} from '../types';

const API_BASE = '';
export const API_CONTRACT_VERSION = 2;

export type ApiErrorKind = 'authentication' | 'forbidden' | 'conflict' | 'retired' | 'validation' | 'unavailable' | 'server';

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly kind: ApiErrorKind,
    public readonly code?: string,
    public readonly details?: unknown,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export interface OperatorSession {
  authenticated: boolean;
  username?: string;
  is_staff?: boolean;
  is_superuser?: boolean;
  capabilities?: string[];
  sites?: Site[];
}

export interface BackendHealth {
  status: 'healthy';
  service: string;
  version: string;
  build_revision: string;
  database: string;
}

type AuthenticationFailureHandler = () => void;
let authenticationFailureHandler: AuthenticationFailureHandler | undefined;
let operatorRequestGeneration = 0;
const operatorRequests = new Map<AbortController, number | undefined>();
const siteGenerations = new Map<number, number>();
const revokedSites = new Set<number>();
const siteAccessListeners = new Set<(site: number) => void>();

export function subscribeSiteAccessLoss(listener: (site: number) => void): () => void {
  siteAccessListeners.add(listener);
  return () => { siteAccessListeners.delete(listener); };
}

export function revokeOperatorSite(site: number): void {
  if (revokedSites.has(site)) return;
  revokedSites.add(site);
  siteGenerations.set(site, (siteGenerations.get(site) ?? 0) + 1);
  for (const [controller, requestSite] of operatorRequests) if (requestSite === site) controller.abort();
  for (const listener of siteAccessListeners) listener(site);
}

/** Only a successful, fresh authorization bootstrap may restore a revoked site. */
export function restoreOperatorSite(site: number): void { revokedSites.delete(site); }

export function captureOperatorScope(site?: number): () => boolean {
  const generation = operatorRequestGeneration;
  const siteGeneration = site === undefined ? 0 : siteGenerations.get(site) ?? 0;
  return () => generation === operatorRequestGeneration && (site === undefined
    || (!revokedSites.has(site) && siteGeneration === (siteGenerations.get(site) ?? 0)));
}

/** Invalidate before logout/account changes so late responses cannot affect a new session. */
export function invalidateOperatorRequests(): void {
  operatorRequestGeneration += 1;
  for (const controller of operatorRequests.keys()) controller.abort();
  operatorRequests.clear();
  revokedSites.clear();
  siteGenerations.clear();
}

function assertRequestGeneration(generation: number): void {
  if (generation !== operatorRequestGeneration) throw new DOMException('The operator session changed.', 'AbortError');
}

export function setAuthenticationFailureHandler(handler: AuthenticationFailureHandler): () => void {
  authenticationFailureHandler = handler;
  return () => {
    if (authenticationFailureHandler === handler) authenticationFailureHandler = undefined;
  };
}

export const registerAuthenticationFailureHandler = setAuthenticationFailureHandler;

function csrfToken(): string {
  return decodeURIComponent(
    document.cookie.split('; ').find(row => row.startsWith('csrftoken='))?.split('=')[1] ?? '',
  );
}

function errorKind(status: number): ApiErrorKind {
  if (status === 401) return 'authentication';
  if (status === 403) return 'forbidden';
  if (status === 409) return 'conflict';
  if (status === 410) return 'retired';
  if (status >= 400 && status < 500) return 'validation';
  return 'server';
}

async function responseMessage(response: Response): Promise<string> {
  try {
    const payload = await response.clone().json();
    if (typeof payload?.error === 'string') return payload.error;
    if (typeof payload?.detail === 'string') return payload.detail;
  } catch {
    // The status below is still a safe, useful error when a proxy returns HTML.
  }

  if (response.status === 401 || response.status === 403) return 'Your operator session is not authorised.';
  if (response.status >= 500) return 'The backend could not complete the request.';
  return `The backend rejected the request (${response.status}).`;
}

interface RequestOptions {
  notifyAuthenticationFailure?: boolean;
  siteId?: number;
  revokeSiteOnForbidden?: boolean;
}

function requestSite(path: string, options: RequestOptions): number | undefined {
  const value = options.siteId ?? new URL(path, 'http://local').searchParams.get('site_id')
    ?? new URL(path, 'http://local').searchParams.get('site');
  return value != null && Number.isSafeInteger(Number(value)) && Number(value) > 0 ? Number(value) : undefined;
}

export async function request(path: string, init: RequestInit = {}, options: RequestOptions = {}): Promise<Response> {
  const generation = operatorRequestGeneration;
  const site = requestSite(path, options);
  const scopeIsCurrent = captureOperatorScope(site);
  if (!scopeIsCurrent()) throw new DOMException('Site access changed.', 'AbortError');
  const controller = new AbortController();
  const abort = () => controller.abort();
  if (init.signal?.aborted) controller.abort();
  init.signal?.addEventListener('abort', abort, { once: true });
  operatorRequests.set(controller, site);
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      credentials: 'same-origin',
      ...init,
      signal: controller.signal,
    });
    assertRequestGeneration(generation);
    if (controller.signal.aborted || !scopeIsCurrent()) throw new DOMException('Request cancelled.', 'AbortError');
  } catch (error) {
    if (controller.signal.aborted || generation !== operatorRequestGeneration) throw new DOMException('Request cancelled.', 'AbortError');
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiError('The ComPallette backend is unavailable. Check the service and network connection.', 0, 'unavailable');
  } finally {
    operatorRequests.delete(controller);
    init.signal?.removeEventListener('abort', abort);
  }

  if (response.ok) return response;

  const payload = await response.clone().json().catch(() => ({}));
  const message = await responseMessage(response);
  assertRequestGeneration(generation);
  if (init.signal?.aborted || !scopeIsCurrent()) throw new DOMException('Request cancelled.', 'AbortError');
  const kind = errorKind(response.status);
  if (kind === 'authentication' && options.notifyAuthenticationFailure !== false) {
    authenticationFailureHandler?.();
  }
  if (response.status === 403 && options.revokeSiteOnForbidden && site !== undefined) revokeOperatorSite(site);
  throw new ApiError(message, response.status, kind, payload.error_code, payload.details ?? payload);
}

function jsonRequest(method: string, body?: unknown): RequestInit {
  return {
    method,
    headers: {
      ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
      'X-CSRFToken': csrfToken(),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  };
}

export async function initialiseCsrf(): Promise<void> {
  await request('/api/v1/auth/csrf', {}, { notifyAuthenticationFailure: false });
}

export async function fetchCsrfToken(): Promise<string> {
  await initialiseCsrf();
  return csrfToken();
}

export async function getOperatorSession(): Promise<OperatorSession | null> {
  try {
    return await (await request('/api/v1/auth/session', {}, { notifyAuthenticationFailure: false })).json();
  } catch (error) {
    if (error instanceof ApiError && error.kind === 'authentication') return null;
    throw error;
  }
}

export async function signInOperator(username: string, password: string): Promise<OperatorSession> {
  return (await request(
    '/api/v1/auth/session',
    jsonRequest('POST', { username, password }),
    { notifyAuthenticationFailure: false },
  )).json();
}

export async function signOutOperator(): Promise<void> {
  await request('/api/v1/auth/session', jsonRequest('DELETE'), { notifyAuthenticationFailure: false });
}

export async function fetchBackendHealth(): Promise<BackendHealth> {
  return (await request('/health/', {}, { notifyAuthenticationFailure: false })).json();
}

export async function fetchSummary(): Promise<SystemSummary> {
  return (await request('/api/v1/system/summary')).json();
}

export async function fetchSystemSummary(): Promise<SystemSummary> {
  return fetchSummary();
}

function siteQuery(siteId?: number, params: Record<string, string | number | undefined> = {}): string {
  const search = new URLSearchParams();
  if (siteId) search.set('site_id', String(siteId));
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') search.set(key, String(value));
  }
  const serialized = search.toString();
  return serialized ? `?${serialized}` : '';
}

async function json<T>(path: string, init?: RequestInit, options?: RequestOptions): Promise<T> {
  const generation = operatorRequestGeneration;
  const scopeIsCurrent = captureOperatorScope(requestSite(path, options ?? {}));
  const response = await request(path, init, options);
  const data: T = await response.json();
  assertRequestGeneration(generation);
  if (init?.signal?.aborted || !scopeIsCurrent()) throw new DOMException('Request cancelled.', 'AbortError');
  return data;
}

function gatewayContractError(message: string) {
  return new ApiError(message, 502, 'server', 'GATEWAY_CONTRACT_MISMATCH');
}

async function gatewayWrite<T>(path: string, input: unknown, siteId?: number): Promise<T> {
  const deadline = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<never>((_, reject) => {
    timer = globalThis.setTimeout(() => {
      reject(new ApiError('The server did not respond in time.', 408, 'unavailable', 'REQUEST_TIMEOUT'));
      deadline.abort();
    }, 15_000);
  });
  try {
    return await Promise.race([json<T>(path, { ...jsonRequest('POST', input), signal: deadline.signal }, { siteId }), timeout]);
  } finally {
    globalThis.clearTimeout(timer);
  }
}

async function gatewaySnapshot(site: number, signal?: AbortSignal) {
  const data = await json<GatewaysResponse>(`/api/v1/gateways${siteQuery(undefined, { site })}`, { signal });
  if (!data || ![data.gateways, data.discoveries, data.devices, data.commands].every(Array.isArray)
      || data.gateways.some(gateway => gateway?.site_id !== site)) {
    throw gatewayContractError('The gateway response does not match the selected site or supported backend contract.');
  }
  return data;
}

async function submitCommand(input: CommandRequest | (CommissionRequest & { kind: 'PROVISION' }), siteId?: number) {
  const result = await gatewayWrite<CommandMutationResult>('/api/v1/commands', input, siteId);
  if (!result || result.command_id !== input.operation_id || typeof result.state !== 'string') {
    throw gatewayContractError('The command response could not be matched to this request.');
  }
  return result;
}

export const platformApi = {
  entity: (kind: string, id: string) => json<Record<string, any>>(`/api/v1/entities/${kind}/${encodeURIComponent(id)}`),
  deviceDetail: (id: string, signal?: AbortSignal) => json<DeviceDetail>(`/api/v1/entities/devices/${encodeURIComponent(id)}`, { signal }),
  entityAction: (kind: string, id: string, input: Record<string, unknown>) => json<Record<string, unknown>>(`/api/v1/entities/${kind}/${encodeURIComponent(id)}`, jsonRequest('POST', input)),
  transferPreview: (kind: string, id: string, destination: number) => json<{ assignment_ids: number[]; custody_ids: number[] }>(`/api/v1/entities/${kind}/${encodeURIComponent(id)}?preview_destination=${destination}`),
  eligibleDevices: (site: number, q = '', signal?: AbortSignal) => json<{ nodes: NodeItem[] }>(`/api/v1/devices/eligible${siteQuery(site, { q })}`, { signal }),
  gateways: gatewaySnapshot,
  gatewayAction: (input: GatewayRequest) => gatewayWrite<GatewayMutationResult>('/api/v1/gateways', input, input.site),
  command: (input: CommandRequest, siteId?: number) => submitCommand(input, siteId),
  commissionDevice: (data: CommissionRequest, siteId?: number) => submitCommand({ kind: 'PROVISION', ...data }, siteId),
  bootstrap: (signal?: AbortSignal) => json<{ contract_version: number; build_revision: string; organisations: Organisation[]; sites: Site[]; capabilities: string[]; site_capabilities?: Record<string, string[]> }>('/api/v1/platform/bootstrap', { signal }),
  dashboard: (siteId?: number, signal?: AbortSignal) =>
    json<EnhancedDashboardData>(`/api/v1/dashboard${siteQuery(siteId)}`, { signal }, { revokeSiteOnForbidden: true }),
  sites: () => json<{ sites: Site[] }>('/api/v1/sites'),
  createSite: (input: Pick<Site, 'organisation' | 'name' | 'code' | 'industry' | 'timezone'>, siteId?: number) =>
    json<Site>(`/api/v1/sites${siteQuery(siteId)}`, jsonRequest('POST', input), { siteId }),
  siteDetail: (siteId: number, signal?: AbortSignal) => json<Site>(`/api/v1/sites/${siteId}`, { signal }, { siteId }),
  presets: (signal?: AbortSignal) => json<{ presets: PlatformPreset[] }>('/api/v1/platform/presets', { signal }),
  updateSite: (siteId: number, input: Partial<Site>) => json<Site>(`/api/v1/sites/${siteId}`, jsonRequest('PATCH', input), { siteId }),
  structures: (siteId: number, signal?: AbortSignal) => json<{ structures: Structure[] }>(`/api/v1/sites/${siteId}/structures`, { signal }, { siteId }),
  createStructure: (siteId: number, input: Pick<Structure, 'name' | 'structure_type' | 'description'>) =>
    json<Structure>(`/api/v1/sites/${siteId}/structures`, jsonRequest('POST', input), { siteId }),
  structureLevels: (structureId: number, siteId: number, signal?: AbortSignal) =>
    json<{ levels: Level[] }>(`/api/v1/structures/${structureId}/levels`, { signal }, { siteId }),
  createLevel: (structureId: number, siteId: number, input: Pick<Level, 'name' | 'sort_order' | 'description'>) =>
    json<Level>(`/api/v1/structures/${structureId}/levels`, jsonRequest('POST', input), { siteId }),
  zones: (siteId: number, signal?: AbortSignal) => json<{ zones: Zone[] }>(`/api/v1/sites/${siteId}/zones`, { signal }, { siteId }),
  createZone: (
    siteId: number,
    input: Pick<Zone, 'code' | 'name' | 'zone_type' | 'description' | 'is_restricted' | 'is_hazardous'> & {
      level?: number | null;
      active?: boolean;
      geometry?: Record<string, unknown>;
    },
  ) => json<Zone>(`/api/v1/sites/${siteId}/zones`, jsonRequest('POST', input), { siteId }),
  updateZone: (
    zoneId: number,
    input: Partial<Pick<Zone, 'code' | 'name' | 'zone_type' | 'description' | 'is_restricted' | 'is_hazardous' | 'level' | 'active' | 'geometry'>>,
    siteId: number,
  ) => json<Zone>(`/api/v1/zones/${zoneId}`, jsonRequest('PATCH', input), { siteId }),
  layout: (siteId: number) => json<FacilityLayout>(`/api/v1/sites/${siteId}/layout`, {}, { siteId }),
  updateLayout: (siteId: number, geometry: Record<string, unknown>, expectedVersion: number) =>
    json<FacilityLayout>(`/api/v1/sites/${siteId}/layout`, jsonRequest('PUT', { geometry, expected_version: expectedVersion }), { siteId }),
  personnel: (siteId?: number, q?: string, signal?: AbortSignal) => json<PersonnelRoster>(`/api/v1/personnel${siteQuery(siteId, { q })}`, { signal }),
  personnelDetail: (id: string, signal?: AbortSignal) => json<PersonDetail>(`/api/v1/entities/personnel/${encodeURIComponent(id)}`, { signal }),
  createPersonnel: (input: PersonnelFields & { site?: number }) => json<PersonnelItem>('/api/v1/personnel', jsonRequest('POST', input)),
  assets: (siteId?: number, q?: string) => json<AssetRegistry>(`/api/v1/assets${siteQuery(siteId, { q })}`),
  assetRegistry: (site: number, params: Record<string, string | number>, signal?: AbortSignal) =>
    json<AssetRegistry>(`/api/v1/assets${siteQuery(site, params)}`, { signal }),
  assetDetail: (id: string, signal?: AbortSignal) =>
    json<AssetDetail>(`/api/v1/entities/assets/${encodeURIComponent(id)}`, { signal }),
  assetImpact: (id: string, destination?: number, signal?: AbortSignal) =>
    json<AssetImpact>(`/api/v1/entities/assets/${encodeURIComponent(id)}${siteQuery(undefined,
      destination ? { preview_destination: destination } : { preview_archive: 1 })}`, { signal }),
  eligibleCustodians: (site: number, q: string, signal?: AbortSignal) =>
    json<{ personnel: Pick<PersonnelItem, 'id' | 'display_name' | 'identifier'>[] }>(
      `/api/v1/assets/eligible-custodians${siteQuery(site, { q })}`, { signal }),
  createAsset: (input: AssetFields & { site: number }) => json<AssetItem>('/api/v1/assets', jsonRequest('POST', input)),
  devices: (siteId?: number, status?: string, signal?: AbortSignal) => json<{ nodes: NodeItem[]; count: number }>(`/api/v1/nodes${siteQuery(siteId, { status })}`, { signal }),
  nodeHistory: (nodeId: string, limit: 50 | 100, siteId: number, signal?: AbortSignal) =>
    json<{ node_id: string; history: TelemetryItem[]; count: number }>(
      `/api/v1/nodes/${encodeURIComponent(nodeId)}/history?limit=${limit === 100 ? 100 : 50}`,
      { signal },
      { siteId },
    ),
  nodeCapabilities: async (
    nodeId: string,
    siteId: number,
    signal?: AbortSignal,
  ): Promise<{ site: number | null; capabilities: DeviceCapability[] }> => {
    const data = await json<{ node?: NodeItem; capabilities?: DeviceCapability[] }>(
      `/api/v1/nodes/${encodeURIComponent(nodeId)}`,
      { signal },
      { siteId },
    );
    // Intentionally discard `recent_measurements` because NodeDetailView spans all permitted sites.
    return {
      site: data.node?.site ?? null,
      capabilities: data.capabilities ?? [],
    };
  },
  systemSummary: (siteId: number, signal?: AbortSignal) =>
    json<SystemSummary>(`/api/v1/system/summary${siteQuery(siteId)}`, { signal }),
  environment: (siteId?: number, signal?: AbortSignal) => json<{ channels: EnvironmentChannel[]; readings: MeasurementReading[] }>(`/api/v1/environment/overview${siteQuery(siteId)}`, { signal }),
  readings: (
    siteId?: number,
    key?: string,
    params: { page?: number; page_size?: number } = {},
    signal?: AbortSignal,
  ) =>
    json<{
      readings: MeasurementReading[];
      total: number;
      page: number;
      page_size: number;
      total_pages: number;
    }>(
      `/api/v1/environment/readings${siteQuery(siteId, {
        key,
        page: params.page,
        page_size: params.page_size,
      })}`,
      { signal },
    ),
  twin: (siteId?: number) => json<TwinData>(`/api/v1/digital-twin${siteQuery(siteId)}`),
  alerts: (siteId?: number, status?: string, limit = 100, signal?: AbortSignal, severity?: AlertSeverity) =>
    json<{ alerts: AlertItem[]; count: number }>(`/api/v1/alerts${siteQuery(siteId, { status, severity, limit })}`, { signal }, { revokeSiteOnForbidden: true }),
  alertDetail: (siteId: number, alertId: number, signal?: AbortSignal) =>
    json<AlertItem>(`/api/v1/alerts/${alertId}${siteQuery(siteId)}`, { signal }),
  acknowledgeAlert: (id: number) => json<void>(`/api/v1/alerts/${id}/ack`, jsonRequest('POST')),
  assignAlert: (id: number, notes: string) => json<void>(`/api/v1/alerts/${id}/assign`, jsonRequest('POST', { notes })),
  resolveAlert: (id: number, notes: string) => json<void>(`/api/v1/alerts/${id}/resolve`, jsonRequest('POST', { notes })),
  audit: (siteId?: number, params: { limit?: number; offset?: number } = {}, signal?: AbortSignal) =>
    json<{ audit_log: AuditItem[]; count: number; total?: number; offset?: number; limit?: number }>(
      `/api/v1/audit${siteQuery(siteId, { limit: params.limit ?? 20, offset: params.offset ?? 0 })}`,
      { signal },
    ),
  search: (siteId: number | undefined, q: string) => json<{ results: SearchResult[] }>(`/api/v1/search${siteQuery(siteId, { q })}`),
  reports: (siteId?: number) => json<{ site: Site | null; summary: Record<string, number> }>(`/api/v1/reports/summary${siteQuery(siteId)}`),
  integrations: () => json<{ integrations: unknown[]; message: string }>('/api/v1/integrations'),
  memberships: (siteId?: number, signal?: AbortSignal) => json<{ memberships: SiteMembership[] }>(`/api/v1/access/memberships${siteQuery(siteId)}`, { signal }),
  assignMembership: (siteId: number | undefined, username: string, role: string) => json<SiteMembership>(`/api/v1/access/memberships${siteQuery(siteId)}`, jsonRequest('POST', { username, role })),

  // User Administration APIs
  users: (params: { site_id?: number; page?: number; page_size?: number; search?: string; role?: string; status?: string } = {}) =>
    json<AdminUserListResponse>(`/api/v1/users${siteQuery(params.site_id, {
      page: params.page,
      page_size: params.page_size,
      search: params.search,
      role: params.role,
      status: params.status,
    })}`),
  userDetail: (userId: number, siteId?: number) => json<AdminUserItem>(`/api/v1/users/${userId}${siteQuery(siteId)}`),
  createUser: (siteId: number, input: { username: string; email?: string; first_name?: string; last_name?: string; role: string }) =>
    json<{ id: number; message: string }>(`/api/v1/users${siteQuery(siteId)}`, jsonRequest('POST', input)),
  updateUser: (userId: number, input: Partial<AdminUserItem>, siteId?: number) =>
    json<AdminUserItem>(`/api/v1/users/${userId}${siteQuery(siteId)}`, jsonRequest('PATCH', input)),
  bulkUserAction: (action: 'activate' | 'suspend' | 'delete' | 'change_role', userIds: number[], siteId?: number, extra?: Record<string, unknown>) =>
    json<{ message: string; updated: number }>(`/api/v1/users/bulk${siteQuery(siteId)}`, jsonRequest('POST', { action, user_ids: userIds, ...extra })),
  resetUserPassword: (userId: number, password: string, siteId?: number) =>
    json<{ message: string }>(`/api/v1/users/${userId}/reset-password${siteQuery(siteId)}`, jsonRequest('POST', { password })),
};

export async function fetchNodes(statusFilter?: string): Promise<NodeItem[]> {
  let url = '/api/v1/nodes';
  if (statusFilter && statusFilter !== 'ALL') url += `?status=${encodeURIComponent(statusFilter)}`;
  const data = await (await request(url)).json();
  return data.nodes || [];
}

export async function fetchAlerts(statusFilter?: string, limit: number = 20): Promise<AlertItem[]> {
  let url = `/api/v1/alerts?limit=${limit}`;
  if (statusFilter) url += `&status=${encodeURIComponent(statusFilter)}`;
  const data = await (await request(url)).json();
  return data.alerts || [];
}

export async function fetchNodeHistory(nodeId: string, limit: number = 30): Promise<TelemetryItem[]> {
  const data = await (await request(`/api/v1/nodes/${encodeURIComponent(nodeId)}/history?limit=${limit}`)).json();
  return data.history || [];
}

export async function fetchAudit(limit: number = 20): Promise<AuditItem[]> {
  const data = await (await request(`/api/v1/audit?limit=${limit}`)).json();
  return data.audit_log || [];
}

export async function acknowledgeAlert(alertId: number, officerName: string): Promise<void> {
  await request(`/api/v1/alerts/${alertId}/ack/`, jsonRequest('POST', { officer_name: officerName }));
}

export async function resolveAlert(alertId: number, officerName: string, notes: string): Promise<void> {
  await request(`/api/v1/alerts/${alertId}/resolve/`, jsonRequest('POST', {
    officer_name: officerName,
    notes,
  }));
}
