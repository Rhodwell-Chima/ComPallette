# Fresh bounded-pilot cutover package

Prepared 6 December 2026; updated 10 December 2026 after the user confirmed that no physical components are available and designated Admin for all five responsibilities. **Decision: NO-GO. No cutover, deployment, operational database backup/reset, credential rotation, device flashing or queue deletion has been authorized or executed.** This is a reviewable maintenance package, not permission to run its future installation steps.

## Checkpoint and required people

| Gate | Evidence | Decision |
| --- | --- | --- |
| Database growth/queries | [F1](verification/pilot-f1-2026-12-05.json): full30-day6.22M-event/20.74M-reading fixture;19.09GiB measured relations; all five routes below1s | Software PASS; Admin owns actual site allocation/retention decisions, which remain pending |
| Restoration | [F2](verification/pilot-f2-2026-12-06.json):39 tables,32 sequences,four enrollments; distinct-cluster restore and authenticated smoke | Software PASS; actual installation recovery-point/time policy and operator drill pending |
| Current integrated transport/browser | [F3](verification/pilot-f3-2026-12-06.json), [failure matrix](pilot-failure-matrix.md) | Software PASS:296 PostgreSQL tests; four-channel TLS p95 0.984s/backlog15.773s; worker/DB-session/broker recovery; real browser5.140s. Physical/site gates remain open |
| Command clock refusal | Actual production handler/observation/safety policies:20 refusal cases and2 valid controls PASS with host trust/NVS/restart ports | Software handler coverage/all19 native suites PASS; physical clock-loss test NOT RUN |
| Fresh bootstrap | Guarded [probe](../tools/verify_pilot_bootstrap.py), [F4 evidence](verification/pilot-f4-2026-12-06.json) | PASS: actual fresh PostgreSQL bootstrap, one administrator, zero operational entities, readiness/occupied refusal;20 host guard tests |
| Physical timing/storage/radio/battery | B–E bench handoffs and F3 matrix | NOT RUN; Feather filesystem remains BLOCKED |
| Site/operating procedure | Anchor coverage, power/backhaul, training, primary gas detection and incident response evidence | NOT RUN |
| Authorized maintenance/go-no-go | Admin is the user-designated owner; approved installation identities and an actual signed decision remain pending | OWNER ASSIGNED / RELEASE NOT AUTHORIZED |

On 10 December 2026 the user designated **Admin** for deployment/database work, hardware testing, site operations, backup/recovery and the final go/no-go decision. Record that designation exactly as supplied. Ownership assignment does not supply physical test evidence or authorize deployment. The user also confirmed that no physical components are currently available; mandatory bench/site results remain NOT RUN.

| Responsibility | Person | Required evidence |
| --- | --- | --- |
| Deployment/database lead | Admin | Source/target confirmation, controlled migration, coherent backup/rollback |
| Hardware/enrollment maintenance lead | Admin | Non-destructive queue export, sequence preservation, profile/flash/certificate enrollment |
| Site/operator lead | Admin | Coverage, power, response workflow, operator training and shift test |
| Backup custodian | Admin | Protected off-host copies, restore capability, RPO/RTO/retention review |
| Go/no-go approver | Admin | Direct evidence review and explicit maintenance authorization |

## Freeze one coherent candidate

Fill this manifest from measured artifacts, not memory or mutable `latest` tags. A verification image is not an approved production image.

| Item | Required value before authorization |
| --- | --- |
| Source | Reviewed revision plus exact preserved working-tree/source hashes; current base is `f8b92e7f940966efe276d6a9cfd8b8d6578704a4` with uncommitted E/F changes |
| Backend/cockpit/worker/watchdog | Verification candidate IDs are recorded in the [Goal F handoff](pilot-goal-f-handoff.md); worker/watchdog use the same Django application image. Production approval remains pending |
| Database schema | Explicit migration inventory through0015, valid named indexes, preserved logical uniqueness `(node,event_type,sequence)` |
| Installation | New reviewed pilot UUID, recorded consistently in backend, enrollment and devices; lab UUIDs are not installation approval |
| Previous installation | Exact old database/server/volume/image/enrollment identities, protected backups and measured restore evidence; currently TBD |
| Fresh pilot database | Separate explicit new name/owner/encoding/locale and verified empty context; currently TBD; never reuse/reset the old database |
| Firmware | Per-device hardware ID, profile/FQBN, binary/source/toolchain/partition-table hashes, simulation disabled, actual storage evidence |
| Trust/configuration | HTTPS/MQTTS names/chains, per-gateway ACLs, protected256-bit per-device keys, explicit valid gateway credentials, trusted local time |
| Inventory/envelope | At most10 wearables per gateway, four expected BME channels plus separately budgeted optional hardware, configured infrastructure and bounded outage workload |
| Queue custody | Per-device export hashes, installation/boot/sequence high-water marks, original event identities/digests and disposition register |
| Recovery policy | Accepted backup frequency, RPO/RTO, retention/off-host capacity, named custodian and rollback triggers |

Do not describe the previous application/database/enrollment set as recoverable until that actual set has been identified and restored separately. The synthetic F2 drill proves the method, not the site's backup contents.

## Small prerequisite operations

Complete each operation and record `PASS`, `FAIL`, `NOT RUN` or `BLOCKED`, operator/time, source/image/hardware identities, actual actions/results and evidence links. Stop a dependent operation when its prerequisite is open.

1. **Lab host recovery — PASS.** After the normal restart failed and automatic review required broader authorization, the user explicitly approved force recovery. Docker29.8.0 recovered. Exact lab identities were checked; the empty tmpfs restore cluster was restored from the original checked dump and compared. Normal services remain running; owned lab services are now stopped with protected evidence retained.
2. **F3 software evidence — PASS.** Current source-matched images,296 PostgreSQL tests,19 native suites, four-channel TLS delivery, controlled worker/DB-session/broker recovery and the real foreground browser check passed. The backend configuration disables an unused Gunicorn control socket that previously failed on the read-only home directory; Compose validation and matching runtime passed. See the [integration report](verification/pilot-f3-integration-2026-12-06.json). This remains host-model queue/synthetic-clock evidence, not physical delivery acceptance.
3. **Separate fresh bootstrap — PASS.** The first probe exposed Django's non-TTY administrator skip and its partially bootstrapped lab database was preserved. The corrected simulated-terminal probe passed in separate `compallete_pilot_f_bootstrap_tty20261206`, created from template0 and explicitly migrated. Actual commands/validators/password hashing/persistence created one valid administrator, one empty pilot site and zero operational entities; readiness and occupied-context refusal passed. The verification-only `--database` option accepts only the fixed lab prefix plus an optional bounded suffix; environment, loaded and connected context must match. Manual operator training remains open.
4. **Complete hardware capacity/timing.** Measure50Hz sampling with no normal-workload gap over40ms; SOS within200ms, confirmed man-down indication within100ms; deadline/overflow degradation visible. Verify actual120/12 maximum2048-byte priority records and128KiB filesystem reserve on each supported physical profile. Interrupt write/rename/delete power at controlled stages. Never format a failed mount or shrink targets to pass.
5. **Complete delivery/clock/reset/battery tests.** Independently disconnect wearable radio and gateway uplink, run the actual30-minute workload, reboot both sides, verify original bytes/identities and only matching signed DB-proof deletion. Test unknown/expired command time while local alarms continue, latch restoration, watchdog reset and twelve-hour representative battery shift. Record low-battery thresholds from actual hardware.
6. **Complete site and operator acceptance.** Record anchor positions/coverage/blind spots/handover/body shielding/tunnel turns; test backup power/backhaul/surface host. Operators must distinguish current, last-known, historical and unknown evidence, sensing health, communication and processing state. Exercise incident response, accessible use and the agreed certified-primary-gas-detector procedure.
7. **Ownership assigned; operating decisions pending.** Admin owns all five responsibilities by the user's designation. Fill the remaining actual installation, disk allocation, RPO/RTO, custody and queue-disposition fields when hardware/site materials exist. Ownership is not evidence that those decisions or tests occurred; unavailable mandatory fields remain NO-GO.
8. **Obtain a separate maintenance authorization.** Present this completed package and direct evidence. Preparation does not authorize subsequent installation actions.

## Source-derived schema and comprehensive fresh-database inspection

The [candidate schema inventory](verification/pilot-f-schema-inventory-2026-12-10.json) was read from the exact tested backend image without a database connection: Django 6.1.3, 33 migration files including 15 mining_api migrations, and 38 model/automatic-through tables plus django_migrations. Its model/table and migration hashes are the candidate inventory; applying migrations still requires the separate maintenance authorization.

Before the future production bootstrap, Admin must confirm the separate new server/database/role and installation against the reviewed manifest, apply the reviewed migrations, then inspect the entire migrated database. The production bootstrap command's six-model guard alone is insufficient. The following inspection is read-only, refuses unknown tables or non-seed data and does not create an administrator or run bootstrap. Save it as a protected local inspection script and execute only against the explicitly reviewed fresh target during authorized maintenance; it has not been executed against operational data here.

```python
# Fresh-database inspection: after migrations, before interactive bootstrap.
import json
import os
from uuid import UUID
from django.apps import apps
from django.conf import settings
from django.core.management.base import CommandError
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from mining_api.models import Organisation, Site, FacilityLayout

expected_db = os.environ["REVIEWED_FRESH_PILOT_DB"]
expected_role = os.environ["REVIEWED_FRESH_PILOT_ROLE"]
expected_installation = str(UUID(os.environ["REVIEWED_INSTALLATION_ID"]))
if connection.vendor != "postgresql" or not 160000 <= connection.pg_version < 170000:
    raise CommandError("Reviewed PostgreSQL 16 target required")
if str(UUID(settings.COMPALLETTE_INSTALLATION_ID)) != expected_installation:
    raise CommandError("Installation differs from reviewed manifest")
models = list(apps.get_models(include_auto_created=True))
with transaction.atomic():
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        cursor.execute("SELECT current_database(), current_user")
        if cursor.fetchone() != (expected_db, expected_role):
            raise CommandError("Database or role differs from reviewed manifest")
    expected_tables = {model._meta.db_table for model in models} | {"django_migrations"}
    if set(connection.introspection.table_names()) != expected_tables:
        raise CommandError("Unexpected or missing tables; preserve and inspect target")
    executor = MigrationExecutor(connection)
    if executor.migration_plan(executor.loader.graph.leaf_nodes()):
        raise CommandError("Migrations are pending")
    counts = {model._meta.label: model._base_manager.using("default").count()
              for model in models}
    seeds = {"contenttypes.ContentType", "auth.Permission", "mining_api.Organisation",
             "mining_api.Site", "mining_api.FacilityLayout"}
    if any(count for label, count in counts.items() if label not in seeds):
        raise CommandError("Non-seed data exists; never reset an occupied target")
    if any(counts.get(label) != 1 for label in
           ("mining_api.Organisation", "mining_api.Site", "mining_api.FacilityLayout")):
        raise CommandError("Unexpected migration seed counts")
    if not Site.objects.filter(code="MINING-PILOT",
                               organisation__slug="compallette-operations").exists():
        raise CommandError("Unexpected migration seed identity")
    if FacilityLayout.objects.get().geometry.get("features"):
        raise CommandError("Layout contains fabricated operational features")
    print(json.dumps({"inspection": "PASS", "database": expected_db,
                      "installation_id": expected_installation, "counts": counts}))
```

A PASS reports this inspection only. It is not permission to cut over. Invoke actual bootstrap with an interactive terminal during the authorized operation, for example `docker compose --env-file <reviewed-fresh-pilot.env> --profile maintenance run --rm -it maintenance python manage.py bootstrap_pilot`. Django can skip administrator creation without a terminal; always verify actual administrator creation and deployment readiness. If a step fails, preserve that target and inspect it; never reset it or silently replace an existing administrator.

## Queue export and identity reconciliation

Treat every wearable and gateway separately; a gateway's inventory is not proof of originating-wearable retention. Before any re-enrollment or installation change, capture hardware/profile identity, installation UUID, boot/reset state, sequence reservation/high-water mark, latched alarms, queue diagnostics and exact retained event identities/digests. Protect archives as sensitive because files/whole flash can contain keys and personal operational evidence.

Current priority storage is CPQ1, with committed `/priority/*.evt` and potentially temporary/corrupt/foreign evidence. Export original files and metadata without reserializing or re-signing. Do not remove a committed event because mesh submission, gateway receipt or MQTT PUBACK succeeded. Only a verified matching database-persistence receipt authorizes normal deletion.

The existing gateway-only serial command is:

```text
buffer-archive <currently configured installation UUID>
```

Its actual legacy-file mapping is:

| Source | Destination |
| --- | --- |
| `/compallette_buffer.jsonl` | `/queue-precutover-0.jsonl` |
| `/compallette_queue.bak` | `/queue-precutover-1.jsonl` |
| `/compallette_queue.tmp` | `/queue-precutover-2.jsonl` |

Mounted storage, ready trust and the matching current UUID are required; indexed retained priority, foreign or corrupt records cause refusal. Renames are sequential, not one transaction. A partial failure requires inspection of each original/destination; existing archives must not be deleted to make a retry succeed.

**This command does not export CPQ1 priority files or wearable queues.** A zero RAM/index count is not a complete filesystem export. No verified serial priority-export/wearable-archive operation is supplied by this program. Do not present the legacy command as a complete cutover procedure.

For the remaining export, the hardware lead must prove a non-destructive method on representative lab hardware before installation use. One possible method is a protected read-only whole-flash acquisition using the installed tool's version-correct command and measured chip/flash size, followed by offline filesystem/NVS extraction and reconciliation. Record the exact tool/version, hardware ID, partition table, read range, image checksum, extracted-file checksums/counts and verified CPQ1 metadata. Do not guess offsets/flash size, upload firmware, format, erase or restore that image during acquisition. If extraction/reconciliation cannot be demonstrated, block re-enrollment/cutover.

A whole-flash archive is evidence, not permission to restore an old NVS sequence counter. Preserve the greatest reserved/emitted sequence state; restoring stale sequence state can reuse logical event identities. Ordinary restart/credential operations must not reset allocation. Keep old-installation records protected for explicit archival, and never import/re-sign them as new-installation observations.

### Offline priority-archive inspection

A read-only [CPQ1 inspector](../tools/inspect_priority_archive.py) is now available for an **already acquired and extracted** archive. It does not acquire flash, extract LittleFS/NVS, modify records, authenticate HMACs or delete queues. No physical archive is currently available. Source-derived synthetic tests cover the real 239-byte CPQ1 header and exact 2,048-byte frame layout, corruption, foreign records, temporary files, copies/conflicts, bounded reads and input preservation; they do not prove physical extraction or firmware execution.

Run it only on a quiescent protected extraction tree containing each device's `priority` directory. Use the archive's original installation UUID, not a new pilot UUID:

```text
python -B tools/inspect_priority_archive.py <protected-extracted-tree> --expected-installation <original-installation-UUID>
```

JSON is written to stdout. Exit 0 means the inspected inventory is clean, 1 means review is required, and 2 means the scan was refused/incomplete. None means release-ready or safe to erase. Committed, temporary, corrupt, foreign and unrecognized files remain unchanged. Duplicate-copy checks compare stable event identity, body digest, type and exact wire hash; conflicting contents require review. File references are SHA-256 of relative POSIX paths; keep a private path-to-hash mapping with the extraction if needed to locate a reported record. Files outside priority directories are counted without reading their contents, so this is not a complete external-secret/NVS archive audit.

Sequence custody is UNKNOWN by default. `--sequence-high-water-evidence <protected-JSON-file>` can attach explicit installation/device/reserved-through/source-hash assertions in the schema documented by `--help`; they remain SUPPLIED_UNVERIFIED and are checked against observed event sequences for obvious rollback. A queue's largest sequence does not establish the reserved counter. Independently verify the captured NVS/high-water evidence before any hardware restoration. HMAC authenticity and acquisition completeness remain NOT_VERIFIED/UNKNOWN in the report, including when storage checksums pass.

### Static partition and capacity screening

Run the read-only [partition checker](../tools/check_pilot_partitions.py) against the three already generated profile CSVs:

```text
python -B tools/check_pilot_partitions.py
```

The [10 December audit](verification/pilot-f-partition-audit-2026-12-10.json) reports ESP32/S3 STATIC_PASS with 896 KiB spiffs partitions, and Feather BLOCKED because its 960 KiB ffat partition does not match the requested spiffs label. Exit 1 is the expected current blocked gate, not permission to format or suppress it. Missing/ambiguous inputs, overlap, unsupported source shape, non-formatting-mount drift and firmware capacity-policy drift fail closed.

The tool separates payload-plus-reserve lower bounds (368 KiB gateway, 152 KiB wearable) from the current firmware's stricter source arithmetic (640 KiB gateway, 208 KiB wearable, including its per-record allowance and working margins). Actual free space, record/file overhead, mounting, admission and power loss remain physical gates. It never changes a partition, board profile or filesystem. Admin must arrange hardware and approve a compatible Feather storage/profile decision; relabeling a CSV alone is not a filesystem migration or an acceptance result.

The current Feather profile exposes `ffat` while the application requests LittleFS `spiffs`. Its storage gate is BLOCKED. This package does not change partition layouts or authorize formatting; address that measured compatibility issue separately before making a retention claim for Feather.

## Future authorized maintenance sequence

These are preparation steps to review after authorization, not commands executed by this implementation:

1. Confirm exact old/new contexts and people. Pause ingestion/watchdog and operator mutations; preserve local sensing/alarming. Inventory device queues and received-proof state without deleting records.
2. Capture the coherent old backup/configuration/queue set and prove restoration into a separate target using the [recovery procedure](pilot-backup-restore.md). Record the recovery point and all accepted-but-after-backup events; do not promise zero-loss disaster recovery from communication queues.
3. Create the separate fresh pilot database, retaining the old database and PostgreSQL volume. Reconfirm comprehensive emptiness and migration seed state. Prepare a reviewed fresh-pilot environment file; do not use an unreviewed workstation default `.env`.
4. Apply migrations as one controlled maintenance job, never ordinary web startup. A reviewed command shape is `docker compose --env-file <reviewed-fresh-pilot.env> --profile maintenance run --rm maintenance python manage.py migrate --noinput`. Verify target identity before executing it and review any concurrent-index partial/invalid state after failure.
5. Run actual interactive `bootstrap_pilot` only against that fresh database and create the authorized administrator securely. The current command checks six operational model types; the package requires the broader inventory check first. Site changes commit before administrator creation, so an input failure needs recorded inspection/recovery, not reset or automatic credential replacement. Verify no fabricated personnel/assets/devices/zones/incidents.
6. Prepare public Django static assets through the controlled writable static mount; validate actual runtime UID/ACL access. Web enrollment is intentionally writable for authorized commissioning; worker/watchdog/ordinary maintenance enrollment mounts are read-only. Explicit key generation needs its separately reviewed writable local provisioning environment.
7. Install/validate per-device enrollment, broker credentials/ACLs, certificates and trusted local time through the authorized hardware procedure. Preserve original queue exports and sequence state. Missing/invalid material must fail closed; do not reinstate exposed fallback keys as a shortcut.
8. Switch the coherent cockpit/API/MQTT-worker/watchdog/enrollment set together. Verify `check_deployment_readiness`, `check --deploy`, certificate/ACL behavior, worker ownership/progress and a bounded synthetic event/receipt/incident reconciliation before admitting hardware traffic. Readiness is a prerequisite, not evidence of queue capacity, valid installed keys or site safety.
9. Resume only the reviewed inventory. Check actual fresh/historical evidence and original retained copies clearing only on signed DB proof. Preserve pending incidents and local acknowledgement/operator-resolution separation. Stop on loss, identity conflicts, unauthorized site data, degraded monitoring/storage or uncontrolled reset/worker loops.
10. Have the named approver record acceptance or rollback with direct evidence. HSTS remains deferred until actual HTTPS/certificate distribution acceptance; its intentional W004 warning must not be suppressed.

## Coherent rollback

Trigger rollback review on failed health/ownership, incompatible contracts, unexpected credential changes, duplicate/lost priority events, false current locations, queue corruption/saturation or failed operator access. Do not keep admitting traffic into an unexplained state.

Pause new writes, preserve the failed candidate database/configuration and both device/gateway queue copies, then identify the last coherent previous application/database/enrollment/certificate set. Restore/switch only that reviewed set; retain both old and failed-new databases/volumes. Do not restore an old database underneath newer application/enrollment code or route production to the legacy Python/Rocket server.

Reconcile events/receipts committed after the rollback recovery point. A device may already have cleared a successfully receipted event; older backups can lack it. Preserve new-installation evidence separately and use a reviewed manual incident/reconciliation procedure rather than silently importing/re-signing it into the old installation. Reconcile device sequence high-water state and local latches; never roll sequences backward or erase queues to clear conflicts.

If restoring the previous credential scheme would reinstate exposed known keys, do not automate that rollback. The named maintenance/security owners must approve a coherent recovery with valid credentials while the agreed local safety/incident procedures remain active.

## Final sign-off record

The [10 December completion record](verification/pilot-f-closeout-2026-12-10.json) records the current gate evaluation and Admin ownership. The final release decision must additionally identify the actual installation, hardware inventory/profiles, physical workload/evidence, queue disposition, real backup/RPO/RTO and rollback point, decision time and maintenance authorization scope. The current record is a gate evaluation, not Admin's release approval. Every mandatory unavailable result remains open. **Current decision stays NO-GO.**
