# Bounded-pilot implementation register

This is the implementation and evidence index for the 30 November 2026 bounded-pilot program. A software result is not a hardware acceptance result. No deployment, operational flashing, credential rotation, database reset, queue deletion, or cutover is authorized by this register.

## Operating envelope and release gates

- At most ten wearables per gateway; five-second telemetry and 30-second heartbeat targets.
- Fifty-Hz motion sampling; local SOS within 200 ms of a valid debounced press and man-down indication within 100 ms of detector confirmation.
- Thirty-minute safety-event retention target, bounded to 120 priority events per gateway and 12 per wearable, with a maximum 2,048-byte complete wire frame. Routine loss is allowed only when explicitly counted.
- Priority capacity and 128 KiB filesystem reserve require measurement on each physical board. They are targets, not demonstrated capacity.
- Foreground incident polling remains five seconds. Current-location evidence uses trustworthy capture age and qualified fresh anchor evidence, independently of receipt age.
- Software-ready requires current tests, reproducible builds, isolated integration, and a demonstrated restore. Bench-ready additionally requires timing, flash/power-loss, radio-delivery and battery evidence. Pilot-ready additionally requires site acceptance and an authorized operating procedure.
- No Redis, Celery, operator WebSockets, partitioning, new reports/mustering/integrations, OTA, or additional production backend is introduced by this program.

## Baseline contracts (observed before implementation)

| Boundary | Baseline contract | Required evolution / invariant |
| --- | --- | --- |
| Operational envelopes | Firmware emits wire v2; Django validates v1/v2; installation UUID required. TELEMETRY, HEARTBEAT, ALERT and LOCAL_ACK are operational types. | Signed v3 is a coordinated future change. Do not enable one side alone. |
| Device identity | Registered node ID, hardware ID, role, site and installation are distinct. | Signed hardware must bind to registered sender/site. |
| Sequences | NVS reserves blocks of 256, capped at signed 31-bit range; ordinary boots skip unused reserved values. | Preserve this mechanism and fail explicitly on allocation failure. |
| Deduplication | Database uniqueness is `(node, event_type, sequence)`. | Do not add gateway or boot nonce to logical uniqueness. Add body-digest conflict checks in C3. |
| Control trust | Exact UTF-8 `signed_body` plus HMAC-SHA256; boot-bound commands/time challenges use local per-device keys. | Existing control authentication does not establish operational-event authentication. |
| Clock | Signed local synchronization; validity is 90 seconds. TLS bootstrap uses configured on-site time. | Keep expiry checks fail-closed. Offline local alarms do not require wall-clock validity. |
| MQTT | TLS on 8883; gateway-specific credentials and ACL prefix `compallette/v1/gateways/<id>/`; events/results/receipts/commands; QoS 1, non-retained. | Broker delivery is not database persistence. |
| Receipt | Worker publishes after batch commit; duplicates return persistence receipts. | Device-verifiable signed event/digest receipts are still to be implemented. |
| Transport recovery | URL explicitly selects MQTT or HTTP recovery; shared Django ingestion. | Preserve one authoritative validator/persistence path. |
| Measurements | Temperature °C, humidity %RH, pressure Pa, resistance ohms; optional MQ-7 CO ppm. | No resistance-to-CO conversion; missing channels must not become nominal/zero measurements. |
| Local alarms | SOS/fall latch; physical two-second hold clears only captured alarm generations. | Physical acknowledgement and operator incident resolution remain separate. |
| Time provenance | Current normalized readings largely use server receipt time. | Capture time, clock quality, replay-safe projection and per-channel quality are pending C4. |
| Operator security | Session+CSRF, server-enforced site capabilities, audited operations and idempotent operation UUIDs. | Preserve permissions and uncertain-response retries. |
| Commissioning | Protected local bundles, correlated signed commands, device confirmation; legacy assign returns 410. | Never infer device execution from a gateway receipt. |
| Installation changes | Separate clean DB after verified backup/restore; old DB and queue archives retained. | Never silently import or erase old-installation traffic. |

## Evidence and task ledger

Machine-readable baseline: [pilot-baseline-2026-11-30.json](verification/pilot-baseline-2026-11-30.json).

B1 report: [pilot-b1-2026-11-30.json](verification/pilot-b1-2026-11-30.json). Current portable firmware checks require g++, gcc, OpenSSL development headers/libcrypto and real ArduinoJson headers: `python tools/run_native_tests.py --arduinojson-include /path/to/ArduinoJson/src`. The runner also discovers installed ArduinoJson paths; missing headers produce a prerequisite error, never a skipped command-handler test. The runtime suite links the production scheduler to deterministic HAL/RTOS substitutes; it does not measure actual I2C timing or preemption.

The baseline source is `9c7f93eaca3c869927417b80a13f4b5613d03a9f` plus the frontend working-tree changes listed in that artifact. Historical browser reports under `frontend/react/tests/` and MQTT artifacts under `docs/verification/` apply to their recorded sources/environments only.

| Task | State | Evidence / next condition |
| --- | --- | --- |
| A1 | PASS | Frontend 49 tests/build PASS; isolated PostgreSQL 91 tests PASS; three native C++ suites PASS; all three baseline board compiles PASS. |
| A2 | PASS | Relevant current frontend and PostgreSQL suites pass; no baseline code correction was needed. |
| A3 | PASS | Contract register and evidence index established; README claims narrowed. |
| B1 | Software PASS; physical NOT RUN | Six native suites including actual HAL/runtime with fixture ports; all three modified board compiles PASS. Physical timing/latency remains mandatory before release. |
| B2 | Software PASS; physical NOT RUN | [B2 report](verification/pilot-b2-2026-11-30.json): Bosch 4.4.8 pinned at 80ea120; seven native suites and all three board builds PASS. Reference-instrument comparison remains open. |
| B3 | Software PASS; physical NOT RUN | [B3 report](verification/pilot-b3-2026-11-30.json): 97 PostgreSQL tests, 50 frontend tests/build, seven native suites and three board builds PASS. All board source hashes match final B3 sources. |
| B4 | Software PASS; physical NOT RUN | [B4 report](verification/pilot-b4-2026-11-30.json): eight native suites, 98 PostgreSQL tests and three stable-source board builds PASS. Latch persistence is not delivery-queue durability. |
| B5 | Software PASS; physical NOT RUN | [B5 report](verification/pilot-b5-2026-11-30.json): nine native suites, 101 PostgreSQL tests, 51 frontend tests/build and three stable-source board builds PASS. Deliberate physical watchdog reset remains open. |
| C1 | PASS (contract/source review) | [Security contract](pilot-security-contract.md), [C1 report](verification/pilot-c1-2026-11-30.json). Existing reservation and uniqueness retained; no operational-security success claimed. |
| C2 | Software PASS; physical NOT RUN | [C2 report](verification/pilot-c2-2026-11-30.json): 114 PostgreSQL tests, ten native suites and three stable-source board builds PASS. Focused parallel review found no material C2 blockers. |
| C3 | Software PASS; physical NOT RUN | [C3 report](verification/pilot-c3-2026-11-30.json): 127 PostgreSQL tests, 11 native suites and three stable-source board builds PASS. Receipt forwarding/durable deletion remain D. |
| C4 | Software PASS; physical NOT RUN | [C4 report](verification/pilot-c4-2026-11-30.json): 148 PostgreSQL tests, 65 frontend tests/build, 12 native suites and three stable-source board builds PASS. Frozen capture provenance, independent communication/sensor/battery/location freshness, and historical replay presentation. |
| D1 | Software PASS; capacity release gate BLOCKED | [D1 report](verification/pilot-d1-2026-12-01.json): 14 native suites (26 policy + five real-SHA integration groups), three stable-source board builds PASS. Actual LittleFS allocation/power loss NOT RUN. Existing Feather profile has ffat without requested spiffs label. No conversion or partition change. |
| D2 | Software PASS; physical NOT RUN | [D2 report](verification/pilot-d2-2026-12-01.json): 158 PostgreSQL tests,72 frontend tests/build,15 native suites and stable ESP32 production build PASS. Routine RAM and boot-scoped queue diagnostics implemented. |
| D3 | Software PASS; physical NOT RUN | [D3 report](verification/pilot-d3-2026-12-03.json):16 native suites and stable ESP32 integration build PASS; originating queue/retry/receipt deletion implemented. Full ESP32 receipt execution/radio/flash remain open. |
| D4 | Software PASS; physical NOT RUN | [D4 report](verification/pilot-d4-2026-12-03.json):17 native suites and three stable-source profile builds PASS; exact owned inflight and signed-proof forwarding integrated. |
| D5 | Isolated software PASS; physical NOT RUN | [D5 report](verification/pilot-d5-2026-12-03.json): 167 PostgreSQL tests PASS; one shared inflight slot, ten-alert p95 0.98s and 120-event host backlog clearance 15.97s; 232 events/70 NEW incidents reconciled. Physical thirty-minute outage and browser latency remain open. |
| E1 | Software PASS; physical NOT RUN | [E1 report](verification/pilot-e1-2026-12-04.json): 39 enrollment/contract tests,18 native suites and three stable firmware profiles PASS. Existing invalid keys are protected; real credential rotation remains an authorized maintenance operation. |
| E2 | Software PASS; deployment NOT RUN | [E2 report](verification/pilot-e2-2026-12-04.json):181 PostgreSQL tests,10 settings tests,both image builds and14 real TLS proxy checks PASS; check --deploy retains deferred HSTS warning W004. |
| E3 | Software PASS; deployment NOT RUN | [E3 report](verification/pilot-e3-2026-12-04.json):14 focused and195 full PostgreSQL tests PASS; API/admin share account cooldown and explicit audited superuser reset. |
| E4 | Software PASS; installation NOT RUN | [E4 report](verification/pilot-e4-2026-12-04.json):45 focused/227 full PostgreSQL tests PASS, actual isolated watchdog crash/restart and single-owner handover PASS; MQTT requires broker SUBACK readiness. |
| E5 | Software PASS; installation NOT RUN | [E5 report](verification/pilot-e5-2026-12-04.json):19 focused/91 full frontend tests,production build and five real Edge fixture scenarios PASS; parent reviewed desktop/narrow screenshots. |
| E6 | Software PASS; physical/installation NOT RUN | [E6 report](verification/pilot-e6-2026-12-05.json):252 backend tests,94 frontend tests,production builds and real Edge checks PASS. Final non-root image/TLS/PG workload:0.99s burst p95,15.75s host-model backlog clearance; processing counters reconcile. |
| F1 | Software PASS; site allocation NOT RUN | [F1 report](verification/pilot-f1-2026-12-05.json): full30-day6.22M-event/20.74M-reading fixture, exact reconciliation,269 PostgreSQL tests and all five API routes below1s. Measured19.09GiB live relations; [capacity procedure](pilot-database-capacity.md). |
| F2 | Software PASS; installation NOT RUN | [F2 report](verification/pilot-f2-2026-12-06.json):21 PostgreSQL/23 host safety tests; actual distinct-cluster restore,39 tables,32 sequences,four enrollment files and authenticated smoke PASS; [recovery procedure](pilot-backup-restore.md). |
| F3 | Software PASS; physical/site BLOCKED | [F3 report](verification/pilot-f3-2026-12-06.json):296 PostgreSQL tests,19 native suites, current non-root images, four-channel TLS delivery p95 0.984s/backlog15.773s, controlled recovery and real Edge visibility5.140s PASS; [physical matrix](pilot-failure-matrix.md) remains open. |
| F4 | Software/offline preparation PASS; release NO-GO | [December6 bootstrap](verification/pilot-f4-2026-12-06.json) PASS; [December10 completion review](verification/pilot-f-closeout-2026-12-10.json):40 new offline-tool tests PASS, schema inventory39tables/33migrations, Admin assigned all five responsibilities. User has no hardware; physical acquisition/testing, actual installation/recovery decisions and release approval remain open. |
| Physical / site acceptance | NOT RUN | Requires representative authorized lab/site hardware; software checks cannot satisfy this gate. |

Current completion/source record: [10 December checkpoint](verification/pilot-goal-f-source-2026-12-10.json). The392-file December6 baseline matched before offline preparation; existing application/runtime code remains unchanged. New archive/partition tools are tested separately and do not establish physical acceptance.

## Task report rules

**Checkpoints:** C–E reached their recorded software checkpoints. The user subsequently authorized Goal F and explicitly approved Docker recovery. F1/F2 software checks and current F3 isolated integration/F4 fresh-bootstrap checks PASS. Stop at this Goal F software checkpoint for real-world feedback: physical/site gates, Feather storage, actual operating/recovery decisions and authorized go/no-go remain open. Admin was assigned all five responsibilities on10December; unavailable hardware gates are not waived. This is not whole-goal completion or deployment approval. Operational services/databases/devices were not deployed, migrated or flashed; the authorized engine interruption is recorded in the recovery report.

For each task record source/dirty state, problem, behavior, interfaces, exact checks/results, artifacts, known limits, rollback/compatibility and next eligible task. Use PASS, FAIL, NOT RUN or BLOCKED for individual checks. IN PROGRESS is task progress, not verification. Record failed setup attempts as well as successful checks. Do not delete assertions or skip genuine failures to obtain a passing result.

## Missing-reading contract (B3)

- Firmware starts measurements as unknown, omits non-finite channels, and emits a `sensor_health` map keyed by `temperature_c`, `humidity_pct`, `pressure_pa`, `gas_resistance_ohm`, `co_ppm`, `battery_v` and `motion`. A real numeric zero remains a measurement.
- The Feather BME profile expects BME688; analog profiles expect MQ-7. Motion is expected on wearables. Optional absent motion on infrastructure does not raise a fault. `sensor_fault_mask` identifies motion (1), configured environment (2) and battery (4). Each expected sensor faults after three failed acquisitions and recovers after five valid acquisitions. BME gas warmup/validity is separate from temperature/humidity/pressure health.
- Backend summary values and telemetry scalar fields are nullable. An explicit invalid channel suppresses its normalized reading and clears its current summary. An overall fault does not discard another valid channel. Legacy partial fixtures without channel-health metadata retain existing summaries for omitted channels; they do not establish channel validity. Historical zeros are unchanged.
- `MeasurementReading.quality` contains nullable `valid`, `warming` and `gas_valid` metadata. Legacy quality is unknown. JSON NaN/infinity are rejected. A missing heartbeat battery is accepted as unavailable.
- Migration 0008 adds nullable columns without database defaults and drops `NOT NULL`; no data rewrite. PostgreSQL lock acquisition fails after two seconds, transaction-locally. Apply only in a controlled release; this is not a zero-downtime claim. Old application writes can still insert zero, so deploy the coherent application/API/frontend set. Reversal after null readings exist requires the documented coherent restore, not conversion of nulls to invented zeros.
- Production defaults are `ALLOW_SIMULATION=0`, `SIMULATE_SENSORS=0`; enabling simulation requires an explicit development build. No missing-hardware fallback enables it.

## Alarm lifecycle increment (B4)

- Local SOS/man-down latches and their event-sequence references use a single versioned, checksummed 20-byte NVS value in the separate `cpalarms` namespace. Configuration reset/setup does not silently erase this namespace. Corrupt records are preserved and reported; no fabricated healthy state is reported for unavailable storage.
- The application task writes latch state and allocates reserved reboot-safe sequence identities. The sensor task never writes flash. Boot restores both physical indication and the latched fall-detector state without creating another fall event. There is an explicitly uncommitted interval between detection and application-side NVS completion; instant power loss in that interval is not claimed as durable acceptance.
- A two-second physical acknowledgement clears only the captured alarm generations. Its `cleared_event_sequences` array references the cleared alerts. The backend preserves these references in the audit record and leaves operator incidents unresolved.
- Gas warning/critical conditions clear only below their separately stored reset thresholds. Invalid acquisition does not establish hazard recovery. Default resets are 20/45 ppm for the existing 25/50 ppm triggers; older configuration derives 80%/90% once when loaded and writes the explicit values on its next save. These are project settings, not certified detector limits.
- Existing critical-alert burst attempts reuse one allocated sequence and one serialized packet. NVS latch persistence is **not** the priority payload queue, and does not prove end-to-end replay. C/D must add signed exact-byte retention and persistence-receipt deletion before any outage-delivery claim.

## Sensor-task supervision increment (B5)

- `SensorWatchdog` uses the installed ESP-IDF 5.5 configuration-structure API. Startup checks init/reconfigure; the actual sensor task subscribes itself. The installed five-second timeout and configured idle subscriptions are retained and panic is enabled. No independent timer feeds it.
- The sensor task feeds only after a completed cycle. An invalid but bounded sensor acquisition still completes a cycle and raises sensor health faults; it must not create a reboot loop that disables SOS. A blocked acquisition cannot reach the feed. SDK configuration/subscription/feed errors are logged/reported and mark local monitoring degraded.
- Heartbeat `diagnostics` records `scope=SINCE_BOOT`, boot nonce, reset reason, sampling/notification counters, stack headroom and watchdog/storage state. The backend validates bounds, timestamps receipt itself and replaces this projection only for a newer sequence. Device detail labels these values as stored evidence, not live proof. C4 must additionally enforce trustworthy observation freshness.
- Migration 0009 adds nullable JSON metadata with the same two-second transaction-local PostgreSQL lock timeout. No database default or data rewrite is introduced.
- Installed SDK headers/configuration and [ESP-IDF 5.5 watchdog guidance](https://docs.espressif.com/projects/esp-idf/en/v5.5/esp32s3/api-reference/system/wdts.html) were consulted. Native call-order tests and compilation do not establish physical reset or reset-loop behavior; those remain mandatory bench checks.

## Signed operational framing increment (C2)

- Four operational types use outer `{ver: 3, hardware_id, signed_body, mac}`. The exact signed UTF-8 body repeats installation/hardware/sender/role/boot/type/sequence and capture fields plus payload/anchor evidence. MAC verification precedes authoritative normalization and node/hardware/site binding precedes persistence. Database event payload retains the signed frame for exact-body provenance.
- HTTP and MQTT enforce the 2,048-byte raw frame limit before JSON decoding. HTTP recovery supports all operational types at `/api/v1/events`; existing typed routes check the verified inner type. Gateway forwarding preserves bytes and no longer adds/replaces installation metadata on operational packets.
- A gateway lacks other devices' keys: its bounded nested-body inspection is routing, not authentication. Authoritative acceptance remains in shared Django normalization. Peer topology remains provisional observation evidence, subject to C4 qualification and physical/site limits.
- Legacy operational ingestion requires `COMPALLETTE_ALLOW_LEGACY_EVENTS=1` in an explicitly isolated fixture environment. Firmware legacy operational decoding requires `ALLOW_LEGACY_WIRE=1`; production defaults disable both. Existing legacy regression classes select that flag explicitly; dedicated v3 tests disable it. Discovery/time and command results retain their distinct signed control proof path.
- Old unsigned queue snapshots are protected by ownership/format rejection until authorized export/archival. This is a coordinated fresh-pilot change, not a rolling-upgrade claim. Never rewrite buffered bytes into a new identity or enable unsigned production traffic to drain old queues.
- Shared known-answer fixture: `tests/fixtures/operational-v3.json`. Native production HMAC helper tests use an OpenSSL test port; all three ESP32 builds use the installed mbedTLS API. Hardware execution remains NOT RUN. C3 receipts/conflicts, C4 freshness and D retention are still required before release.

## Persistence identity increment (C3)

- `IngestedEvent.body_digest` stores SHA-256 of the exact verified UTF-8 signed body. Existing logical uniqueness and sender-row locking remain unchanged. Identical replay returns the original event/incident identity and deterministic signed receipt. Changed content under that identity returns HTTP 409 `IDENTITY_CONFLICT`; the original is retained.
- A nullable old C2 digest can be filled only when its stored signed-body string exactly equals the newly verified bytes. Unknown legacy records cannot acquire signed acceptance from a different event. The additive nullable migration has no database default/data rewrite and uses the existing two-second PostgreSQL lock timeout.
- Alert/local-ack success includes `persistence_receipt`, signed with the originating device key. Its body contains `kind=PERSISTENCE_RECEIPT`, `status=PERSISTED`, installation/hardware/sender/event type/sequence/body digest. It deliberately has no new-boot targeting or wall-clock expiry: it proves an already persisted event. Commands keep their separate boot/expiry validation.
- Receipt preparation may occur inside an ingestion transaction; transports publish only after the outer commit succeeds. A rolled-back batch must publish no success receipt or broker acknowledgement. Routine v3 receipts also carry the body digest; priority receipts additionally carry the device-verifiable signed proof.
- Shared firmware matching binds identity and digest. Origin-device verification checks its own HMAC and exact receipt purpose; peer-forwarding gateways depend on their authenticated backend transport because they do not hold peer secrets. Receipt forwarding and originating-wearable queue deletion remain Goal D work.
- Firmware HTTP recovery now requires HTTPS and a protected `/http-ca.pem` file (at most 8 KiB); the hostname is preserved for certificate verification. `ALLOW_INSECURE_HTTP_RECOVERY=1` is an explicit isolated-development override, disabled in all normal profiles. Missing CA/DNS/certificate trust retains the event and reports failure. Existing MQTTS trust and ACLs remain required. No proxy/certificate deployment was performed.

## Observation provenance increment (C4)

- Firmware freezes `captured_at_ms`, wide monotonic `capture_uptime_ms` and `clock_quality` when an operational event is created. Sensor-owner notifications retain this metadata even if the application handles them later or the clock becomes synchronized meanwhile. Exact serialized retries retain their original bytes. The existing signed-clock lifetime remains **90 seconds**, including a strict expiry boundary; signing and local alarms continue without wall-clock time. Commands retain their fail-closed clock/expiry checks.
- Common API metadata is `captured_at_ms`, `capture_uptime_ms`, `clock_quality`, `observation_age_ms`, `time_quality`, `authenticated`, and `is_current`. Capture and age are nullable milliseconds. Quality distinguishes `TRUSTED`, `UNSYNCHRONIZED`, `INVALID_FUTURE`, and `LEGACY_UNKNOWN`. Unknown/invalid age is null, never a receipt-derived estimate. Authenticated capture more than five seconds ahead is retained but permanently marked invalid for current projections. Within the five-second tolerance, age floors at zero.
- New event and normalized-reading fields are nullable additions in migration 0011, without backfill or database defaults. Old rows do not gain trusted observation times. Location history retains its existing nullable DateTime field alongside the common numeric fields. Standalone history retains ISO receipt timestamps; entity-detail history preserves numeric milliseconds and `site_id`. Receipt timestamps are never a substitute for capture metadata.
- Node projections separately carry `communication_observed_at_ms`, `telemetry_observed_at_ms`, `battery_observed_at_ms`, `location_captured_at_ms`, their observation ages, and telemetry/battery/location current flags. Communication is stale after 60 seconds and offline after 120. Sensors and battery expire after 60 seconds; location after 45. A heartbeat can refresh its own battery reading and communication without refreshing sensor/location capture. Old or unknown-time packets cannot overwrite newer summaries, diagnostics or locations. Stale scalar summaries are returned as unavailable while their stored evidence remains intact.
- Current wearable location requires direct hop-one CURRENT/CONFIRMED context plus an enrolled, commissioned, active, physical stationary anchor in the same organisation/site and registered active zone. Both wearable capture and the anchor's authenticated communication capture must remain at most 45 seconds old. Administrative ONLINE flags and receipt timestamps cannot qualify an anchor. Provision confirmation does not manufacture online evidence. Transfer clears capture projections and anchor references.
- Personnel and asset projections respect capture during their assignment. Twin and dashboard use the same eligibility, including both common and node-specific location flags. Delayed SOS remains a NEW actionable incident; an observation's `is_current=false` never resolves or hides it. UI labels capture versus receipt separately, marks unknown/historical evidence, bounds current ages, and qualifies displayed ages as of the last refresh. Subsequent E5 evidence covers disconnected polling and accessible status behavior; manual accessibility remains open.
- Goal C evidence alone does not establish Goal D durable payload queues, signed-receipt forwarding/deletion, or the 30-minute outage target. The [Goal C lab handoff](pilot-goal-c-bench-checks.md) remains applicable; subsequent Goal D software evidence is indexed above. Physical acceptance remains separate.

## Routine traffic and queue diagnostics (D2)

The D2 volatile queue reserves twenty wearable stream slots (ten identities), thirty infrastructure slots (fifteen identities including the gateway), and a separate eight-entry control FIFO. Routine payloads are bounded to 32 KiB; controls to 16 KiB. Entry reservation is not a maximum-frame payload guarantee: counted routine loss is allowed under byte/heap pressure. Inventory beyond these pilot reservations requires an explicit review, not silent capacity expansion. Routine traffic never occupies or evicts retained priority files.

`diagnostics.queue` is optional for old producers and complete when present. It contains priority count/bytes/capacity, storage-full/degraded flags, nullable filesystem total/used bytes, temporary/corruption/foreign recovery diagnostics and separate coalesced/discarded/rejected/control/priority/memory/capacity/invalid admission counters. Numeric fields are unsigned 32-bit JSON integers; flags are JSON booleans. Its counters inherit the enclosing `SINCE_BOOT` scope and boot nonce. Stored queue/allocation/recovery snapshots can include files from older boots. No counter is lifetime loss history; a missing object or field is unavailable. Current telemetry/clock/receipt contracts remain unchanged.

## Retained delivery and recovery (D1, D3, D4)

Priority storage retains the original signed wire bytes in versioned, checksummed files, with bounded metadata in RAM. A successful admission requires checked write, synchronization, close, rename and readback. Mount failure never formats storage. Temporary, corrupt and foreign-installation records remain protected; failed enumeration or space queries cannot be mistaken for empty storage. Native injected-storage tests execute the production policy; actual LittleFS allocation and interrupted-power behavior remain physical gates.

Originating devices retain alerts/local acknowledgements before submission and retry the same bytes with bounded exponential intervals and jitter. Local alarm latches are independent of delivery. Only an origin-verified, matching signed database-persistence receipt permits wearable removal; gateway or broker acceptance is insufficient. Receipt purpose, installation, hardware, sender, type, sequence and body digest must match, including after restart or loss of clock synchronization.

The gateway owns one immutable application event inflight across routine and priority traffic. Arrival of a higher-priority event or coalescing of routine data cannot retarget a receipt. A valid committed receipt permits immediate next-event selection; five seconds is a retry interval, not a mandatory delay between successful events. Cleanup failure preserves/degrades/defers the retained record so unrelated events can progress; a later replay obtains another duplicate receipt. TLS, per-gateway ACLs and the shared Django ingestion path remain unchanged.

The [Goal D bench handoff](pilot-goal-d-bench-checks.md) lists the physical capacity, independent radio/uplink outages, receipt-loss and power-interruption cases. Feather remains blocked by its existing partition profile. No partition conversion, formatting or operational queue removal was performed.

Goal D software checkpoint, 3 December 2026: [source/build hashes](verification/pilot-goal-d-source-2026-12-03.json), [D5 task report](verification/pilot-d5-2026-12-03.json), and [raw isolated benchmark](verification/pilot-d5-benchmark-2026-12-03.json). Native policy tests and the host gateway model are distinct evidence. That checkpoint was paused before the user's subsequent Goal E authorization; its historical run does not verify later sources.

## Goal E checkpoint — 5 December 2026

E1–E6 software checks pass at the [Goal E source/evidence snapshot](verification/pilot-goal-e-source-2026-12-05.json). The [testing handoff](pilot-goal-e-bench-checks.md) is ready for user feedback. Final evidence includes252 PostgreSQL-backed tests,94 frontend tests,real Edge fixtures,non-root image builds and an isolated signed-event workload through the actual backend image/TLS broker/PostgreSQL. The worker reports232 accepted events,2 duplicates and234 receipt enqueues, matching the benchmark's232 logical events and70 distinct NEW incidents. No extra production service or wider inflight window was added.

Authenticated rejection evidence is digest-only, capped at10000 rows and eligible for deletion after seven days. Counters are explicitly process-scoped; site records are scoped to the selected permitted site. Global process counters/saturation are restricted to installation superusers. Missing measurements, stale worker progress and unavailable history do not become healthy/zero claims.

The5December Goal E checkpoint stopped before F for user testing. The user subsequently authorized F; current progress is in the task ledger and [Goal F handoff](pilot-goal-f-handoff.md). Physical timing, storage/capacity/power loss, radio, battery, site acceptance and installation HTTPS/credential maintenance remain open. The subsequent Goal F lab measured a5.140-second conservative commit-to-browser upper bound; actual site latency remains unmeasured. Feather storage remains BLOCKED. No operational deployment/cutover was performed. Goal E's disposable services were removed; Goal F's separate lab services were stopped after authorized engine recovery, current tests and evidence preservation; containers/volumes remain retained.

## Engineering references

- [Bosch SensorAPI](https://github.com/boschsensortec/BME68x_SensorAPI): use the vendor compensation implementation behind the HAL.
- [ESP-IDF 5.5 watchdogs](https://docs.espressif.com/projects/esp-idf/en/v5.5/esp32s3/api-reference/system/wdts.html): register/feed monitored tasks using the matching API.
- [MQTT specification](https://docs.oasis-open.org/mqtt/mqtt/v3.1.1/os/mqtt-v3.1.1-os.html): protocol acknowledgement is distinct from application persistence.
- [LittleFS](https://github.com/littlefs-project/littlefs): filesystem crash resilience still requires tested application commit/recovery rules.
- [Django deployment checklist](https://docs.djangoproject.com/en/5.2/howto/deployment/checklist/): apply against the actual resolved Django version.
- [PostgreSQL 16 partitioning](https://www.postgresql.org/docs/16/ddl-partitioning.html): partition-key uniqueness constraints make event partitioning a separate design decision.
- [NIOSH tracking guidance](https://archive.cdc.gov/www_cdc_gov/niosh/mining/content/emergencymanagementandresponse/commtracking/advcommtrackingtutorial3.html): evaluate coverage, age, backhaul and power together; not a determination of local legal compliance.
