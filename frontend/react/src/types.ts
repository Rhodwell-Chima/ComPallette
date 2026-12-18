export type NodeRole = 'WEARABLE' | 'ANCHOR' | 'GATEWAY';
export type NodeStatus = 'ONLINE' | 'STALE' | 'OFFLINE';
export type AlertSeverity = 'INFO' | 'WARNING' | 'CRITICAL';
export type AlertStatus = 'NEW' | 'ACKNOWLEDGED' | 'INVESTIGATING' | 'RESOLVED';
export type LocationEvidence = 'CURRENT' | 'CONFIRMED' | 'TRANSITIONING' | 'AMBIGUOUS' | 'LAST_KNOWN' | 'ESTIMATED' | 'UNKNOWN';

// Receipt timestamps keep their endpoint-specific types. These fields alone
// describe observation time; missing metadata never establishes current evidence.
export interface ObservationMetadata {
  captured_at_ms?: number | null;
  capture_uptime_ms?: number | null;
  clock_quality?: 'SIGNED_SYNC' | 'UNSYNCHRONIZED' | null;
  observation_age_ms?: number | null;
  time_quality?: 'TRUSTED' | 'UNSYNCHRONIZED' | 'INVALID_FUTURE' | 'LEGACY_UNKNOWN';
  authenticated?: boolean;
  is_current?: boolean;
}

export interface LocationProjection extends ObservationMetadata {
  location_captured_at_ms?: number | null;
  location_observation_age_ms?: number | null;
  location_is_current?: boolean;
}

export interface Organisation {
  id: number;
  name: string;
  slug: string;
  active: boolean;
}

export interface Site {
  id: number;
  organisation: number;
  organisation_name: string;
  name: string;
  code: string;
  industry: string;
  timezone: string;
  active: boolean;
}

export interface Structure {
  id: number;
  site: number;
  name: string;
  structure_type: string;
  description: string;
}

export interface Level {
  id: number;
  structure: number;
  name: string;
  sort_order: number;
  description: string;
}

export interface Zone {
  id: number;
  site: number;
  level: number | null;
  level_name?: string;
  code: string;
  name: string;
  zone_type: string;
  description: string;
  is_restricted: boolean;
  is_hazardous: boolean;
  geometry: Record<string, unknown>;
  active: boolean;
}

export interface FacilityLayout {
  site: number;
  version: number;
  geometry: Record<string, unknown>;
  updated_at: string;
}

export interface QueueDiagnostics {
  // Queue/recovery snapshots can include older-boot files; detections may repeat.
  priority_count: number;
  priority_bytes: number;
  priority_capacity: number;
  storage_full: boolean;
  storage_degraded: boolean;
  fs_total_bytes: number | null;
  fs_used_bytes: number | null;
  temporary_count: number;
  corrupt_count: number;
  foreign_count: number;
  // Volatile admission/loss counters scoped by FirmwareDiagnostics.boot_nonce.
  routine_coalesced: number;
  routine_discarded: number;
  routine_rejected: number;
  control_rejected: number;
  priority_rejected: number;
  routine_memory_rejected: number;
  routine_capacity_rejected: number;
  routine_invalid: number;
}

export interface FirmwareDiagnostics {
  scope: 'SINCE_BOOT';
  boot_nonce: string;
  reset_reason: number;
  sample_max_gap_ms: number;
  sample_missed: number;
  sample_late: number;
  event_overflows: number;
  snapshot_misses: number;
  sensor_stack_free: number;
  watchdog_registered: boolean;
  watchdog_error: number;
  watchdog_failures: number;
  persistence_degraded: boolean;
  received_at_ms?: number;
  queue?: QueueDiagnostics;
}

export interface NodeItem extends LocationProjection {
  communication_observed_at_ms?: number | null;
  telemetry_observed_at_ms?: number | null;
  battery_observed_at_ms?: number | null;
  communication_observation_age_ms?: number | null;
  telemetry_observation_age_ms?: number | null;
  battery_observation_age_ms?: number | null;
  telemetry_is_current?: boolean;
  battery_is_current?: boolean;
  node_id: string;
  archived?: boolean;
  hardware_id?: string;
  commissioned?: boolean;
  installation_zone?: number | null;
  role: NodeRole;
  current_zone: string;
  last_seen_ts: number;
  last_seq: number;
  battery_v: number | null;
  free_heap: number;
  status: NodeStatus;
  is_simulated: boolean;
  sensor_ok: boolean;
  latest_co: number | null;
  latest_temp: number | null;
  latest_hum: number | null;
  sensor_health?: Record<string, boolean> | null;
  diagnostics?: FirmwareDiagnostics | null;
  latest_pressure?: number | null;
  latest_gas_resistance?: number | null;
  organisation?: number | null;
  site?: number | null;
  site_name?: string;
  zone_ref?: number | null;
  zone_name?: string;
  location_evidence?: LocationEvidence;
  location_observed_at?: number;
  assigned_person?: string;
  assigned_asset?: string;
}

export interface DeviceDetail extends NodeItem {
  version: number;
  capabilities: string[];
  current_assignments: DeviceAssignmentRecord[];
  assignment_history: DeviceAssignmentRecord[];
  device_alerts: AlertItem[];
  measurements: MeasurementReading[];
  audit: AuditItem[];
  location_observations: (ObservationMetadata & {
    id: number;
    site_id: number;
    reported_zone: string;
    source: string;
    quality: string;
    received_at: number;
    captured_at?: number | null;
  })[];
}

export interface DeviceAssignmentRecord {
  id: number;
  node_id?: string;
  personnel_id?: number;
  asset_id?: number;
  started_at: string;
  ended_at?: string | null;
}

export interface DiscoveredDevice {
  id: number;
  gateway_id: number;
  hardware_id: string;
  sender_id: string;
  last_seen: string;
  version: number;
  payload?: Record<string, any>;
}

export interface TelemetryItem extends ObservationMetadata {
  id: number;
  node_id: string;
  seq: number;
  zone: string;
  co_ppm: number | null;
  temp_c: number | null;
  humidity_pct: number | null;
  fall_detected: boolean;
  battery_v: number | null;
  is_simulated: boolean;
  sensor_ok: boolean;
  uptime_ms: number;
  received_at: number;
}

export interface AlertItem extends ObservationMetadata {
  id: number;
  node_id: string;
  zone: string;
  severity: AlertSeverity;
  alert_code: string;
  details: string;
  trigger_value: number;
  status: AlertStatus;
  seq: number;
  created_at: number;
  acknowledged_at?: number | null;
  acknowledged_by?: string;
  resolved_at?: number | null;
  resolved_by?: string;
  resolution_notes?: string;
  assigned_to?: number | null;
  assigned_to_username?: string;
  assigned_at?: number | null;
  investigation_notes?: string;
}

export interface AuditItem {
  id: number;
  timestamp: number;
  actor: string;
  action: string;
  details: string;
  site?: number | null;
}

export interface SystemSummary {
  total_nodes_tracked: number;
  online_miners: number;
  stale_nodes: number;
  offline_nodes: number;
  active_unacknowledged_alerts: number;
  critical_emergencies: number;
  acknowledged_in_progress: number;
  miners_in_gas_warning: number;
  miners_in_gas_critical: number;
  last_packet_received_ms: number;
}

export interface ProvisioningRequest {
  chip_id: string;
  chip_mac: string;
  mesh_node_id: number;
  fw_version: string;
  battery_v: number;
  mq_healthy: boolean;
  mpu_healthy: boolean;
  status: 'PENDING' | 'ASSIGNED' | 'CONFIRMED';
  assigned_id: string;
  assigned_role: string;
  assigned_zone: string;
  created_at: string;
}

export interface PersonnelItem extends LocationProjection {
  id: number;
  organisation: number;
  site: number | null;
  identifier: string;
  display_name: string;
  operational_role?: string | null;
  operational_role_label?: string | null;
  team: string;
  employment_status: string;
  assigned_node: string | null;
  node_id?: string;
  current_zone?: string | null;
  location_evidence?: LocationEvidence;
  location_observed_at?: number | null;
  node_status?: NodeStatus;
  archived?: boolean;
}

export type PersonnelOption = { value: string; label: string };
export interface PersonnelOptions {
  operational_roles?: PersonnelOption[];
  employment_statuses?: PersonnelOption[];
}

export type PersonnelFields = Pick<PersonnelItem, 'identifier' | 'display_name' | 'team' | 'employment_status' | 'operational_role'>;
export interface PersonnelRoster extends PersonnelOptions {
  personnel: PersonnelItem[];
  count: number;
  site_total?: number;
}

export interface PersonDetail extends PersonnelItem, PersonnelOptions {
  version: number;
  capabilities?: string[];
  user_id?: number | null;
  current_assignments?: PersonAssignment[];
  assignment_history?: PersonAssignment[];
  current_custody?: { id: number; asset_id: number }[];
  custody_history?: { id: number; asset_id: number; asset_name?: string | null; asset_identifier?: string | null; started_at: string; ended_at: string | null }[];
  location_observations?: (ObservationMetadata & { id: number; node_id: string; reported_zone: string; source: string; quality: string; captured_at: string | null; received_at: string; simulated?: boolean })[];
  device_alerts?: AlertItem[];
  measurements?: MeasurementReading[];
  audit?: AuditItem[];
}

export interface PersonAssignment {
  id: number;
  node_id: string;
  site_id?: number;
  started_at: string;
  ended_at: string | null;
  reason?: string;
  end_reason?: string;
}

export interface AssetItem extends LocationProjection {
  id: number;
  organisation: number;
  site: number | null;
  identifier: string;
  name: string;
  asset_type: string;
  operational_status: string;
  assigned_node: string | null;
  node_id?: string | null;
  current_zone?: string | null;
  location_evidence?: LocationEvidence;
  location_observed_at?: number | null;
  node_status?: NodeStatus | null;
  archived?: boolean;
  tracker_started_at?: string | null;
  custodian?: { id: number; name: string; identifier: string; started_at: string } | null;
}

export type AssetFields = Pick<AssetItem, 'name' | 'identifier' | 'asset_type' | 'operational_status'>;

export interface AssetRegistry {
  assets: AssetItem[];
  count: number;
  page?: number;
  page_size?: number;
  site_total?: number;
  classifications?: string[];
  statuses?: string[];
}

export interface AssetRelationship {
  id: number;
  node_id?: string;
  personnel_id?: number | null;
  person_name?: string | null;
  person_identifier?: string | null;
  started_at: string;
  ended_at: string | null;
  reason?: string;
  end_reason?: string;
  started_actor?: string;
  ended_actor?: string;
}

export interface AssetImpact {
  version: number;
  assignment_ids: number[];
  custody_ids: number[];
  trackers: Pick<AssetRelationship, 'id' | 'node_id'>[];
  custodians: Pick<AssetRelationship, 'id' | 'personnel_id' | 'person_name' | 'person_identifier'>[];
}

export interface AssetDetail extends AssetItem {
  version: number;
  capabilities?: string[];
  current_assignments?: AssetRelationship[];
  current_custody?: AssetRelationship[];
  assignment_history?: AssetRelationship[];
  custody_history?: AssetRelationship[];
  transfer_destinations?: { id: number; name: string }[];
  transfer_history?: { id: number; source_name: string; destination_name: string; created_at: string; reason: string; actor_name?: string }[];
  location_observations?: PersonDetail['location_observations'];
  measurements?: MeasurementReading[];
  device_alerts?: AlertItem[];
  audit?: AuditItem[];
}

export interface DeviceCapability {
  id: number;
  node: string;
  measurement_key: string;
  display_name: string;
  unit: string;
  warning_threshold: number | null;
  critical_threshold: number | null;
  active: boolean;
}

export interface MeasurementReading extends ObservationMetadata {
  id: number;
  node: string;
  node_id: string;
  capability: number | null;
  measurement_key: string;
  value: number;
  unit: string;
  source_seq: number;
  received_at: number;
  zone: string;
  quality?: { valid: boolean | null; warming: boolean | null; gas_valid: boolean | null } | null;
}

export interface DashboardData {
  site: Site | null;
  metrics: {
    online_personnel: number;
    tracked_assets: number;
    active_alerts: number;
    critical_alerts: number;
    online_devices: number;
    stale_or_offline_devices: number;
  };
  alerts: AlertItem[];
  environment: MeasurementReading[];
  activity: AuditItem[];
}

export interface EnvironmentChannel extends ObservationMetadata {
  key: string;
  measurement_key?: string;
  display_name: string;
  unit: string;
  latest_value: number | null;
  latest_at: number;
  node_id: string;
  zone: string;
  sensor_ok: boolean;
}

export interface TwinEntity extends LocationProjection {
  id: string;
  kind: 'personnel' | 'asset' | 'device';
  label: string;
  node_id: string;
  zone_id: number | null;
  zone_code: string;
  status: NodeStatus;
  evidence: LocationEvidence;
  observed_at: number;
  role: NodeRole;
}

export interface TwinData {
  site: Site | null;
  layout: FacilityLayout | null;
  zones: Zone[];
  entities: TwinEntity[];
  topology: unknown[];
  topology_status?: string;
}

export interface SearchResult {
  kind: 'device' | 'personnel' | 'asset' | 'zone';
  id: string | number;
  label: string;
  route: string;
}

export interface SiteMembership {
  id: number;
  user: number;
  username: string;
  organisation: number;
  organisation_name: string;
  site: number | null;
  site_name?: string;
  role: string;
  active: boolean;
}

export interface PlatformPreset {
  id: string;
  label: string;
  terminology: Record<string, string>;
  suggested_measurements: string[];
  notice?: string;
}


// =========================================================================
// OPERATIONAL ADMIN DASHBOARD & USER MANAGEMENT EXTENSIONS
// =========================================================================

export interface MetricTrend {
  value: number;
  previous_value: number;
  delta_percent: number; // e.g. +4.2 or -1.5
  direction: 'up' | 'down' | 'flat';
  sparkline: number[]; // mini series data
}

export interface ChartTimeSeriesPoint {
  timestamp: number;
  label?: string;
  environmental_index?: number;
  gas_ppm: number | null;
  dust_ugm3: number | null;
  active_alerts: number | null;
}

export interface ChartSeverityBreakdown {
  label: string;
  count: number;
  color: string;
}

export interface ChartZoneOccupancy {
  zone: string;
  personnel_count: number;
  asset_count: number;
}

export interface SystemNotification {
  id: string;
  severity: 'WARNING' | 'CRITICAL' | 'INFO';
  title: string;
  message: string;
  timestamp: number;
  action_required: boolean;
  action_label?: string;
  action_route?: string;
  snoozed_until?: number | null;
}

export interface EnhancedDashboardData extends DashboardData {
  snapshot_at?: number;
  history_window?: { start_at: number; end_at: number; bucket_ms: number };
  aggregation?: string;
  trends?: {
    active_alerts: MetricTrend;
    critical_alerts: MetricTrend;
    online_personnel: MetricTrend;
    tracked_assets: MetricTrend;
    online_devices: MetricTrend;
    telemetry_rate: MetricTrend;
  };
  charts?: {
    primary_timeline: ChartTimeSeriesPoint[];
    severity_breakdown: ChartSeverityBreakdown[];
    zone_occupancy: ChartZoneOccupancy[];
  };
  system_notifications?: SystemNotification[];
}

export type UserStatus = 'ACTIVE' | 'PENDING' | 'SUSPENDED' | 'INVITED';

export interface AdminUserItem {
  id: number;
  username: string;
  email: string;
  first_name: string;
  last_name: string;
  full_name: string;
  role: string;
  status: UserStatus;
  last_active: number | null;
  site_id: number | null;
  site_name?: string;
  organisation_name: string;
  assigned_node_id?: string | null;
  assigned_personnel_id?: string | null;
  capabilities: string[];
}

export interface AdminUserListResponse {
  users: AdminUserItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}
