import { useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import type { ProcessingDiagnostics, ProcessingMetrics } from '../../services/platformContracts';

const count = (value: unknown) => typeof value === 'number' && Number.isSafeInteger(value) && value >= 0 ? value.toLocaleString() : 'Unavailable';
const stamp = (value: unknown) => typeof value === 'string' && Number.isFinite(Date.parse(value))
  ? <time dateTime={value}>{new Date(value).toLocaleString()}</time> : 'Unavailable';

export function ProcessingEvidence({
  data,
  mqtt,
  collapsible = false,
  defaultOpen = true,
}: {
  data?: ProcessingDiagnostics;
  mqtt?: ProcessingMetrics | null;
  collapsible?: boolean;
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  const site = data?.site?.scope === 'SELECTED_SITE_RETAINED_RECORDS' ? data.site : undefined;

  return (
    <section className="panel cp-panel infra-evidence" aria-labelledby="processing-evidence-heading">
      <div className="cp-panel-header">
        <div className="cp-panel-header-main">
          <div className="cp-panel-title-row">
            <h2 id="processing-evidence-heading">Processing evidence</h2>
          </div>
          <p className="cp-panel-subtitle">
            As of the last successful refresh. Stored rejection evidence is bounded and is not a replay queue.
          </p>
        </div>
        {collapsible && (
          <div className="cp-panel-actions">
            <button
              type="button"
              className="button secondary cp-btn-compact"
              aria-expanded={open}
              onClick={() => setOpen((current) => !current)}
            >
              {open ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
              {open ? 'Hide counters' : 'Show counters'}
            </button>
          </div>
        )}
      </div>

      {(!collapsible || open) && (
        <div className="cp-panel-body">
          {!site ? <p>Processing evidence unavailable.</p> : <>
            <dl className="infra-device-facts">
              <div><dt>Persisted logical events retained for this site</dt><dd>{count(site.retained_logical_events)}</dd></div>
              <div><dt>Retained rejection records for this site</dt><dd>{count(site.retained_rejection_records)}<small>Eligible for deletion after {count(site.retention_days)} days; cleanup can lag while the watchdog is unavailable.</small></dd></div>
              <div><dt>Retained identity-conflict records</dt><dd>{count(site.rejection_reasons?.IDENTITY_CONFLICT)}</dd></div>
            </dl>
            {site.shared_log_saturated && <p role="status">The shared rejection log is full. Additional rejections may be counted without stored evidence.</p>}
            {typeof site.shared_log_saturated !== 'boolean' && <p>Shared rejection-log capacity is unavailable. Retained records are not a complete count of rejected attempts.</p>}
          </>}
          <p className="muted cp-process-note">
            Process counters reset when their reporting process restarts. Installation-wide counters are available only to installation administrators; they are not lifetime totals.
          </p>
          {([{ name: 'This web process', metrics: data?.http_process, timing: 'HTTP_receipt_prepared' },
             { name: 'MQTT ingestion process', metrics: mqtt, timing: 'MQTT_batch_oldest_to_receipt_enqueue' }] as const).map(({ name, metrics, timing }) => {
            const valid = metrics?.version === 1 && metrics.scope === 'SINCE_PROCESS_START';
            const latency = valid ? metrics.latencies?.[timing] : undefined;
            return <div className="infra-evidence-group" key={name}>
              <h3>{name}</h3>
              {!valid ? <p>Process counters unavailable for this account or not yet reported.</p> : <dl className="infra-device-facts">
                <div><dt>Counter start</dt><dd>{stamp(metrics.started_at)}</dd></div>
                <div><dt>New logical events</dt><dd>{count(metrics.counts?.accepted)}</dd></div>
                <div><dt>Duplicate deliveries</dt><dd>{count(metrics.counts?.duplicate)}</dd></div>
                <div><dt>Rejected deliveries, excluding identity conflicts</dt><dd>{count(metrics.counts?.rejected)}</dd></div>
                <div><dt>Identity conflicts</dt><dd>{count(metrics.counts?.identity_conflict)}</dd></div>
                <div><dt>Rejection records omitted under pressure</dt><dd>{count(metrics.counts?.rejection_log_omitted)}</dd></div>
                <div><dt>Maximum server receipt preparation time</dt><dd>{latency && latency.count > 0 ? `${count(latency.max_ms)} ms` : 'Unavailable'}
                  <small>{name === 'MQTT ingestion process' ? 'Oldest batch callback to receipt enqueue; an upper bound for the batch.' : 'Request received to receipt preparation.'} This does not measure network delivery to the device.</small></dd></div>
              </dl>}
            </div>;
          })}
        </div>
      )}
    </section>
  );
}
