# Goal F3 failure verification matrix

Checkpoint: 6 December 2026. **The current automated and isolated integration checks PASS; physical/site verification remains NOT RUN and release remains NO-GO.** Explicitly authorized Docker force recovery succeeded. The empty temporary restore target was restored and canonically compared before browser use. Normal installation services remain running; only owned lab services were stopped after preserving evidence.

The full current PostgreSQL suite passed 296 tests in 129.040 seconds; all 19 native suites passed. Earlier current-source frontend results were 94 tests; the production image build and real Edge test passed. The [integration report](verification/pilot-f3-integration-2026-12-06.json) records four-channel TLS delivery, controlled fault recovery and 5.140-second browser visibility. Source/physical boundaries remain explicit below.

| Required scenario | Executable evidence | Scope and remaining gate |
| --- | --- | --- |
| Duplicate signed event | `test_event_receipts.py::EventReceiptTests.test_duplicate_has_original_identity_digest_and_identical_signed_receipt` | PASS current PostgreSQL; current TLS lost-receipt/recovery runs also preserve one logical event/incident |
| Same identity, changed body | `EventReceiptTests.test_changed_body_conflicts_without_touching_original` | PASS PostgreSQL; F2 restored API conflict smoke also PASS |
| Cross-site/spoofed identity | `test_platform.py::PlatformIntegrityTests.test_capabilities_cannot_leak_between_sites`; `test_wire_v3.py::SignedOperationalTests.test_key_context_wrong_site_or_missing_storage_blocks_ingestion` | PASS PostgreSQL; no operational records accepted from those fixtures |
| Outer transaction rollback | `EventReceiptTransactionTests.test_failed_outer_commit_rolls_back_and_publishes_no_success` | PASS actual PostgreSQL transaction; real worker termination/DB-session/broker recovery also PASS; physical campaign open |
| Missing/invalid expected sensor | `test_sensor_validity.py::SensorValidityTests.test_invalid_gas_and_channel_cannot_become_valid_measurement`; `tests/native/test_sensor_hal_native.cpp` | PASS fixtures; sensor disconnect/reference-instrument work NOT RUN |
| Fall sampling cadence | `tests/native/test_sensor_runtime.cpp`; `test_sampling_schedule.cpp` | PASS production scheduler with substitutes; real preemption/I2C/timing NOT RUN |
| New alarm during local ACK | `tests/native/test_safety_logic.cpp` | PASS alarm-generation fixtures; actual button/actuator timing NOT RUN |
| Routine queue pressure | `test_routine_store.cpp::payloadBudgetAndReplacementDelta`, `controlFifoSeparateBudgetAndCounters` | PASS actual portable store policy; hardware heap/scheduling acceptance open |
| Full priority queue | `test_priority_store.cpp::capacityLimits`; `test_priority_store_crypto.cpp::maximumFrameCapacityAndRecovery` | PASS injected storage; actual LittleFS capacity/reserve NOT RUN |
| Interrupted insertion/deletion | `test_priority_store.cpp::insertionInterruptionMatrix`, `deletionInterruptionMatrix`; `test_local_alarm_store.cpp` | PASS injected faults; power interruption on representative flash NOT RUN |
| Lost persistence/forwarded receipt | `test_pilot_delivery.py::PilotDeliveryTests.test_lost_receipt_and_forwarded_proof_replay_same_exact_bytes` | PASS reference tests and current four-channel TLS run: withheld receipts cause same-byte replay, valid duplicate proof and eventual host-model clearing |
| Old replay after fresh data | `test_capture_time.py::CaptureTimeTests.test_delayed_higher_sequence_does_not_overwrite_any_live_projection`, `test_historical_alerts_remain_new_and_actionable` | PASS PostgreSQL; physical radio/clock acceptance NOT RUN |
| Unknown/expired command clock while local alarms continue | `tests/native/test_command_handler.cpp` executes `ComPallete/CommandHandler.h`, `CaptureMetadata.h` and `SafetyLogic.h` using real ArduinoJson | PASS20 new-command refusal cases and2 valid controls on local GCC15.2.0/ArduinoJson7.4.3. Trust, persistence and restart are host ports; physical clock loss/RTOS/I/O remain NOT RUN. The initial19-suite host run passed17 with two missing-header compile failures; a source-hashed rerun using existing local OpenSSL passed all19 suites. |
| Duplicate watchdog evaluator | `test_watchdog_supervision.py::WatchdogOwnershipTests.test_two_actual_sessions_have_one_owner_and_one_incident` | PASS actual PostgreSQL sessions; E4 container restart is historical evidence |
| Site switch/logout during requests | Frontend scoped-request/draft tests; historical `tests/pilot/goal-e.spec.ts` late-site/logout cases | PASS current unit fixtures; historical intercepted-browser site/logout cases retain their original scope. New real browser PASS covers authenticated polling/visibility, not an expanded real-browser site/logout claim |
| Backup restoration | `test_pilot_restore.py::RestorePostgreSQLTests` and [F2 recovery report](verification/pilot-f2-2026-12-06.json) | PASS distinct actual PostgreSQL clusters, canonical data/schema/sequence/enrollment comparison and authenticated smoke |

## Completed isolated integration

The delivery fixture has a non-root UID1883 TLS broker, fresh per-gateway credentials/ACLs, an internal network and a separate disposable database. It selects four BME channels, ten wearables, one application event inflight, a ten-alert burst and120 maximum2048-byte priority frames with routine traffic continuing. The queued-outage data remains pre-aged host-model evidence, not a thirty-minute wall-clock or hardware outage.

The recovery driver retains exact signed host-origin bytes while testing submission without a worker, an actual hard worker termination/restart, actual worker database-session termination/reconnection, and a parent-controlled broker stop/start. Broker control is restricted to the exact labeled lab identity. Its queues are host memory, not firmware flash. The real drill passed all five case groups and reconciled three events/three incidents, with graceful final worker exit and bounded classified diagnostics.

The dedicated live browser config is `frontend/react/playwright.goal-f.config.ts`; normal fixture discovery is unchanged because the live test uses `.live.ts`. The actual test passed with a conservative 5.140-second visibility bound. It uses the actual HTTPS cockpit/API/database, an operations account from protected lab material, five-second foreground polling and a signed HTTP-ingested incident. Its elapsed time begins before the ingestion POST, providing a conservative bound on commit-to-visible time. Trace/video are disabled to avoid capturing credentials. Self-signed localhost acceptance is an explicit lab exception, not installation trust evidence.

## Remaining release gates

1. Complete physical timing, clock-loss, sensors/reference, actual LittleFS allocation/reserve, interrupted power and originating-wearable radio tests. The host model's 120-frame backlog drained in 15.773 seconds, but it was pre-staged and does not prove an actual 30-minute outage.
2. Complete the twelve-hour battery/enclosure and site coverage/power/operator campaign. Feather's ffat/spiffs compatibility remains BLOCKED; no partition or formatting change was made.
3. Assign named maintenance/site/backup/release people, prove complete priority/wearable queue export and finish the [cutover package](pilot-cutover-package.md). No maintenance/cutover authorization follows from software PASS.
4. Review the [handoff](pilot-goal-f-handoff.md) and [lab checkpoint](verification/pilot-f-lab-checkpoint-2026-12-06.json) before any rerun. Owned lab services are stopped; tmpfs data is not persistent. Original failures, source hashes and protected dumps are retained.
