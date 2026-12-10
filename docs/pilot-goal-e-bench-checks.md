# Goal E verification and operator handoff

Updated 5 December 2026. Scope: E1–E6 only. Implementation and backend tests ran on revision `9c7f93eaca3c869927417b80a13f4b5613d03a9f` plus the preserved working tree; that work was subsequently committed through `f8b92e7f940966efe276d6a9cfd8b8d6578704a4`. The [final source snapshot](verification/pilot-goal-e-source-2026-12-05.json) records current hashes, matching backend/firmware evidence, final images and the two subsequently tested diagnostics text-layout lines. Historical reports retain their actual test dates and sources. This procedure does not authorize installation deployment, device flashing, live credential rotation, operational migrations, queue deletion or cutover.

## Current evidence

| Task | Software evidence | Installation or physical evidence |
| --- | --- | --- |
| E1 | [Enrollment report](verification/pilot-e1-2026-12-04.json):39 focused PostgreSQL tests,18 native suites,three stable firmware builds PASS | Physical unprovisioned alarm/commissioning tests NOT RUN; exposed live credentials require separate authorized rotation |
| E2 | [Deployment report](verification/pilot-e2-2026-12-04.json):181 PostgreSQL tests,10 settings tests,two image builds and14 actual TLS proxy checks PASS | Production certificate distribution, installation file ACLs and deployment NOT RUN; HSTS deferred |
| E3 | [Cooldown report](verification/pilot-e3-2026-12-04.json):14 focused and195 full PostgreSQL tests PASS | Installation account cooldown and authorized recovery NOT RUN |
| E4 | [Worker report](verification/pilot-e4-2026-12-04.json):45 focused/227 full PostgreSQL tests and real isolated process restart PASS | Installation broker/database interruptions and process recovery NOT RUN |
| E5 | [Cockpit report](verification/pilot-e5-2026-12-04.json):91 frontend tests, production build and five real Edge fixture scenarios PASS; final E6 suite expands to94 tests | Manual screen-reader assessment and real installation commit-to-browser latency NOT RUN |
| E6 | [Processing report](verification/pilot-e6-2026-12-05.json):73 focused/252 full PostgreSQL tests,94 frontend tests, production images and real TLS broker/database integration PASS | Hardware/radio/flash, installation diagnostics and field capacity NOT RUN |

The [isolated integration](verification/pilot-e6-integration-2026-12-04.json) persisted232 distinct events and70 distinct incidents. A ten-alert burst measured0.99-second p95 from gateway-model receipt to persistence; the120-event maximum-frame backlog cleared in15.75 seconds with routine traffic continuing. The [processing snapshot](verification/pilot-e6-processing-snapshot-2026-12-05.json) reconciles232 accepted events, two duplicate deliveries and234 enqueued receipts. These are one-host measurements using modeled gateway/wearable queues and real TLS Mosquitto/Django/PostgreSQL. Capture metadata was pre-aged; this was not a30-minute wall-clock disconnection, physical storage test or browser latency measurement.

Disposable integration services have been [removed](verification/pilot-e-cleanup-2026-12-05.json). Verification images and logs remain. Goal E is at its software checkpoint; Goal F and the full program's software-ready/recovery gate remain open. Pause here for real-world feedback before authorizing Goal F.

All hardware/site gates inherited from Goals B–D remain open. In particular, Feather's existing `ffat` profile does not provide the `spiffs` mount requested by LittleFS. A successful compile is not a capacity or storage PASS.

## Prepare a separate test environment

Record operator, UTC time, source hashes, built image identities, firmware profile/checksum, installation UUID and test hardware identities. Keep secrets out of shared evidence. Use disposable services with reviewed test-only names/networks/ports and a new database. Never run production Compose against operational volumes as a test shortcut. Ordinary startup no longer applies migrations.

Production configuration requires explicit database credentials, a unique application secret, public hostnames, exact HTTPS cockpit origins, installation UUID, immutable image/source revision and protected filesystem paths. The local HTTP topology is `docker-compose.dev.yml`; it is a separate loopback-only configuration, not an overlay that disables production security.

Before an authorized release, prepare and review backups/restore evidence, then apply migrations through the maintenance profile as an explicit operation. Refresh public Django static assets through its writable static-volume mount. Run `check_deployment_readiness` and `check --deploy` against the intended production settings. These instructions describe prerequisites; this implementation has not executed an operational migration or release.

Review file access as the actual service users: Django UID10001, Nginx UID101 and Mosquitto UID1883. Nginx needs read access to its certificate/key; workers/watchdog need read access to enrollment and appropriate TLS files. Existing web commissioning needs protected write access to its enrollment directory. Do not solve permission failures by making key material world-readable or running the application as root.

## E1: commissioning and secret handling

On already authorized disposable hardware, start without enrollment material and verify local SOS/man-down processing still works. Authenticated remote traffic and commands must remain disabled. Missing mesh credentials must enter setup mode, not start an open production mesh. No compiled chip-specific key or gateway credential may appear automatically.

Supply malformed, short, overlong and non-hex device-key inputs through the actual local path. They must fail without truncation, substitution or replacement. An existing corrupt or mismatched enrollment file must remain byte-for-byte protected. Inspect the failure and use a separately authorized repair procedure; repeated `trust-init` is not a rotation mechanism.

Install protected matching enrollment bundles in a new test fixture and verify explicit commissioning. Match installation, hardware, site, node, credential version and broker identity. Changing a node ID does not silently rewrite its gateway bundle. Inspect shared logs and API responses for enrollment/gateway keys and echoed supplied credentials. Temporary SoftAP setup access is a deliberate local serial commissioning channel; protect that console and its captures.

Retain sequence allocation and queued signed-event bytes across ordinary restarts and credential operations. Before any real re-enrollment, account for old installation queues and authorized drain/export/archive requirements. Do not restore an exposed fallback key as a rollback shortcut.

## E2: HTTPS, runtime identity and release commands

From an active browser and a representative device, verify certificate name, chain, trust distribution and local time. Confirm cockpit, session login, CSRF-protected actions and admin assets work through the HTTPS proxy. Public access must expose neither PostgreSQL nor a direct production backend port. Inbound forwarding headers must be replaced by the controlled proxy.

Confirm application processes are non-root and ordinary web/worker startup does not apply migrations. Verify read-only runtime mounts while preserving the explicitly writable commissioning/static-maintenance paths. Keep MQTT TLS validation and gateway-specific ACLs enabled.

HSTS stays zero until HTTPS and certificate distribution pass acceptance. `security.W004` is deliberately visible while deferred; it must not be silently suppressed or treated as evidence that HTTPS has been deployed. A later HSTS rollout requires a reviewed duration and browser/client testing.

Use login-route POST burst tests on API and admin paths, including optional trailing slash and spoofed forwarding headers. The proxy may return429 after the configured burst. Session GET polling and DELETE logout must remain unaffected. This complements the account-level E3 control; it does not replace it.

## E3: shared account cooldown and recovery

Use dedicated test accounts, not operational operator credentials. Accumulate failures across API and Django admin login; after the fifth failure, valid credentials must also be denied for five minutes. Attempts during cooldown must not extend its deadline. At expiry, valid credentials recover and reset the counter; a new bad password begins a new cycle. Confirm the operator API gives the same generic401 for unknown, inactive, wrong-password, locked and site-access-denied cases. Protected-resource403 and CSRF enforcement must remain intact.

Verify concurrent failures against multiple web workers. Confirm only one state row, no lost increments, and one lockout audit. Inspect stored audit metadata and responses for passwords. Unknown usernames must not generate arbitrary persistent account records. Test the explicit cooldown-reset action as an active superuser; staff/site administrators must be denied. Reset must neither activate the target nor grant membership or a session. Keep an alternative authorized administrator or the five-minute expiry available when exercising recovery.

## E4: worker ownership, progress and restart

In an isolated release-candidate stack, run two watchdog instances and confirm only one holds the dedicated PostgreSQL session lock and evaluates nodes. Terminate the owner's database connection; it must stop evaluation and reacquire ownership before writing again. Standby progress may not overwrite the owner. Verify unknown/no-observation nodes do not acquire a fabricated last heartbeat or loss episode; actual communication uses the60/120-second capture policy. Repeated evaluation and process restart must not duplicate an unresolved communication-loss incident. A genuine later episode after resolution must get a new sequence.

Stop and restore the test broker independently of PostgreSQL, then induce startup/connection/outbox errors. Confirm bounded backoff, no false successful loop report and automatic recovery. Broker connection is insufficient: both subscription grants must confirm QoS1. Failed transaction or receipt publication must leave messages eligible for replay; recovered duplicates retain the original event and incident identities.

Use worker timestamps and state together. Missing progress is unknown, old progress is stale, a reported connection is not a current device observation, and a connected worker without a recent successful cycle must not appear operationally healthy. Process restart resets its counter scope. The Compose restart policy handles an exited process; health checks do not by themselves restart every hung-but-running process. Include the operator response to stale progress in the operating procedure.

## E5: operator information, polling and access changes

Use two test sites, accounts with different permissions and a release-candidate browser against isolated services. Open the incident list, keep it foregrounded and confirm five-second refreshes. Record the last successful refresh, then interrupt connectivity. Previously loaded evidence must remain labeled with its last refresh and the connection failure. Restore connectivity and confirm recovery without losing an authorized operator's in-progress acknowledgement/resolution draft. A communication failure must not manufacture current device, location or sensor evidence.

Switch sites while a request is delayed, then repeat with logout and revoked site access. Previous-site/user responses must not repopulate the new scope, protected polling must stop on access loss, and revoked-site cached data must clear. A detail404 must not revoke the entire site. Exercise a delayed mutation followed by a site switch and by revoke/restore: it must not clear a newer draft or reconcile into the wrong scope. Already-sent actions may have committed; inspect their actual incident/audit result before retrying uncertain actions.

Create an incident after the initial list loads, including a case where the total count stays unchanged. With a screen reader, confirm the persistent status region announces the new incident once, without reading the whole list on every poll. Reordering, retrying and switching sites must not replay old announcements. Check keyboard access, focus and non-color severity indicators at desktop and narrow widths. Automated/fixture browser passes do not substitute for this manual accessibility assessment.

In the existing gateway/device views, inspect communication, location observation, sensor validity, queue state and worker progress separately. Delayed observations remain historical, missing channels remain unavailable, and measured zero remains zero. A connected worker with old/no successful progress cannot establish current device communication. Measure actual database-commit-to-visible-incident time in an active connected browser; the target is within ten seconds. Retain timestamps and the source/image identity.

## E6: bounded processing and rejection evidence

Use enrolled test identities and test keys only. Send identical valid signed bytes twice, then a differently signed body under the same logical identity. Confirm one persisted event/incident, a repeat successful receipt for identical bytes, and an identity-conflict rejection preserving the original. Inspect fixed-label counters and selected-site diagnostics. Force an isolated transaction failure: no successful receipt or accepted counter may escape a rollback, and a database/service failure must remain retryable. Do not inject failures into the operational database.

Send an authenticated schema-invalid frame, followed by an invalid-MAC/unauthenticated frame. Only the authenticated rejection may leave a digest-only rejection row with bounded trusted context. Shared logs/responses must contain no keys, raw rejected payloads or MACs. Compare two site administrators with a superuser: site administrators see only their permitted retained-site counts/reasons; installation-wide process counters and saturation are superuser-only. Missing or unauthorized fields must display unavailable, not zero.

In an isolated test configuration, exercise the rejection cap and expiry with a deliberately small reviewed fixture limit; retain the production defaults of10000 rows and seven days in the release configuration. Full storage preserves existing unexpired rejection records and increments the omission counter. Expired rows disappear from queries immediately; physical deletion proceeds in batches of at most250 through admission/owned watchdog activity and can lag while that process is down. Rejection records are diagnostic evidence, not a replay queue. No automatic rejection replay is provided.

Restart each test process and verify a new process identity/counter scope. HTTP counters describe the responding web process; they are not multi-worker totals. MQTT snapshots are reported evidence whose timestamp may become stale. Neither missing snapshots nor restarted counters mean zero lifetime loss. Receipt latency ends at post-commit receipt preparation/enqueue; it does not prove radio delivery or removal from a physical wearable queue. Inspect physical-device queue count/bytes/oldest age and routine-loss counters separately, including their boot scope, during the already authorized bench workload.

Record failures as evidence and send feedback before further implementation. Do not increase concurrency, introduce services or alter flash partitions to hide a missed target. Feather remains blocked until its existing filesystem/profile mismatch is addressed in a separately reviewed hardware/storage task.

## Result recording

For every case record `PASS`, `FAIL`, `NOT RUN` or `BLOCKED`, source/image/firmware hashes, environment, actual actions, expected and observed results, timing where relevant, artifact links and unresolved limits. A simulated request does not establish physical hardware behavior; a fixture certificate does not establish installation trust distribution.

Stop dependent release claims on secret disclosure, unexpected enrollment replacement, cross-site data visibility, duplicate communication-loss incidents, lost persistence receipts or uncontrolled worker failure. Preserve evidence. Pause at the Goal E software checkpoint for user feedback before Goal F; neither this document nor a passing unit suite authorizes cutover.
