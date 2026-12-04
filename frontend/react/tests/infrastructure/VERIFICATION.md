# Infrastructure and Devices handoff

## Behavior and data contracts

- `/infrastructure` and `/devices` share one foreground-polled, abortable registry query to `GET /api/v1/nodes?site_id=N`. Django returns the complete authorized site list. The UI applies the same reporting classifier to overview counts and registry filters before paginating. Django’s legacy `status=OFFLINE` filter includes stale devices. The frontend matches the persisted status exactly and handles the zero receipt timestamp separately.
- The default registry scope excludes archived records and records with a valid simulated report. A record that has never reported stays in the active registry unless it is archived. Valid report times are server receipt times, displayed in the selected site’s timezone. Stored battery voltage and sensor flag appear on device detail. The API supplies no time for the sensor flag.
- `/devices/:id` reads the existing `GET /api/v1/entities/devices/{node_id}` payload. Django authorizes against all permitted sites. The UI checks the returned site against the shell’s selected site before rendering evidence or actions. The installed zone uses the configured zone ID and the existing site zone catalogue. Recorded location retains its evidence label.
- Commissioning uses `GET /api/v1/gateways?site=N` for eligible hardware and `POST /api/v1/commands` for provisioning. The gateway GET uses Django’s `site` parameter. Provisioning includes discovery version and operation UUID. An unconfirmed retry sends the identical request, a stale discovery conflict requires reselection, and the result shows the returned command state and ID.

## Backend proposals

| Priority | Proposal | Purpose |
| --- | --- | --- |
| 1 | Add an opt-in site-scoped registry projection with server-side search, exact status filters, stable pagination, and status counts. Retain the current filter aliases for legacy callers. | Bound payload size and keep fleet summaries accurate as the registry grows. |
| 2 | Support a server-enforced site constraint on device detail. Expose last accepted receipt, heartbeat and telemetry times where available, and the stored sensor flag timestamp. | Distinguish site scope, transport reporting, and telemetry quality. |
| 3 | Provide read-only gateway health and validated mesh-link observations with endpoints and timestamps. | Establish evidence for gateway status and topology. |

## Verification coverage

- The production build passed with the existing Vite chunk-size warning. Vitest passed all 49 unit tests. The combined Chrome Playwright run passed 61 tests across Infrastructure, Navigation, Dashboard, and Environmental Monitoring. It used the repository fixture server and an in-process launcher on an alternate local port.
- Baseline screenshots cover the original Devices list with representative isolated records at 320, 768, and 1440 CSS pixels. The updated browser tests capture overview, registry, and detail at those widths across light and dark themes.
- Browser coverage includes the complete count → filtered list → device → return flow, restored focus and filters, roles, long device IDs, page clamping, archive and simulation filters, site mismatch, denied detail, failed refresh, cancellation with a late response, and queued commissioning followed by command history.
- The commissioning and gateway unit suites exercise explicit discovery selection, stale version recovery, identical operation retries, optional device key handling, and command state feedback.
- Browser checks use isolated fixture data and installed Chrome. Live devices, production permissions, screen readers, Firefox, and WebKit were outside this verification.
