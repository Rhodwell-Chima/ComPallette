# Environmental Monitoring handoff

## Baseline and implementation

The authenticated `/environment` route used the shell’s selected site, a paginated stream catalogue and a server-paginated history table. Its SVG connected values by their row index on the current table page, and the heading implied confirmed trends and thresholds. The original route was rendered from the committed page and stylesheet at 320, 768 and 1440 CSS pixels on the same isolated fixture used for the new page.

The workspace uses `PlatformContext` for site and timezone, `OperatorDataSession` for query ownership, `platformApi` for session credentials and cancellation, and the shared shell, theme, status, error, and pagination components. The URL carries the selected site, recorded zone, stream and pagination. The shell retains site selection. An authorized link for a different site offers a deliberate switch. An unknown or unauthorized link falls back to the selected site without echoing its supplied scope. The active stream links to the established Devices detail route by node primary key.

The snapshot organizes latest per-stream records by their stored zone code. Source counts are distinct node IDs in the returned snapshot. The bounded preview uses exactly one request for page 1 with up to 100 records. The default paginated table requests 25 rows independently and shares the preview cache for page 1 at size 100. Plot coordinates use receipt time and native units. Points stay separate because the expected sample interval and gap policy are unavailable. The table preserves its server order, suppresses repeated record IDs within a page, and retains previous rows only while paging through the same stream. The page uses deliberate refresh for history so browser focus and reconnection do not reorder rows during inspection.

The operator triage update puts the selected stream value, freshness at refresh, capture, server receipt, and recorded sample quality together. The stream list leads into its selected history, following the [ThingsBoard monitoring walkthrough](https://thingsboard.io/use-cases/environment-monitoring/). The existing discrete-point preview follows the [Grafana time series pattern](https://grafana.com/docs/grafana/latest/visualizations/panels-visualizations/visualizations/time-series/) and excludes explicitly invalid samples.

The lockfile resolves React 18.3.1, TypeScript 5.9.3 within the manifest’s `^5.6.3` range, Vite 5.4.21, Tailwind 4.3.5, React Router 6.30.6, TanStack Query 5.106.1 and Framer Motion 11.0.0. The workspace uses native controls and no custom telemetry animations.

## Repository-verified contracts

References point to Django under [backend/django](../../../../backend/django). Both environmental views use the shared operator session authentication and `IsAuthenticated` in [settings.py](../../../../backend/django/compallette/settings.py). `resolve_site` restricts the lookup to active permitted sites and organizations before filtering readings. An explicit inaccessible or missing site yields 404. The app always sends a numeric `site_id`. The endpoints omit readings without a linked non-simulated location observation.

| Request | Source and semantics | Frontend behavior |
| --- | --- | --- |
| GET `/api/v1/environment/overview?site_id=N` | [`EnvironmentOverviewView`](../../../../backend/django/mining_api/views.py) returns `{channels, readings}` per node and measurement key. The newest trusted capture takes precedence, with source sequence and record ID as tie-breakers. `latest_at` is receipt time. `latest_value` is null when Django cannot confirm a current observation. `sensor_ok` describes the node independently of the reading. | Groups streams by recorded zone and labels freshness at last refresh. Reads quality from the returned sample only when node, measurement key, unit, receipt, and capture identify one matching row. Transient failures retain the previous snapshot with a warning. An access error hides site readings. |
| GET `/api/v1/environment/readings?site_id=N&key=node:metric&page=P&page_size=S` | [`EnvironmentReadingsView`](../../../../backend/django/mining_api/views.py) and [`MeasurementReadingSerializer`](../../../../backend/django/mining_api/serializers.py). Page defaults to 1, size defaults to 25 and clamps to 5–100. Invalid numeric input resets both. The response is `{readings,total,page,page_size,total_pages}`. Rows carry receipt, capture provenance, and nullable validity metadata. Ordering is descending receipt time, with no stable tie-breaker or read snapshot. | Separate retryable history and preview. Ignores obsolete requests on scope change and returns out-of-range pages to the final valid page. Shows zero values, separate capture and receipt columns, and per-sample validity. Plots compatible finite values with usable receipt times and excludes samples explicitly marked invalid. A future-dated receipt label is relative to the client clock. |
| GET `/api/v1/platform/bootstrap` and `/api/v1/auth/session` | Shared session and authorized site catalogue, including `SiteSerializer.timezone` and site capabilities. | Uses the existing caches and logs out through the shell’s authenticated data session. Time labels fall back to UTC for an absent or unrecognized timezone. |
| GET `/api/v1/entities/devices/{node_id}` | [`EntityDetailView`](../../../../backend/django/mining_api/platform_views.py) finds the node by primary key within permitted sites. | Existing Devices detail handles current device diagnostics and authorization. Requests run when the operator follows the link. |

The readings are produced by [`SensorHAL.cpp`](../../../../ComPallete/SensorHAL.cpp) and [`Protocol.cpp`](../../../../ComPallete/Protocol.cpp), then persisted by [`ingestion.py`](../../../../backend/django/mining_api/ingestion.py). The [measurement model](../../../../backend/django/mining_api/models.py) enforces uniqueness on node, measurement key and source sequence. The API’s row ID is the client identity. The ingester attaches a resolved zone or the supplied code and stamps server receipt after delivery. A delayed packet can therefore have a recent receipt time and an older capture. The UI shows capture time only with trusted evidence. The UI applies the gas sensor's warming flag to gas resistance records.

## Metric dictionary

All rows display individual readings in their persisted units. The preview uses the selected stream and its native unit. The environmental API supplies capture freshness and per-sample validity where known. Threshold provenance and expected reporting cadence are unavailable.

| Measurement | Source and unit | Interpretation |
| --- | --- | --- |
| `temperature_c` | Environmental sensor, including BME688, °C | Reported air temperature |
| `humidity_pct` | Environmental sensor, including BME688, %RH | Reported relative humidity |
| `pressure_pa` | Environmental sensor, including BME688, Pa | Reported barometric pressure |
| `gas_resistance_ohm` | BME688 gas sensing element, Ω | Resistance signal |
| `co_ppm` | Optional `co` wire field, ppm | Reported carbon monoxide channel. Method and calibration metadata are absent. Firmware emits CO only when `has_co` is set. |

## Remaining contract work

| Capability | Smallest contract change |
| --- | --- |
| Exact time ranges, same-unit comparisons, aggregate trends and stable pagination | Add documented UTC start and exclusive end bounds, a stable receipt-time/ID order, and a cursor or snapshot token. Add bounded server buckets with sample counts and extrema where aggregation is useful. |
| Coverage and trustworthy sample gaps | Expose expected active streams, eligibility and cadence by site and interval. |
| Managed zones and Digital Twin correspondence | Return the recorded zone ID and observation-level attribution evidence. The authorized Sites & Zones catalogue and Twin use managed zone IDs and geometry. The environment response has a stored text code, which can originate from the wire, and no verified mapping. |
| Incidents and thresholds | Expose a scoped incident classifier and stable relation to the affected stream, with lifecycle times and authoritative counts. `AlertListView` accepts status and severity and returns a limited list. The readings contract supplies no versioned threshold, effective dates or evaluation logic. The existing Alerts workflow owns the lifecycle. |
| Authorized export | Add a site-scoped export contract with role enforcement and reproducible range, timezone, units, quality and completeness metadata. |

Dashboard summaries, node history and ingest routes have different sample or scope semantics and are excluded from the environmental query flow.

## Verification

- `npm run build` passed with the existing large-bundle warning. `npm run test` passed all 46 tests. Both ran from `frontend/react`.
- `npx playwright test tests/environment/environment.spec.ts --project=chromium` passed all eight tests using installed Chrome and `tests/vite.fixture.config.ts`. The local test configuration started the existing fixture in-process on an alternate port after the default Windows fixture process held port 3111. The committed Playwright config remains the normal entry point.
- `npm run test:navigation -- --project=chromium` passed all 35 tests and `npm run test:dashboard -- --project=chromium` passed all eight on the isolated rerun. The first Dashboard run measured a 67-pixel overflow at 320 pixels while the fixture was hot-reloading. The case passed against the original page and stylesheet and in the full updated rerun.
- Fixture browser checks covered URL history, validated zone and site selection, access revocation, cancelled requests with a late response, offline cached history, missing and zero values, invalid and future-dated receipt times, bounded samples, served pagination and keyboard focus on the chart’s table alternative. Screenshots and reflow checks covered 320 px light, 768 px dark and 1440 px light.
- Representative fixture request counts were one overview and two readings requests on first investigation, one additional request per new history page, and zero additional readings requests when showing the loaded 100-row preview in the table.
- Live devices, production permissions, screen readers, zoom, Firefox and WebKit were outside this verification. Django tests require the project’s Daphne and Channels dependencies, which were unavailable on the host. Browser fixtures verify client-side behavior. Django filtering and metric provenance were inspected in source.
