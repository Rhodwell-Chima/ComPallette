# Bounded-pilot database capacity and query measurement

The [F1 report](verification/pilot-f1-2026-12-05.json) records a software PASS on5December2026:269 PostgreSQL tests and all fifteen measured API calls below one second on the full thirty-day fixture. Measured live relation allocation is19.09GiB after four targeted indexes. This procedure is not an operational deletion policy or acceptance of the actual site disk allocation.

## Workload and method

One gateway serves ten wearables. Each wearable sends telemetry every five seconds and a heartbeat every thirty seconds. The measured infrastructure allowance is one gateway and one anchor sending thirty-second heartbeats. Each valid BME telemetry template has four environmental readings: temperature, humidity, pressure and gas resistance. Optional CO and additional infrastructure must be budgeted separately. No gas-resistance-to-CO conversion is assumed.

| Stored traffic | One day | Thirty days |
| --- | ---: | ---: |
| Wearable telemetry events | 172,800 | 5,184,000 |
| Wearable heartbeat events | 28,800 | 864,000 |
| Two infrastructure heartbeat streams | 5,760 | 172,800 |
| Total routine events | 207,360 | 6,220,800 |
| Four normalized readings per telemetry | 691,200 | 20,736,000 |

The fixture also creates one 120-event priority burst through real signed ingestion, including sixty alerts and sixty local acknowledgements. This burst is not an assumption of continuous maximum-rate safety events for thirty days. The 120-events-per-thirty-minutes outage envelope bounds queue acceptance, not the expected long-term incident rate. Continuous priority storms require a separately calculated storage and operator-workload budget.

`verify_pilot_capacity` refuses any connection except the exact opt-in disposable Goal F PostgreSQL database and requires the explicit installation UUID to match settings. Apply migrations separately. It refuses operational inventory and never resets a database. Source and enrollment paths are separate from operational mounts. Output files are exclusive, preserving earlier attempts.

The command first persists actual signed v3 templates through production ingestion. It then expands their row shapes in bounded node/day transactions to the full thirty-day volume. Expansion retains indexes and uniqueness; it skips FK triggers transaction-locally to avoid millions of fixture-only checks. Copied signed bodies do not authenticate expanded identities. Consequently, this measures database allocation and read behavior, not ingestion throughput, device authenticity or FK recovery. F2 proves restoration and relationships using a separate consistent signed fixture.

Heap, index and total relation sizes are reported separately. Total includes PostgreSQL auxiliary/TOAST allocation; do not add index bytes a second time. Empty-page granularity makes tiny-fixture per-row extrapolations unreliable, so use the large measured dataset. WAL, dump files, protected configuration backups, filesystem reserve, growth and database bloat require additional space beyond live relation sizes.

## Queries and acceptance

Exercise the actual incident list, device registry, current-status summary, bounded measurement history and device detail through authenticated Django API requests. Retain query counts and PostgreSQL `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` plans. The initial engineering target is three consecutive isolated calls per route within one second each. This is an in-process API target on the recorded host; it does not establish proxy, network, concurrent operator or browser latency.

Fix demonstrated repeated related-record queries with eager loading. Add only indexes supported by the measured plans, then repeat the same queries at the same volume. Preserve site authorization, observation-time semantics and global logical-event deduplication. Do not remove `IngestedEvent`, weaken its unique constraint or add partitioning to obtain a faster result.

The recorded intermediate plans showed a full telemetry scan/sort for the latest site reading, a large node-reading sort for device detail, and expensive stream-history counting. Migration0015 adds `telemetry_site_time_idx`, `reading_node_time_idx`, a covering `reading_stream_time_idx`, and partial `location_physical_event_idx`. A first measured node/site/time index could not satisfy ordering across permitted historical sites and was replaced with node/time; the failed comparison is retained. The history query also uses a correlated physical-observation existence check on event, node and immutable site. Valid ingestion data retains the same results; inconsistent imported device/site references are excluded along with simulated/missing observations. This avoids the intermediate event-table join and narrows a selected stream’s count to its own evidence. The device registry uses explicit related-record loading. These changes do not alter response fields or permission rules.

Migration0015 is non-atomic and creates/removes indexes concurrently on PostgreSQL, with a two-second session lock timeout restored afterward. The collected PostgreSQL SQL is retained with the measurement artifacts. It does not rewrite table data or replace event uniqueness. SQLite uses ordinary local index operations in explicitly opted-in development only; it is not capacity evidence.

Concurrent builds can leave an invalid index after interruption, and earlier indexes in this migration may already have completed. Before retrying a failed migration, an authorized maintenance operator must inspect all four named definitions and `pg_index.indisvalid`, preserve the failure log and reconcile partial progress. Do not blindly mark the migration applied or suppress an existing-name error. If rebuilding is required, remove only the reviewed named pilot indexes using concurrent removal outside a transaction, then rerun the migration. Never remove the event deduplication constraint. No such maintenance action has been executed on an installation.

The Docker fixture has a64 MiB shared-memory segment. A two-job parallel vacuum exceeded that limit and was preserved as a failed maintenance attempt. Ordinary serial `VACUUM ANALYZE` with `max_parallel_maintenance_workers=0` succeeded. Record visibility-map/maintenance state with performance results: an index-only scan can still fetch heap pages until vacuum marks them visible. This is a fixture limit, not evidence of a production maintenance capacity.

## Operating review and reproduction

Review measured disk use, backup size/duration and query behavior at seven days, or fifty percent of the site's allocated database capacity, whichever occurs first. A named operator must review growth before exceeding the measured inventory/channel/traffic envelope. There is no automatic operational-data deletion in this program.

Run only in the guarded disposable environment:

```text
python manage.py verify_pilot_capacity --expected-installation <fixture-UUID> --output /results/f1-initial.json
python manage.py verify_pilot_capacity --measure-existing --expected-installation <fixture-UUID> --output /results/f1-after.json
```

If the fixture process is interrupted, preserve its evidence. `--resume-fixture` checks complete committed node/day batches and skips them; it does not erase/recreate data. An inconsistent inventory is a failure for inspection. Never repoint the command at an installation database.

The measurement approach follows [Django's profile-first guidance](https://docs.djangoproject.com/en/6.0/topics/db/optimization/), [PostgreSQL 16 EXPLAIN guidance](https://www.postgresql.org/docs/16/using-explain.html), and [PostgreSQL size functions](https://www.postgresql.org/docs/16/functions-admin.html#FUNCTIONS-ADMIN-DBSIZE). Actual host configuration and evidence limits take precedence over generic performance expectations.
