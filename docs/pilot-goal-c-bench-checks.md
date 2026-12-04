# Goal C lab verification handoff

Goal C checkpoint, 30 November 2026, against revision `9c7f93eaca3c869927417b80a13f4b5613d03a9f` plus the preserved pilot working tree. Exact source hashes are in [checkpoint manifest](verification/pilot-goal-c-source-2026-11-30.json); software results are in [C2](verification/pilot-c2-2026-11-30.json), [C3](verification/pilot-c3-2026-11-30.json), and [C4](verification/pilot-c4-2026-11-30.json). This procedure records no physical passes. Rebuild if the local source no longer matches its manifest.

## Status and scope

| Area | State when this handoff was prepared | Physical/manual result |
| --- | --- | --- |
| C1 identity/security contract | Source review recorded in [security contract](pilot-security-contract.md) | NOT RUN |
| C2 signed operational frames | Software PASS; exact-body v3 verification and registered identity binding | NOT RUN |
| C3 digest conflicts and signed persistence receipts | Software PASS; commit/publication, duplicate and conflict regressions | NOT RUN |
| C4 capture-age projections and presentation | Software PASS; 148 PostgreSQL tests, 65 frontend tests/build, 12 native suites, three stable-source board builds | NOT RUN |
| Goal D durable queues, receipt forwarding and outage delivery | Outside this handoff; not established by Goal C tests | NOT RUN |

Use [implementation register](pilot-hardening.md) and [security contract](pilot-security-contract.md) as the authoritative scope. A pending scenario is `BLOCKED` when its implementation or lab prerequisite is absent, never an assumed pass. Parent updates may supersede the checkpoint observations above.

## Lab prerequisites and evidence setup

1. Use an already isolated lab installation with PostgreSQL 16, its existing Mosquitto/Django worker, and the cockpit. Record database name, broker hostname, API URL and installation UUID. Confirm that none belongs to an operational installation. This procedure creates no services and resets no database.
2. Use separately authorized, already prepared representative lab gateway, wearable and stationary anchor. Record board profiles, hardware IDs, firmware binaries/checksums, build configuration, source revision, dirty-file manifest, and enrollment context. This procedure does not authorize flashing or changing enrollment.
3. Have two commissioned test sites, an active registered anchor with a known zone, and an authorized lab gateway for each site. A second gateway in the wearable's site is required for the cross-gateway replay scenario. If unavailable, mark that case `BLOCKED`.
4. Give the tester read-only inspection of relevant event, alert, location, telemetry and audit rows and an operator account scoped to the lab site. Use existing administrator-approved lab credentials; never put keys/passwords in the evidence bundle, command line or screenshots.
5. Record server UTC time and measurement uncertainty. Do not change server/device wall clocks to manufacture replay. Generate signed time variants only with an isolated fixture identity, or hold actual captured packets before delivery. Keep actual device and fixture results separate.
6. Allocate a fresh, recorded sequence range to the fixture identity. Never reuse a hardware device's live sequence allocator for synthetic traffic. Reuse an identity only in scenarios explicitly testing duplicates/conflicts. Never reset sequence storage.
7. Record before/after counts scoped by installation, sender, event type and sequence. Do not use installation-wide counts if unrelated lab traffic is running. Keep raw event/receipt artifacts in access-controlled lab storage; publish only redacted metadata and digests.
8. Firmware HTTP recovery requires HTTPS, the original certificate hostname, and an already installed protected `/http-ca.pem` (maximum 8 KiB). MQTTS needs its existing protected CA and gateway ACLs. Missing trust is a blocked prerequisite, not permission to enable plaintext or disable certificate verification.
9. Anchor registration must identify physical hardware (`is_simulated=false`), a commissioned stationary role and an active installation zone in the same site/organisation. First establish an authenticated anchor heartbeat captured within 45 seconds, then send fresh wearable evidence. A later anchor heartbeat does not retroactively promote a duplicate wearable event. Do not relabel legacy simulated records as physical to make the test pass.

Suggested artifact layout (create outside tracked source if desired): `goal-c/<run-id>/<case-id>/` containing `manifest.json`, `input.bin`, `receipt.json`, `rows-before.json`, `rows-after.json`, `serial.log`, `ui.png` and `result.md`. Use UTC timestamps; record server commit time separately from device capture and browser observation time.

### Automated preflight

Run these commands only in the repository's isolated test environment configured for the disposable PostgreSQL test database. Django's test runner creates/removes its test database; do not point it at an operational database or role. Commands below do not provision the environment.

```text
python manage.py test --noinput
python tools/run_native_tests.py
npm test -- --reporter=dot
npm run build
```

The first command runs from `backend/django`; the native command runs from the repository root with the required C/C++ compilers; npm commands run from `frontend/react`. Use the final C3/C4 report's additional test labels if those tasks introduce new modules. Record exact commands, resolved versions, exit statuses and source manifests. These checks are automated/fixture evidence, not physical evidence.

## Capturing and comparing real device bytes

Use the existing lab broker's authorized subscriber/export facility to save one MQTT message payload as binary, without topic, timestamp, terminal decoration or an added newline. Capture a wearable-originated `ALERT` and `LOCAL_ACK`, and a real telemetry packet. Save any independent device-side serialized frame as a second binary artifact if a lab capture point exists. Current default diagnostic logs show packet lengths, not the full serialized event; they cannot prove byte equality. If no device-side capture exists, mark device-to-broker full-frame comparison `NOT RUN` and record the missing capture point. Do not add production payload logging for this test.

For a captured frame, run the following local-only inspection script. Set `FRAME` to the captured binary file. Run once for each capture. It reads no enrollment secret and sends no traffic.

```python
import hashlib, json
from pathlib import Path

FRAME = Path("input.bin")
raw = FRAME.read_bytes()
assert 0 < len(raw) <= 2048, len(raw)
frame = json.loads(raw.decode("utf-8"))
assert set(frame) == {"ver", "hardware_id", "signed_body", "mac"}
assert frame["ver"] == 3
body_bytes = frame["signed_body"].encode("utf-8")
body = json.loads(body_bytes)
assert body["hardware_id"] == frame["hardware_id"]
print({"wire_bytes": len(raw), "wire_sha256": hashlib.sha256(raw).hexdigest(),
       "body_sha256": hashlib.sha256(body_bytes).hexdigest(),
       "sender": body["sender"], "type": body["type"], "seq": body["seq"],
       "boot_nonce": body["boot_nonce"], "clock_quality": body["clock_quality"],
       "captured_at_ms": body["captured_at_ms"],
       "capture_uptime_ms": body["capture_uptime_ms"]})
```

Compare the resulting body digest with backend C3 identity metadata and the verified receipt digest. Where the database retains a JSON outer frame, compare its decoded `signed_body` UTF-8 bytes with `body_bytes`; database JSON formatting is not evidence of original full-wire equality. Compare complete binary files directly for retry/full-hop checks. Never parse then reserialize the inner body before MAC/digest verification.

The shared fixture `tests/fixtures/operational-v3.json` contains deliberately public fixture-only material, including Unicode, escaped quotes/newline and `1.00`. Its Python/native known-answer checks supplement actual device evidence. Never enroll its public key on real or operational devices.

## Lab scenarios

Every case starts `NOT RUN`. Record one result per subcase; a passing positive control does not pass its negative controls. Rejections must leave operational event/incident/measurement/location counts unchanged for the attempted identity; a bounded diagnostic rejection record may be allowed by its documented contract.

### C-LAB-01 — Identity, signature and site boundaries (C1/C2)

1. Capture a valid lab wearable SOS frame and submit its exact bytes through the existing authorized lab gateway HTTP recovery path (`POST /api/v1/events`, headers `X-Gateway-ID` and `X-API-Key`) or its normal MQTT `compallette/v1/gateways/<id>/events` path. Keep gateway secrets in the lab client's protected configuration. Confirm one event and one incident for its identity.
2. With a fresh fixture sequence for each test, change one signed payload byte without updating the MAC; then send a frame signed with another fixture key. Expect authentication rejection and no operational persistence.
3. With the correct isolated fixture key, separately sign a changed sender, role, hardware binding and installation UUID. Each must fail its registered binding. Change outer hardware ID alone and separately add an outer `sender`; neither can override signed fields.
4. Relay an otherwise valid site-A device frame through the site-B gateway. Expect rejection. Then relay it through a second authorized site-A gateway; this follows the duplicate test below, not a second incident.
5. Submit unsigned operational v1/v2 frames with production-pilot legacy acceptance disabled. Expect rejection. Commissioning/time traffic must not become an operational bypass.
6. Send complete frames of 2,049 bytes, including one whose excess is outer whitespace. Expect bounded rejection before operational persistence. Verify an otherwise valid 2,048-byte fixture through both transports; if that exact-size positive fixture cannot be constructed validly, leave the boundary positive check open.

Evidence: exact input hashes/lengths, registered identity/site context, transport, response/rejection class, worker log excerpt, and scoped before/after rows. Do not assume every rejection uses the same HTTP status or disclose keys in the report.

### C-LAB-02 — Identical replay and identity conflict (C3)

1. Submit one signed SOS event, save its successful persistence receipt, and confirm one incident.
2. Replay the identical bytes three times through the same gateway, then through the second authorized gateway in the same site. Repeat via HTTP and MQTT where both are configured. Expect one logical event and incident and a successful duplicate receipt each time.
3. Using only the fixture identity/key, keep `(node, event_type, sequence)` but change one payload value and correctly recompute the MAC. Submit it after the original. Expect identity-conflict rejection; original digest, payload, incident and projections remain unchanged.
4. Repeat the conflict with a different boot nonce. Boot provenance cannot open a new deduplication namespace. Gateway identity must not open one either.
5. Submit a new genuine episode using a newly allocated sequence. Expect a distinct event/incident. Local acknowledgement remains a separate event/audit action and must not resolve the operator incident.

Evidence: original/replay/conflict body digests, logical keys, gateway IDs, all outcomes and unchanged original rows. Concurrent ingestion and transaction rollback also require the final C3 PostgreSQL tests; serial manual replay alone does not prove concurrency safety.

### C-LAB-03 — Receipt loss, commit meaning and matching (C3; delivery depends on D)

1. In the existing lab delivery harness, withhold only the persistence-receipt delivery after a successful database commit; do not disrupt database persistence. Record committed event ID and commit time. Broker PUBACK or mesh submission is not the tested receipt.
2. Replay the saved exact event bytes. Expect another successful, device-verifiable persistence receipt referencing the same installation, hardware, sender, event type, sequence and signed-body digest. Confirm no additional incident.
3. Independently present a receipt with a changed MAC, and correctly fixture-signed receipts with a wrong digest, sequence, sender, installation, hardware or event type. None may authorize completion for the retained event. A permanent rejection must not be interpreted as successful persistence.
4. Exercise a controlled rollback in the isolated integration test harness. Require no successful receipt publication when the outer transaction rolls back. Preserve the test's actual transaction/publication evidence; do not infer this from a row count or unplug a live database.
5. On an already prepared lab wearable, capture event A and its receipt, record boot nonce/sequence, and power-cycle only that lab wearable. Its next sequence must advance according to reserved allocation. Present A's genuine receipt to the final C3 receipt-verification test boundary: it should match retained A despite the new boot nonce. A different event's receipt must fail. Control commands remain boot-targeted and must not inherit this exception.

If receipt verification has no exposed device/harness entry point, record `BLOCKED` with that prerequisite. Do not equate the existing boot-bound control decoder with the required persistence-receipt verifier. End-to-end forwarding, automatic retry, wearable/gateway queue survival and deletion-on-receipt remain Goal D checks; do not delete queues manually to imitate success.

### C-LAB-04 — Unknown clock and frozen capture (C4)

1. Record a synchronized real wearable event's signed body and clock status using the read-only `trust` diagnostic. Hold its packet in the lab harness; compare its body bytes/digest on each retry. Capture time, uptime, nonce and payload must not change.
2. Withhold signed synchronization responses only on the lab path while retaining local monitoring. After the existing 90-second trust interval expires, record `trust` status and trigger SOS/acknowledgement. Expect local indication to continue and signed operational traffic with `clock_quality=UNSYNCHRONIZED`, `captured_at_ms=null` and recorded capture uptime.
3. Deliver that event. Expect authenticated historical persistence, explicit unknown observation age, and no fabricated current communication/location state. Verify the database, API and device/personnel views independently.
4. Present an expired control and then a correctly signed control while the command clock is unknown, using the existing lab command harness. Expect fail-closed command rejection while SOS remains functional. Do not issue evacuation or new operational commands.
5. Restore the existing signed synchronization exchange. New events may use signed capture time; previously buffered events retain their original metadata. Do not extend clock trust to make the test pass.

Evidence: diagnostic timestamps, signed metadata/digests before and after holding, local indication timing, accepted historical rows, API responses and operator screenshots. Fixture-generated unknown-clock traffic is separate from this actual 90-second device-expiry measurement.

### C-LAB-05 — Delayed/future replay cannot become current (C4)

1. Deliver a fresh, qualified observation in zone B. Save communication, measurement and location projections.
2. Deliver a correctly authenticated zone-A observation captured 30 minutes earlier, using a fresh fixture sequence greater than the zone-B sequence. It must persist as historical evidence without replacing newer/current projections or making the device online. This specifically tests that sequence ordering alone is insufficient.
3. Repeat with an unsynchronized event and a higher sequence. Observation age stays unknown; current state is not refreshed. Confirm the gateway can be connected while the wearable remains stale/offline.
4. Deliver an event with signed capture time more than five seconds ahead of server acceptance time, allowing for measured clock uncertainty. Retain authenticated evidence with invalid-time quality; exclude it from current projections. Do not move the server clock. Check the +5-second boundary in controlled automated time fixtures rather than network timing guesses.
5. Stop fresh device observations while keeping gateway communication and historical replay active. Check device communication near 60 and 120 seconds since its last eligible evidence. C4 defaults are 60/120 seconds; record actual configuration and mark conflicting overrides `FAIL` against the pilot policy. Location must cease to be current after 45 seconds independently of the device offline timeout. Broader watchdog process ownership/recovery remains E4.

Evidence: capture/receipt times and their distinct units, sequence ordering, before/after API projections, replay quality, configured thresholds, and timestamped UI observations. Keep historical incident creation separate from whether an event is eligible to refresh current device state.

### C-LAB-06 — Fresh heartbeat and qualified anchor evidence (C4)

1. Start with a stale/offline lab wearable. Deliver a fresh, signed heartbeat with trusted capture metadata. Expect wearable communication to recover. A gateway-only heartbeat must not recover the wearable.
2. Deliver a fresh wearable observation with signed anchor context: direct hop 1, CURRENT/CONFIRMED association, active commissioned physical stationary anchor in the same site/organisation, and its registered active zone. First deliver the anchor's own authenticated fresh heartbeat. Expect current location only while both the wearable and anchor capture ages are at most 45 seconds. Test anchor expiry independently while the wearable continues communicating. An administrative ONLINE flag alone cannot qualify it.
3. Repeat independently with an unknown anchor ID, wearable posing as an anchor, inactive/uncommissioned anchor, other-site anchor, mismatched registered zone, unresolved zone, hop 2 and LAST_KNOWN/AMBIGUOUS/TRANSITIONING evidence. No case may become a qualified current location.
4. Deliver a fresh heartbeat without qualified anchor evidence. Communication may be online; current location cannot be fabricated. Show last-known/historical/unknown evidence truthfully.
5. Check device registry/detail, assigned personnel/assets, dashboard and Digital Twin's existing projections. They must agree on current versus historical/unknown evidence and avoid displaying receipt time as capture time. No new Twin capabilities are required.

Evidence: anchor registration/site/zone snapshot, signed context, observation age, location history rows and API/UI snapshots taken from the same scoped lab identities. These checks do not prove RF accuracy, body-shielding coverage or resistance to hostile radio claims.

## Per-case result and Goal C handback

Copy this template for each subcase:

```text
Run / case / operator / UTC time:
Result: NOT RUN | BLOCKED | PASS | FAIL
Source revision + dirty manifest + firmware binary/configuration:
Environment / lab installation / site / hardware / boot:
Test type: source review | automated fixture | simulated integration | physical/manual
Event key / input byte length / wire digest / signed-body digest:
Capture time + quality / receipt time / commit time / UI observation time:
Preconditions and exact actions/commands:
Expected result:
Observed response + row/projection changes + local indication:
Evidence artifact paths and checksums (no secrets):
Limits / missing prerequisites / next action:
```

At handback, list each unresolved case and its owner. Goal C automated success alone does not establish Goal D retention, physical flash behavior, radio delivery or field readiness. Pause before Goal D for user bench feedback, as requested. No deployment, operational flashing, live credential rotation, database reset, old-queue deletion or cutover is included.

## Historical pre-C4 inspection map

The following map preserves the agent's **pre-C4** inspection notes for traceability only. Its pending-work descriptions are superseded by the linked C4 report and the observation-provenance section of the implementation register. It is not the current behavior contract. Paths are repository-relative here for portability.

| Boundary / files | Existing behavior and C4 work to inspect | Likely regression coverage |
| --- | --- | --- |
| `ComPallete/DeviceTrust.cpp`, `Protocol.cpp`, `ComPallete.ino` | `encodeOperational` freezes current uptime/time/quality during encoding; signed-clock validity is 90 seconds. Trace event creation/retry, not just encode output. | `tests/native/test_wire_authentication.cpp`; real device byte/expiry checks above |
| `backend/django/mining_api/operational_wire.py`, `wire_validation.py` | Shared v3 MAC/identity verification; validates capture metadata combinations but does not yet apply freshness policy. | `test_wire_v3.py` capture metadata, HTTP/MQTT and known-answer tests |
| `backend/django/mining_api/ingestion.py` | Central event/measurement/alert/location writer. At checkpoint, `newer = seq > node.last_seq`; eligible sequences set `last_seen_ts` and `location_observed_at` to receipt time. Direct anchor checks do not yet bind the reported ID to registered stationary hardware. | `test_v2_tracking.py`, `test_wire_v3.py`, `test_sensor_validity.py`, `test_contract_integration.py` |
| `backend/django/mining_api/models.py`, `domain_models.py`, `migrations/` | Event/node/measurement projections and location history. `LocationObservation.captured_at` already exists nullable. Coordinate capture/authentication/digest persistence with C3 migration ownership. | PostgreSQL migration checks and isolated ingestion tests; do not rewrite historical zeros or invent old capture times |
| `backend/django/mining_api/views.py`, `compallette/settings.py`, `management/commands/run_watchdog.py` | Watchdog uses `last_seen_ts`; checkpoint defaults are 20/45 seconds. Inspect overview, measurement history and Twin responses as well as direct detail APIs. E4 owns supervision and pilot threshold changes. | `tests.py`, `test_platform.py`, tracking/contract tests |
| `backend/django/mining_api/personnel.py`, `assets.py`, `serializers.py`, `platform_views.py` | Personnel assignment guard uses `location_observed_at`; assets already query capture time since assignment and no later than receipt. Align all projections with one backend freshness decision. | `test_assets.py`, `test_platform.py`, personnel/contract tests |
| `backend/django/mining_api/management/commands/run_mqtt.py`, `ComPallete/MqttUplink.cpp`, `GatewayManager.cpp` | Batch commits precede MQTT receipt publication. Existing gateway receipt matching is transport/head-based; coordinate C3/D4 rather than treating it as completed device verification. | C3 transaction/receipt regressions plus contract integration tests |
| `frontend/react/src/types.ts`, `services/api.ts`, `platform/ui.tsx` | Shared contracts/location labels; update observation/receipt/quality fields together with API producers. | `tests/api-contract.test.ts`, `tests/sensor-validity.test.tsx` |
| `frontend/react/src/pages/infrastructure/{registry.ts,RegistryPages.tsx,DeviceEvidence.tsx}`, `EntityDetailPage.tsx` | Registry uses server status/last-seen; details distinguish some received/captured labels. Do not infer new capture age from browser fetch time. | `tests/infrastructure/infrastructure.spec.ts`, gateway/remediation tests |
| `frontend/react/src/pages/environment/EnvironmentalPage.tsx`, `pages/dashboard/{dashboardModel.ts,DashboardPanels.tsx}` | Environmental charts and dashboard channel selection currently order/display receipt time. Historical readings must not masquerade as current measurements. | `tests/environment/environment.spec.ts`, `tests/dashboard-model.test.ts`, `tests/dashboard/dashboard.spec.ts` |
| `frontend/react/src/pages/personnel/PersonDetailsPage.tsx`, `pages/personnel/workflow.tsx`, `pages/assets/AssetDetailsPage.tsx`, `pages/assets/workflow.tsx`, `pages/twin/` | Consumers of assigned-node location/history; personnel display currently falls back from captured to received time. Preserve explicit unknown age and assignment boundaries. | `tests/personnel/personnel.spec.ts`, `tests/assets/assets.spec.ts`, `tests/twin/twin.spec.ts` |

For disjoint implementation, keep backend freshness policy/schema/ingestion under one owner; assign frontend contract consumers only after the API fields are agreed. Firmware capture/retry ownership must coordinate with C3 exact-byte identity and Goal D retention. The map itself changes no runtime path.
