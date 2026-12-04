// @vitest-environment jsdom
import React from 'react';
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';
import { ProcessingEvidence } from '../src/pages/infrastructure/ProcessingEvidence';
import type { ProcessingDiagnostics, ProcessingMetrics } from '../src/services/platformContracts';

afterEach(cleanup);
const site: ProcessingDiagnostics['site'] = { retained_logical_events: 0, retained_rejection_records: 0,
  rejection_reasons: { IDENTITY_CONFLICT: 0 }, retention_days: 7, shared_log_saturated: false,
  scope: 'SELECTED_SITE_RETAINED_RECORDS', automatic_replay: false };
const metrics: ProcessingMetrics = { version: 1, scope: 'SINCE_PROCESS_START', process_id: 'fixture',
  started_at: '2026-12-04T10:00:00Z', counts: { accepted: 1, duplicate: 2, rejected: 3, identity_conflict: 4, rejection_log_omitted: 5 },
  latencies: { HTTP_receipt_prepared: { count: 0, total_ms: 0, max_ms: 0 } } };

describe('bounded processing evidence', () => {
  it('keeps missing old-release fields unavailable rather than zero', () => {
    render(<ProcessingEvidence />);
    expect(screen.getByText('Processing evidence unavailable.')).toBeInTheDocument();
    expect(screen.getAllByText('Process counters unavailable for this account or not yet reported.')).toHaveLength(2);
  });
  it('preserves valid zero retained records and explains saturation without claiming lifetime totals', () => {
    render(<ProcessingEvidence data={{ site: { ...site, shared_log_saturated: true }, http_process: null }} />);
    expect(screen.getByText('Persisted logical events retained for this site').nextElementSibling).toHaveTextContent('0');
    expect(screen.getByRole('status')).toHaveTextContent('Additional rejections may be counted without stored evidence');
    expect(screen.getByText(/not lifetime totals/)).toBeInTheDocument();
  });
  it('shows scoped counters but no invented receipt duration when no samples exist', () => {
    render(<ProcessingEvidence data={{ site: { ...site, shared_log_saturated: null }, http_process: metrics }} />);
    expect(screen.getByText('Duplicate deliveries').nextElementSibling).toHaveTextContent('2');
    expect(screen.getByText('Maximum server receipt preparation time').nextElementSibling).toHaveTextContent('Unavailable');
    expect(screen.getByText(/does not measure network delivery/)).toBeInTheDocument();
    expect(screen.getByText(/Shared rejection-log capacity is unavailable/)).toBeInTheDocument();
  });
});
