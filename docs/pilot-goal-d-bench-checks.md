# Goal D bench verification handoff

Updated 3 December 2026 for the bounded pilot: at most ten wearables per gateway, a thirty-minute outage workload of 120 distinct gateway priority events, twelve retained priority events per wearable, and a maximum complete wire frame of 2,048 bytes. Alerts and local acknowledgements both consume this budget. Routine telemetry may be lost only with visible, correctly scoped counters.

This is a test procedure and source-audit handoff, not a completed physical test report. The source baseline is revision `9c7f93eaca3c869927417b80a13f4b5613d03a9f` plus the preserved working tree. D1–D4 software checks pass; their individual reports below distinguish native execution, integration and compilation. No physical result is established here. Use the [implementation register](pilot-hardening.md), [security contract](pilot-security-contract.md), and [Goal C bench handoff](pilot-goal-c-bench-checks.md) together with this document.

## Status and boundaries

| Area | Handoff status | Evidence still required |
| --- | --- | --- |
| Installed partition definitions and existing generated partition binaries | Source/artifact inspection PASS | Confirm the actual partition table on each authorized lab board |
| ESP32/S3 priority capacity | Arithmetic screening only; physical NOT RUN | Actual allocation, free reserve, repeated fill/drain and power interruption |
| Feather durable storage | BLOCKED: current build has `ffat`; firmware requests `spiffs` | A separately reviewed compatible storage path; no implicit conversion or partition change |
| D1 production storage implementation | [Software PASS](verification/pilot-d1-2026-12-01.json): portable storage fault injection and integrated builds | Physical cases below remain NOT RUN; Feather mount limitation remains BLOCKED |
| D2 routine RAM/coalescing and diagnostics | [Software PASS](verification/pilot-d2-2026-12-01.json): 158 PostgreSQL tests, 72 frontend tests/build and portable queue tests | Physical workload and admission-isolation evidence remain NOT RUN |
| D3 wearable retention | [Software PASS](verification/pilot-d3-2026-12-03.json): production retry policy, storage and integrated build | Originating-device flash acceptance, radio and signed-receipt verification/clearing on hardware remain NOT RUN |
| D4 gateway replay/receipt forwarding | [Software PASS](verification/pilot-d4-2026-12-03.json): seventeen native suites and three stable-source board builds | Driver/radio execution, both-copy clearance and physical failure recovery remain NOT RUN |
| D5 throughput/outage workload | [Isolated backend benchmark PASS](verification/pilot-d5-benchmark-2026-12-03.json): one shared inflight slot, 0.98 s burst p95, 15.97 s host-model backlog clearance | Physical thirty-minute outage, firmware driver/flash/radio, actual device clock sync and browser visibility remain NOT RUN |

This procedure authorizes no deployment, flashing, enrollment change, partition change, filesystem conversion, formatting, operational queue removal or database reset. Use already prepared disposable lab devices and isolated services under an authorized bench operation. In particular, do not select, format or repurpose Feather `ffat` to make a test pass. A missing prerequisite is `BLOCKED`; an available but unperformed case is `NOT RUN`.

## Isolated software benchmark, 3 December 2026

The production Django MQTT worker processed signed v3 frames through Mosquitto TLS and PostgreSQL 16 on an internal disposable network with no public port mappings. A host gateway model generated ten wearable streams and one anchor, five-second telemetry and thirty-second heartbeats. It used one shared application inflight slot, a bounded routine coalescer, and unchanged bytes on retry. Fixture nodes deliberately exercised the normal physical-profile database projection path, with synthetic signed observation timestamps; this does not establish real device clock synchronization or physical tracking.

After a 31-second warmup, a ten-alert burst had nearest-rank p95 **0.9791 seconds** from host burst admission to post-commit receipt, including serial queue wait. This is a conservative receipt-based upper bound, not direct commit-timestamp instrumentation. A pre-staged backlog of **120 frames at 2,048 bytes each** (60 alerts and 60 local acknowledgements, twelve per wearable) drained at the host gateway in **15.8826 seconds**. Host-model wearable clearance completed in **15.9706 seconds**, with one backend receipt discarded and one forwarded proof withheld. Both replays returned the original event/incident/digest/proof identities.

Reconciliation found **232 distinct published events**, **232 persisted events**, and **70 incidents, all NEW**. Routine generation produced 31 counted coalesced replacements before publication; those were never accepted database events. Maximum application inflight was one and maximum pending routine streams was 22. The real worker stopped cleanly without error output. There is no measured justification here for expanding the inflight window.

This is one host run, not a distribution across machines or a hardware throughput claim. No thirty-minute wall-clock outage, physical queue capacity, flash power interruption, radio forwarding, actual device receipt processing, gateway self-telemetry load or foreground-browser timing was exercised by this benchmark. Run the physical cases below before making those claims. The benchmark result is retained separately from the manual procedure.

The [D5 task report](verification/pilot-d5-2026-12-03.json) records the exact invocation, environment identities and 167-test PostgreSQL regression result. [Checkpoint source hashes](verification/pilot-goal-d-source-2026-12-03.json) bind this working tree to the three D4 firmware build manifests. Existing Goal C reports remain historical evidence at their own sources.

For an isolated software rerun, prepare a separate internal network, disposable PostgreSQL 16 database, fresh TLS certificate/password/ACL files and a new installation/run configuration using the exact guarded fixture names described in the report. Never point the command at the installation database. Review and apply fixture migrations externally; the command refuses missing migrations and reused run identities. The local `build/goal-d5` files are ignored test fixtures, not deployment configuration. Their certificate expires on 17 December 2026. The [launcher](../tools/verify_pilot_delivery.ps1) defaults to no workload; `powershell -NoProfile -ExecutionPolicy Bypass -File tools/verify_pilot_delivery.ps1 -Run` is opt-in only after those prerequisites are reviewed. The process-scoped policy flag does not change the host's global execution policy. The launcher does not start brokers, migrate, refresh certificates, delete fixtures or perform physical tests. Choose a fresh result path and preserve earlier evidence.

## Partition findings and exact sources

The inspected installation is Arduino ESP32 core **3.3.12**. The repository's [compile-only profile script](../tools/verify_firmware.ps1) selects `huge_app` explicitly for generic ESP32/S3 and omits `PartitionScheme` for Feather.

| Repository profile | Resolved scheme | Partition label / data subtype | Offset | Bytes / blocks of 4,096 bytes |
| --- | --- | --- | --- | --- |
| `esp32` | `huge_app` | `spiffs` / `0x82` | `0x310000` | **917,504 = 896 KiB / 224 blocks** |
| `s3` | `huge_app` | `spiffs` / `0x82` | `0x310000` | **917,504 = 896 KiB / 224 blocks** |
| `feather`, menu omitted | `tinyuf2_noota` | `ffat` / `0x81` | `0x310000` | **983,040 = 960 KiB / 240 blocks**, not currently mounted as LittleFS |

Local authoritative inputs inspected:

- [Installed huge_app.csv](C:/Users/innovation_hub/AppData/Local/Arduino15/packages/esp32/hardware/esp32/3.3.12/tools/partitions/huge_app.csv).
- [Installed TinyUF2 no-OTA CSV](C:/Users/innovation_hub/AppData/Local/Arduino15/packages/esp32/hardware/esp32/3.3.12/tools/partitions/tinyuf2-partitions-4MB-noota.csv).
- [Installed boards.txt](C:/Users/innovation_hub/AppData/Local/Arduino15/packages/esp32/hardware/esp32/3.3.12/boards.txt): Feather `menu.PartitionScheme.tinyuf2_noota` is the first/default partition menu entry. The base `build.partitions=default` property alone does not describe the resolved build.
- [Installed platform.txt](C:/Users/innovation_hub/AppData/Local/Arduino15/packages/esp32/hardware/esp32/3.3.12/platform.txt): prebuild partition copying resolves platform, variant and sketch overrides in that precedence order. No variant override is needed to explain Feather's observed table.
- Existing generated [ESP32 CSV](../build/pilot-baseline-esp32/partitions.csv), [S3 CSV](../build/pilot-baseline-s3/partitions.csv), [Feather CSV](../build/pilot-baseline-feather/partitions.csv). Each corresponding `ComPallete.ino.partitions.bin` was decoded read-only and confirmed these labels, offsets and sizes.

Inspected CSV SHA-256 values: ESP32 and S3 `46c75a0243c80cae6a1a95cc28b47a29ff6c8239d370986c39332596758c17de`; Feather `ca4a6c615dcaaad8fb63324b939b30de9246b332f5f91861a511fc23cb8699eb`. Compare these with the final build and the actual lab device. These artifacts establish build configuration, not the contents installed on a device.

The generic menu's approximate “1 MB” label therefore means **896 KiB** here. The installed core's plain `default.csv` has a 1,441,792-byte `spiffs` partition, but it is not the resolved Feather profile above and must not be substituted in the capacity report.

[LittleFS.h](C:/Users/innovation_hub/AppData/Local/Arduino15/packages/esp32/hardware/esp32/3.3.12/libraries/LittleFS/src/LittleFS.h) defaults to label `spiffs` and mount path `/littlefs`. Feather's current partition binary has no `spiffs` label. A filesystem subtype or label does not establish its on-flash format. The Feather case remains blocked even when arithmetic suggests enough raw storage.

## Filesystem semantics and capacity screening

The installed [esp_littlefs.h](C:/Users/innovation_hub/AppData/Local/Arduino15/packages/esp32/tools/esp32-libs/3.3.12/include/joltwallet__littlefs/include/esp_littlefs.h) reports adapter version **1.22.3**. Installed ESP32 and S3 `qio_qspi/include/sdkconfig.h` files use 128-byte read/program units, a 512-byte cache, 128-byte lookahead and enabled modification timestamps. The [matching upstream adapter source](https://github.com/joltwallet/esp_littlefs/blob/v1.22.3/src/esp_littlefs.c) uses 4,096-byte flash blocks, counts allocated filesystem blocks for usage, and maps synchronization to LittleFS. Header/version inspection is not proof of the exact embedded upstream submodule commit.

[LittleFS documents](https://github.com/littlefs-project/littlefs/blob/master/README.md) atomic rename/remove and file commit through successful synchronization/close. Its [design](https://github.com/littlefs-project/littlefs/blob/master/DESIGN.md) shares directory metadata pairs between files; metadata, attributes, splits and copy-on-write still cost space. The [configuration contract](https://github.com/littlefs-project/littlefs/blob/master/lfs.h) bounds inline data below a 2,048-byte frame for these cache/block settings. Do not assume two private metadata blocks per file, zero overhead, or exact allocation from payload bytes alone.

The installed Arduino [vfs_api.cpp](C:/Users/innovation_hub/AppData/Local/Arduino15/packages/esp32/hardware/esp32/3.3.12/libraries/FS/src/vfs_api.cpp) discards `fflush`, `fsync` and `fclose` errors in its void `File.flush/close` wrappers. D1's checked POSIX adapter must propagate write, synchronization, close and rename failures. A readback alone is not power-loss evidence. Close temporary handles before rename; the upstream adapter rejects renaming an open source/destination.

The D1 adapter now explicitly mounts `spiffs` at `/littlefs` without formatting. Its `list` contract returns `true` only after checked directory EOF and successful close; it enumerates child names with POSIX `opendir/readdir`, without opening child files. Callback I/O errors must not masquerade as directory EOF. Failed `esp_littlefs_info("spiffs", ...)` or inconsistent space information produces total zero and used `SIZE_MAX`, preventing a space-query failure from appearing to be empty storage. These are source changes, not a claim that the complete D1 integration or physical tests pass.

Adapter verification checkpoint, 1 December 2026: **PASS** for `-fsyntax-only -Wall -Wextra -Werror=return-type` compilation using the installed ESP32 and ESP32-S3 GCC 14.2 toolchains, their actual SDK headers, and the current repository `bool Storage::list(...)` interface. Compile arguments were derived from `build/pilot-baseline-esp32/compile_commands.json` and `build/firmware-s3/compile_commands.json`, replacing the input with an unchanged temporary copy of `LittleFsPriorityStorage.cpp` and its current headers, removing object/dependency output arguments, and adding syntax-only flags. Both commands exited zero with no diagnostics. This checks target API/type compatibility only; full firmware linking, executed adapter fault-injection tests, filesystem capacity and physical power interruption remain **NOT RUN in this adapter checkpoint**. The checks neither accessed devices nor changed build outputs.

| Screening quantity | Gateway | Wearable |
| --- | --- | --- |
| Maximum wire bytes | 120 x 2,048 = 245,760 | 12 x 2,048 = 24,576 |
| Illustrative one data block per complete record | 491,520 | 49,152 |
| One additional temporary data block | 4,096 | 4,096 |
| Required free filesystem reserve | **131,072 bytes (128 KiB)** | **131,072 bytes (128 KiB)** |

For generic ESP32/S3, the gateway illustration leaves 290,816 bytes after these quantities, before other allocation. This is **not a capacity PASS**. The complete persisted record includes a version, identity, digest/checksum and framing. Measure its actual size and allocation. Escaping the full wire frame into another JSON string can inflate it across a block boundary. If every record needs two data blocks, 120 records plus the reserve already exceed 896 KiB.

Inventory trust files, `/mqtt-ca.pem`, `/http-ca.pem`, legacy snapshots, protected archives, corrupt committed records and temporary files. Record free space as measured total minus measured used, at a quiescent checkpoint; do not label logical queue bytes as flash consumption. The 128 KiB minimum must remain available after successful admission, with temporary-write low-water marks reported as well. Never discard retained priority events, corrupt evidence or foreign-installation files to reclaim the reserve. An unavailable space reading is an error, not zero usage.

The audit originally found automatic-format fallbacks in `DeviceTrust::begin`, `DeviceTrust::provision`, and `OfflineBuffer::begin`. D1 removed all three fallbacks. Recheck the final source for `LittleFS.begin(true)`, `LittleFS.format`, `esp_littlefs_format` and indirect formatting before bench acceptance. Local alarm/sequence NVS is separate; preserving NVS does not preserve erased LittleFS event files.

## Lab preparation and evidence contract

1. Record run ID, operator, UTC time, source revision, dirty-file/source hashes, firmware binary checksum, build properties, Arduino/IDF/adapter versions, hardware IDs, role and installation UUID. Use representative generic ESP32, S3 and Feather devices; mark unsupported cases individually.
2. Confirm devices and services are disposable lab assets. Use existing authorized enrollment and protected certificates. Never publish keys, passwords or trust-file contents. No changes to operational devices, services or queues are part of this procedure.
3. Record the lab device's actual partition metadata through an already available read-only facility. Compare label, offset and size to the generated build. If no facility exists, mark the partition-identity check `BLOCKED`; do not infer the installed table from the build CSV.
4. Use a reviewed lab harness that exercises the production `PriorityStore` and checked filesystem adapter. Document any harness/instrumentation source separately. If it lacks stage markers or acceptance results, mark dependent tests `BLOCKED`. Native memory-storage tests supplement this run and cannot replace it.
5. Keep a host ledger outside the device's power domain. For every attempt record installation, event type, sequence/identity, body digest, full-wire digest, frame bytes, admission result, operation stage, file counts, total/used/free space, reset reason and receipt/removal result. Record `Stored` separately from duplicate, conflict, full, unavailable and I/O failure results.
6. Test maximum-size frames through a production-validator-compatible lab fixture where possible. If the regular producer cannot generate 2,048 bytes, record that limit and exercise exact-size bytes through the isolated production storage harness. Identify this as a storage test, not authenticated radio/backend delivery proof. Never reuse live sequence allocation for synthetic traffic.
7. Use already approved power interruption equipment on the complete board supply. Avoid USB/back-power that keeps flash powered; measure supply collapse and record the setup. Do not interrupt power to operational infrastructure. Capture stage markers on a separately powered host or logic analyzer.
8. Protect pre-existing lab evidence before starting. Use separately prepared test fixtures for corrupt/foreign records; never modify real trust files or archives. Storage-image preparation, enrollment changes and any maintenance operation require their own authorization and are not instructions in this checklist.

Suggested evidence layout: `goal-d/<run-id>/<profile>/<case-id>/` with `manifest.json`, `ledger.jsonl`, allocation CSV, serial/stage trace, power trace, before/after file metadata and digests, and `result.md`. Raw signed frames/receipts belong in access-controlled evidence storage. Shared reports contain bounded metadata and hashes.

## D1 physical cases

### D1-P01 — Mount and partition preservation

1. Start with the authorized lab board's recorded existing contents. Capture filenames, lengths and digests without exporting secrets into shared logs.
2. Start the final D1 application; record mount result, selected partition and storage/degraded indication.
3. For generic ESP32/S3, require the expected `spiffs` partition and a successful mount of the prepared LittleFS filesystem. For current Feather, expect explicit unavailability from missing `spiffs`; its durable-storage gate stays `BLOCKED`.
4. On a separately prepared lab fixture with an unreadable/mismatched filesystem, exercise startup and the provisioning code path through the approved harness without changing credentials. Require mount failure, no format call and no reported durable admission. Compare the protected before/after image or immutable evidence through the available lab facility. If preservation cannot be examined, mark that assertion `NOT RUN`.

**Pass:** no automatic format, relabeling or healthy durable-storage claim on failure. Missing hardware capabilities do not silently activate a different partition or RAM durability claim.

### D1-P02 — Full bounded capacity and allocation

Run separately at capacity 120 for the gateway role and twelve for the wearable role, on every supported profile.

1. Record baseline file inventory and actual total/used/free bytes with required trust/certificates present. Do not delete protected content to manufacture space.
2. Insert distinct maximum-size events one at a time through production storage. After each successful commit record full stored-record size, committed count, logical bytes, actual used/free bytes and the minimum observed free space during write/sync/rename.
3. At the target count, require every event to remain readable with the original identity/digests and exact wire bytes, with at least **131,072 free bytes**. Record the measured allocation delta, not just `count x payload size`.
4. Attempt one additional distinct priority event. Require explicit full/degraded outcome and unchanged existing committed records. Duplicate insertion of a retained event must still be distinguished from new admission.
5. Reboot normally without changing enrollment. Re-enumerate committed events and compare the complete ledger. Do not count leftover temporary files as accepted events.
6. Repeat five fill/reboot/drain cycles as a bench screening choice, using only authorized matching-receipt removal after D3/D4 integration. Before that integration, a reviewed isolated storage-harness removal can exercise D1, but label it a storage-only test. Record metadata growth, fragmentation effects and the worst free-space low-water mark.

**Pass:** 120/12 distinct maximum frames retained within the reserve, original bytes restored after reboot, explicit overflow, no priority eviction. If the measured capacity/reserve fails, mark capacity **FAIL** and block dependent retention claims; do not shrink the target or alter partitions.

### D1-P03 — Duplicates, conflicts and stale receipt matching

1. Retain event A; record its committed filename, identity, body digest and wire digest.
2. Insert exactly A again. Require a duplicate result, one logical record and no additional persistent copy.
3. Submit the same logical identity with changed content/digest. Require conflict/rejection and an unchanged A. Record the logical-identity derivation so a different filename cannot conceal a conflict.
4. Through the appropriate integration layer, present a receipt with a mismatched digest, sender, event type, sequence or installation. Require no deletion. Before receipt verification/forwarding exists, mark the end-to-end portion `BLOCKED`; a direct store `erase` call is not proof of receipt authentication.

### D1-P04 — Controlled power interruption matrix

Keep at least two previously accepted sentinel events on the device. Attempt one new maximum-size event per trial. For each stage below, perform ten separately recorded interruptions as a bench screening choice, including trials with the store nearly at its target capacity. A finite set of trials does not prove all possible power-loss timings.

| Cut point, established by an external stage trace | Required recovery |
| --- | --- |
| Before temporary file creation | Sentinels preserved; new event not assumed accepted |
| During header write / during payload write | Sentinels preserved; partial temporary file never promoted or replayed |
| After write, before successful sync | No success claim from buffered bytes; incomplete event not treated as committed |
| During sync / close | Previously accepted records preserved; interrupted operation's outcome reconciled from committed namespace |
| After successful close, before rename | Temporary bytes remain uncommitted; no phantom accepted event |
| During rename | Old valid state or valid committed new record; never a corrupt record accepted as valid |
| After rename, before caller receives success | Valid committed new record may exist despite unknown caller outcome; exact retry must not duplicate it or strand it outside the replay index |
| After caller records durable acceptance | New event and sentinels must survive with exact identity/digests/bytes |
| During receipt-authorized deletion | Target may remain for safe duplicate replay or be absent; unrelated records must survive |

After each restoration: record reset reason and mount status, enumerate committed and temporary records, compare all previously accepted events against the host ledger, retry an uncertain event with unchanged bytes/identity, and verify it becomes available for replay exactly once. Never change its sequence to hide an uncertain admission.

Do not clear the filesystem between interruptions. Retain corrupt records and report them. If precise stage targeting is unavailable, document random cuts as supplementary evidence and mark targeted stages `NOT RUN`.

### D1-P05 — Corruption and installation ownership

Use a separately authorized prepared lab fixture containing one truncated/bad-checksum committed record, valid current-installation events before and after it, a valid old-installation event, and an incomplete temporary record.

1. Boot and record bounded corrupt/foreign counts plus visible degraded state. Require no automatic formatting or evidence deletion.
2. Replay/read unrelated valid current-installation records; the corrupt record must not block them indefinitely.
3. Require old-installation data to remain protected and excluded from current-installation delivery. A new record must not replace it through a filename/identity collision.
4. Require temporary data to remain outside the committed-event count. Repeated boots must not promote it merely because its contents are parseable.
5. Compare protected file digests before and after. If safe progress cannot coexist with the remaining space, require explicit unavailable/full state rather than deletion.

### D1-P06 — I/O failures and reserve pressure

1. With the reviewed fault-injection harness, exercise short write, write error, failed flush/sync, failed close, failed rename, failed committed readback, failed delete and failed directory enumeration. Record which faults use the real adapter and which use a substitute; do not label substitutes as physical flash failures.
   For enumeration, put an unreadable child before a valid committed event and require discovery to reach the latter; separately inject `opendir`, `readdir` and `closedir` errors and require a failed enumeration result. A callback that sets `errno` must not change successful EOF into failure. For space information, inject an error return, zero total and used greater than total; require zero total / `SIZE_MAX` used and blocked new admission, with existing files unchanged.
2. Require no durable-success response on a failed insertion. If rename committed before a later error, require unchanged retry to reconcile the record into the replay index without duplication.
3. On a separately prepared high-occupancy lab filesystem, attempt admission close to the reserve threshold. Record actual low-water space and require explicit degraded/full behavior that preserves retained events. Space-info errors must not manufacture available capacity.
4. Reboot and verify all previously accepted records. Persistent corruption and ownership problems must remain reported; recovery may not silently erase them.

## D2–D5 integrated physical cases — NOT RUN

These are required physical scenarios. They remain **NOT RUN** even when an isolated software benchmark exercises part of the path.

| Case | Setup and action | Required evidence/result |
| --- | --- | --- |
| D2 routine pressure | Ten wearable identities, nominal five-second telemetry, 30-second heartbeats and commissioned anchor traffic; exceed the routine RAM bound | Coalescing/discard counters by reason and boot scope; routine traffic uses no priority storage; priority admission within its measured budget |
| D3 radio isolation | Disconnect wearable-to-gateway communication independently of gateway uplink for thirty minutes; retain up to twelve priority events per wearable | Local indication continues; exact events survive originating-device restart; no removal on mesh/gateway acceptance |
| D3 retry schedule | Capture first send and retry times while isolated | Approximate 1/2/4/8/16/30-second exponential intervals with bounded jitter; stable event bytes/identity; recovery replay rate remains bounded |
| D3 receipt authenticity | Supply forged MAC and mismatched event/digest receipts, then a valid persisted receipt | Forged/mismatched messages preserve the wearable copy; only the verified matching database-persistence receipt permits removal |
| D4 gateway restart | Gateway durably accepts events, loses uplink and restarts | Same signed event bytes restored and replayed; no deletion from broker submission/acknowledgement alone |
| D4 inflight identity | Send A, hold its receipt, admit higher-priority B, then release A's receipt | Only A can be removed; queue-head changes never retarget the receipt |
| D4 receipt loss | Drop backend-to-gateway receipt, then independently gateway-to-wearable forwarding | Replay obtains a successful duplicate receipt; both copies eventually clear; one persisted incident per logical event |
| D4 two gateways | Deliver one wearable event through two authorized gateways | One logical database event/incident; valid matching duplicate receipts; no gateway identity in logical uniqueness |
| D5 connected latency | Ten wearables plus normal anchor/heartbeat traffic; burst ten priority events | Measure gateway receipt to database commit for every event; report sample count and p95, target at most two seconds |
| D5 thirty-minute backlog | Disconnect uplink for thirty minutes; create 120 distinct priority events distributed at most twelve per each of ten wearables; retain alerts and local ACKs within that budget | All expected identities/digests accounted for after reboot/outage; no priority loss, duplicate incidents or reserve violation |
| D5 recovery | Restore network while routine traffic continues | Defined priority backlog drains within two minutes; record both gateway persistence/drain and wearable receipt-clearance times, with any difference explained |
| D5 operator visibility | Active connected foreground browser polls incidents | Every sampled persisted incident visible within ten seconds of commit; delayed observations remain historical; local ACK does not silently resolve incidents |

Use one application-level event inflight initially. If a target fails, capture receipt latency, queue age, scheduling and transport timings to identify the bottleneck. This checklist does not authorize increasing concurrency or adding infrastructure.

### D3 focused acceptance additions — pending, physical NOT RUN

These checks target originating-device retention. A direct lab receipt injection cannot establish D4 radio forwarding or both-copy clearance. Use the D3/D4 source/build/test reports above to identify the software checkpoint, then record the physical results separately.

1. **Persist before submission:** observe the production event-creation, storage-result and mesh-submission boundaries. Require a successful committed record before any alert/local-ACK submission is treated as remotely deliverable. Inject storage failure and confirm explicit degraded indication without loss of local alarm behavior. Check a full twelve-event wearable store without deleting its earlier events.
2. **Exact bytes and receipt identity:** retain two distinct events A and B. Save their signed-body digests and exact wire digests. Try a forged-MAC receipt for A, a validly signed receipt for another digest, and mismatches in installation, hardware, sender, event type and sequence. Neither record may be removed. A valid authorized persistence receipt for A removes only A. A broker/mesh acknowledgement, an unsigned outer success field or a receipt aimed at B cannot substitute for that verification.
3. **Consume malformed receipts safely:** at each actual D3 receipt entry point, inject truncated JSON, missing/wrong-type receipt members, oversized body/MAC fields, bad MAC and malformed signed body. Require no deletion and no execution or forwarding as a platform command. Include a receipt-shaped wrapper carrying command-looking extra fields. Retest a legitimate command independently so safe rejection does not disable normal authenticated command handling. Use the implemented router's contract; do not invent an alternate receipt format for the test.
4. **Receipt removal is independent of local acknowledgement:** latch SOS/man-down, persist its event, then deliver its valid persistence receipt. The retained event can clear; the physical local latch must remain until its existing valid acknowledgement procedure. Conversely, a physical two-second acknowledgement creates its own retained local-ACK event and does not count as database persistence of the original event or resolve the operator incident.
5. **Fault aggregation:** exercise local-alarm NVS failure, sequence allocation failure and originating priority-storage failure independently and in combination. Successful persistence of one subsystem must not clear another subsystem's active degraded flag. Verify that local alarm indication still reflects active latches during storage/radio failure, and that recovery clears only the recovered fault condition. Record both local indication and the reported diagnostic state.
6. **Restart, unknown clock and retry fairness:** retain A/B, interrupt power, restart without a fresh signed clock and keep the gateway unreachable. Local alarms and stable-byte signing/replay must continue; expiry-sensitive commands still fail closed. When a valid persistence receipt for an older-boot event arrives through the isolated lab injection point, matching MAC/identity/digest must permit removal despite the current boot/clock change. Record retries across multiple retained events so the oldest item does not permanently prevent other events from being attempted. Continue the thirty-minute/twelve-event case only when the representative profile's D1 capacity gate is available.

For each case record `PASS`, `FAIL`, `NOT RUN` or `BLOCKED` with actual evidence. The D3 software report does not establish radio delivery, physical flash durability or field readiness.

## Result recording and stop conditions

For every case report:

```text
Case and profile:
Source revision, working-tree/source hashes, firmware checksum:
Lab installation/hardware identities (no secrets):
Prerequisites and instrument uncertainty:
Steps actually executed / interruption stage and trial number:
Expected event identities and digests:
Observed admission, replay, receipt and file outcomes:
Measured total / used / free / low-water bytes:
Timings, sample count and percentile method where relevant:
Artifacts:
Result: PASS / FAIL / NOT RUN / BLOCKED
Known limits and next eligible check:
```

Stop dependent release claims on any lost durably accepted event, false successful acceptance, reserve/capacity failure, unapproved deletion/format, identity conflict overwrite or false current-data projection. Preserve the lab evidence and record the measured limitation. No bench result here authorizes cutover or substitutes for the twelve-hour battery, site coverage and operating-procedure gates. After the parent completes Goal D, pause for user testing/feedback before proceeding to Goal E.
