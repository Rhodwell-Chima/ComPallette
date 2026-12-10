# Goal F software checkpoint and physical-testing handoff

Software checkpoint: 6 December 2026; completion review: 10 December 2026. **Automated and isolated software checks pass. The user confirmed that no physical components are available. Goal F and the pilot release therefore remain BLOCKED on physical/site evidence and outstanding installation/recovery decisions. Admin is the user-designated owner of all five responsibilities.** No operational deployment, flashing, credential rotation, database reset, queue deletion or cutover was performed. The user explicitly approved Docker engine force recovery; that interruption is recorded separately.

| Task | Observed result | Open gate |
| --- | --- | --- |
| F1 | [PASS](verification/pilot-f1-2026-12-05.json): 6,220,942 events, 20,736,040 readings, 19.09 GiB live relations; five API routes below one second | Actual site disk/backup allocation and retention decisions, owned by Admin |
| F2 | [PASS](verification/pilot-f2-2026-12-06.json): separate-cluster restore, 39 tables/32 sequences, protected external material and authenticated smoke; original dump restored and compared again after Docker recovery | Real installation backup, operator drill, off-host custody, RPO/RTO and full-volume restore timing |
| F3 | [Software PASS](verification/pilot-f3-2026-12-06.json): 296 PostgreSQL tests, 19 native suites, current images, four-channel TLS delivery, controlled recovery and actual browser timing | Physical timing/flash/radio/clock/battery/site campaign; Feather filesystem gate |
| F4 | [Fresh-bootstrap PASS; package PREPARED/NO-GO](verification/pilot-f4-2026-12-06.json): actual commands, one valid administrator, empty pilot site, zero operational entities, occupied-context refusal/readiness; 20 host guard tests | Admin assigned; complete hardware queue export, actual installation manifest and authorized review remain open |

## Completion review on 10 December

The [completion record](verification/pilot-f-closeout-2026-12-10.json) records the user's answers and remaining acceptance gates. Admin was explicitly designated for deployment/database, hardware, site, backup/recovery and final go/no-go responsibility. No physical or site result was supplied. COM1 is a communications port; COM7/COM8 are Bluetooth links. No matching Espressif/Adafruit/common USB-UART device was found through the read-only enumeration. No serial port was opened.

All 392 files in the December 6 checkpoint matched before this documentation/offline-tool work. Both exact tested candidate image IDs were still available by read-only inspection. Existing application tests were not rerun just to change their date. The added offline preparation is separately tested and does not establish mounting, flash capacity, power-loss, radio, sensor timing or site acceptance.

The added offline queue/partition preparation passed **40 tests**: 28 CPQ1 archive-inspection cases and 12 partition/source-arithmetic/redaction cases. The [static partition audit](verification/pilot-f-partition-audit-2026-12-10.json) confirms the existing Feather label mismatch; no layout or firmware was changed. The [inspector](../tools/inspect_priority_archive.py) operates only on an already extracted archive and never equates checksum validity with authentication or sequence custody.

The schema/build inventory and comprehensive read-only fresh-database inspection procedure are now in the [cutover package](pilot-cutover-package.md). They cover automatic through tables and non-seed records beyond the production bootstrap's original six-model guard. The inspection remains a future authorized-maintenance procedure, not an operational command executed here.

## Measured integration results

See the [current integration report](verification/pilot-f3-integration-2026-12-06.json) and [failure matrix](pilot-failure-matrix.md). The broker, worker, PostgreSQL and Edge browser were real isolated services. Origin queues and device timestamps were laboratory models.

| Check | Result | Interpretation |
| --- | --- | --- |
| Full current Django suite | 296 tests PASS in 129.040 seconds | Includes the four-channel profile extension; supersedes the earlier 290-test run for current backend source |
| Native production-module suites | 19/19 PASS | Includes 20 new-command clock/expiry refusals and two valid controls; trust/NVS/restart use host ports |
| Foreground incident polling | Five seconds | Unchanged production cockpit behavior |
| Connected ten-alert burst | Receipt upper-bound p95 0.984 seconds | Below the two-second target in the gateway-host model; not physical gateway timing |
| Priority backlog | 120 frames, each 2,048 bytes; gateway drain 15.773 seconds | Below the two-minute target; pre-staged historical backlog, not a wall-clock 30-minute hardware outage |
| Reconciliation | 232 events, 70 distinct NEW incidents | Same-byte replay/lost receipt produced no extra incident; routine coalescing was counted |
| Recovery drill | Worker hard kill/restart, worker DB-session loss and exact lab broker restart PASS | Three retained host-origin events became exactly three incidents; signed proof/bytes retained |
| Real Edge visibility | 5.140 seconds before-post to confirmed visible incident | Conservative upper bound on commit-to-visible, below ten seconds; no interception or clock mocking |
| Deployment check | PASS, only security.W004 | HSTS remains intentionally deferred until installation HTTPS/trust distribution is accepted |

The [18-suite native report](verification/pilot-f3-native-2026-12-06.json) is historical and predates command-handler coverage. The [source-hashed 19-suite result](verification/pilot-f3-command-clock-2026-12-06.json) supersedes it for current native coverage; neither establishes physical execution.

The final operator screenshot was inspected: the fresh NEW incident was distinct from historical observations, with recorded/captured age and incident controls visible. This is not a complete accessibility assessment. Earlier current-source frontend unit results (94 tests) remain applicable because no cockpit production source changed in this continuation; the production image build and real browser were exercised again.

## Candidate and changes made

Base revision remains `f8b92e7f940966efe276d6a9cfd8b8d6578704a4` with preserved uncommitted E/F work. No commit/reset or unrelated cleanup occurred. The current [completion source checkpoint](verification/pilot-goal-f-source-2026-12-10.json) records exact files and checksums.

- Backend image: `sha256:838f5e3c2283f457757a1de9ca05ac6f0ba951c345a687b43ddc84b8b6251b8f`, UID/GID 10001, build revision `pilot-f-20261206-63a84a785136`.
- Cockpit image: `sha256:624acf92b2b4ba958fc45d2b2d5ea8cebdad206333398e48435007e388f9743b`, runtime user nginx. Worker/watchdog remain processes from the Django application; no new production service or inflight window was added.
- The native runner now accepts/discovers real ArduinoJson headers. The initial 17/19 missing-OpenSSL result remains intact; an existing local OpenSSL installation enabled the source-hashed 19/19 rerun without installing packages.
- The verification-only bootstrap probe now checks inherited/loaded/connected context, bounded fresh database names, output collisions/symlinks and exclusive private credential creation. A simulated terminal lets actual Django interactive validation/hashing/persistence run. This does not bypass password validation or change production bootstrap behavior.
- The production backend Compose configuration disables Gunicorn's unused local control socket. Its default home directory was read-only and emitted a startup error; the matching lab runtime and deployment configuration passed after the fix. Rollback is removal of this environment override; no schema/wire change is involved.
- The browser helper now connects only its proxy to an owned edge network. Backend/databases remain private, and the sole published lab binding is 127.0.0.1:16443.

## Failures preserved and resolved

The [Docker recovery record](verification/pilot-f-docker-resume-2026-12-06.json) preserves the normal restart failure and the initial automatic-review rejection. The user's subsequent explicit approval authorized the force recovery. Engine 29.8.0 recovered; normal installation services subsequently reported running/healthy where healthchecks exist.

The large capacity/source volume survived. The tmpfs restore cluster was empty; it was restored from the original checksum-verified F2 dump and passed the same canonical comparison before browser use. No occupied database was reset.

The first full-suite harness omitted DJANGO_SETTINGS_MODULE and failed before tests; the corrected run passed all 296 tests. The first browser navigation failed because an internal-only Docker network suppressed published ingress; the proxy-only edge fixed this. The first actual bootstrap used non-TTY stdin: Django skipped administrator creation, leaving one empty PILOT site and zero users. That database and its failure inspection remain intact. The corrected probe passed in a separate `compallete_pilot_f_bootstrap_tty20261206` database, created from template0 and migrated explicitly.

Private artifacts remain under ignored `build/goal-f`. Original reports and failed attempts were retained; shared reports contain metadata/hashes, not passwords, keys or raw signed frames.

## Small physical goals for the next feedback cycle

Use representative lab hardware and the existing [C](pilot-goal-c-bench-checks.md), [D](pilot-goal-d-bench-checks.md) and [E](pilot-goal-e-bench-checks.md) procedures. Do one goal, record the result and review failures before advancing. This handoff does not authorize flashing operational devices or changing partitions/credentials.

1. **Inventory and storage compatibility.** Record hardware IDs, board/FQBN, source/binary/toolchain/partition hashes, expected sensors, power hardware and installation. Inspect actual filesystem labels/capacity without formatting. Feather currently exposes ffat while the application requests LittleFS spiffs: its retention gate remains BLOCKED and needs separate reviewed work.
2. **Local timing.** Measure 50 Hz sampling under telemetry, MQTT/reconnect, environmental reads and logging. Maximum normal-workload gap: 40 ms. Measure SOS within 200 ms of a valid debounced press and man-down indication within 100 ms of confirmation. Exercise the two-second ACK, a new alarm during the hold and latch restoration after restart. Capture missed-deadline/degraded counters.
3. **Sensor and clock faults.** Disconnect expected sensors, verify no nominal/zero substitutions, one fault episode after three failures and recovery after five valid samples. Exercise unknown/expired command time while local detection/indication remains usable. Compare real environmental readings to a documented reference; BME resistance is not CO ppm.
4. **Physical queue capacity and power loss.** Prove 120 gateway/12 wearable priority frames at 2,048 bytes with at least 128 KiB free reserve on each supported physical profile. Interrupt write/flush/rename/delete stages. Preserve committed/corrupt/foreign evidence; mount failure must not format. A full queue must report degraded admission failure.
5. **Actual outage and recovery.** With at most ten wearables, independently interrupt wearable radio and gateway uplink. Run the actual 30-minute/120-event workload, distributing no more than 12 retained events per wearable. Reboot both sides, lose receipts, restore traffic and reconcile original identities/bytes with one incident per logical alarm. Routine loss must remain visible; only verified persistence proof clears retained copies.
6. **Shift and enclosure.** Run the representative twelve-hour battery shift, measure thresholds on the actual battery/power circuit, and check sensor response in the final enclosure.
7. **Site and operating review.** Record coverage/blind spots/handover/body shielding, gateway/backhaul/host backup power, response workflow and operator understanding of current/last-known/historical/unknown evidence. Keep certified primary gas detection in the procedure. Admin owns release/maintenance/site/backup work and must approve actual RPO/RTO/custody and record the eventual go/no-go decision.

For each result use PASS, FAIL, NOT RUN or BLOCKED. Record revision/hardware/firmware identity, setup, expected and actual results, event identities/counters, timings, evidence paths and remaining limits. A missing mandatory result leaves its gate open. Use the [cutover package](pilot-cutover-package.md) for the separate future maintenance decision.

## Lab state and safe resumption

The [lab checkpoint](verification/pilot-f-lab-checkpoint-2026-12-06.json) records all six exact lab services stopped after evidence preservation. No containers, networks or volumes were deleted. Docker and the normal installation services remain running. Small auxiliary synthetic delivery/browser dumps are protected under `build/goal-f/recovery/f3-final-dumps`; they are not an additional restore-proof claim. The large capacity volume, original immutable F2 dump and private external archive remain retained.

Tmpfs databases will not retain their data across stop/start. Never blindly rerun fresh-only setup, overwrite reports or treat an empty restarted target as the previously verified database. Check exact IDs/labels/networks/ports, deliberately restore fresh disposable contexts and preserve failures. No global prune, operational cutover or old-queue deletion is part of this checkpoint.
