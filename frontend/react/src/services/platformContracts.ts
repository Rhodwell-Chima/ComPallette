export type CommandState = 'QUEUED' | 'SENT' | 'GATEWAY_RECEIVED' | 'DEVICE_CONFIRMED' | 'REJECTED' | 'EXPIRED';
export interface GatewayRecord { id: number; node_id: string; site_id: number; active: boolean; credential_version: number; credentials_installed: boolean }
export interface DiscoveryRecord { id: number; gateway_id: number; hardware_id: string; sender_id: string; last_seen: string; version: number; provisionable?: boolean; payload?: Record<string, any> }
export interface CommandRecord {
  id: string;
  node_id: string;
  gateway_id: number;
  kind: 'PROVISION' | 'DIAGNOSTIC';
  state: CommandState;
  expires_at: string;
  created_at?: string;
  sent_at?: string | null;
  attempts?: number;
  payload?: Record<string, unknown>;
  result?: {
    kind?: string;
    command_id?: string;
    node_id?: string;
    state?: string;
    free_heap?: number;
  } & Record<string, unknown>;
  can_retry_provisioning?: boolean;
}
export type GatewayRequest = { site: number; operation_id: string } & (
  { action?: 'register'; node_id: string; hardware_id: string }
  | { action: 'rotate' | 'revoke'; gateway_id: number; expected_version: number }
);
export type CommandRequest = { gateway_id: number; operation_id: string } & (
  { kind: 'DIAGNOSTIC'; node_id: string; expected_version: number }
  | { kind: 'PROVISION'; retry_command_id: string }
);
export interface CommissionRequest {
  gateway_id: number;
  discovery_id: number;
  node_id: string;
  role: 'WEARABLE' | 'ANCHOR';
  zone_id?: number | null;
  device_key?: string;
  expected_version: number;
  operation_id: string;
}
export interface DiagnosticDevice { node_id: string; hardware_id: string | null; version: number; role: string }
export interface WorkerSnapshot {
  reported: boolean; fresh: boolean; last_loop_at: string | null; last_success_at: string | null;
  loop_age_ms: number | null; success_age_ms: number | null; connected: boolean | null;
  state: 'RUNNING' | 'RECONNECTING' | 'STOPPED' | null;
  error_code: string | null; process_id: string | null; scope: 'LAST_REPORTING_PROCESS';
  metrics?: ProcessingMetrics | null;
}
export interface ProcessingMetrics {
  version: 1; scope: 'SINCE_PROCESS_START'; process_id: string; started_at: string;
  counts: Partial<Record<'accepted' | 'duplicate' | 'rejected' | 'identity_conflict' | 'discovery' | 'receipt_enqueued' | 'rejection_log_omitted', number>>;
  latencies: Partial<Record<'MQTT_batch_oldest_to_receipt_enqueue' | 'HTTP_receipt_prepared' | 'ingestion_commit', { count: number; total_ms: number; max_ms: number }>>;
}
export interface ProcessingDiagnostics {
  site: { retained_logical_events: number; retained_rejection_records: number;
    rejection_reasons: Record<string, number>; retention_days: number;
    shared_log_saturated: boolean | null; scope: 'SELECTED_SITE_RETAINED_RECORDS'; automatic_replay: false };
  http_process: ProcessingMetrics | null;
}
export interface GatewaysResponse { gateways: GatewayRecord[]; discoveries: DiscoveryRecord[]; commands: CommandRecord[]; devices: DiagnosticDevice[];
  worker_health?: Partial<Record<'mqtt' | 'watchdog', WorkerSnapshot>>; processing_diagnostics?: ProcessingDiagnostics }
export interface GatewayMutationResult { gateway_id?: number; node_id?: string; credentials_installed?: boolean; status?: string; notice?: string }
export interface CommandMutationResult { command_id: string; state: CommandState }
