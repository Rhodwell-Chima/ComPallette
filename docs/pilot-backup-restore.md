# Pilot backup and restoration procedure

Scope: Goal F2. These instructions prepare and test recovery; they do not authorize an operational backup window, database replacement, credential rotation, flashing or cutover. Use the final F2 evidence report to distinguish completed checks from open installation work.

## Materials that must stay together

A recovery set consists of the custom-format PostgreSQL dump, its checksum, separately protected external configuration/enrollment archive and checksum, reviewed role/ownership inventory, migration inventory, exact application image/source identities and the installation UUID. Retain a manifest linking them. The database dump alone does not contain every cluster role, external secret, certificate or device queue.

External materials include the Django application secret, installation configuration, matching per-device enrollment files, gateway bundles, broker authentication/ACL files, worker credentials, HTTPS/MQTTS certificate chains and protected private keys, and trusted-local-time configuration. Account for any site-specific files not represented in the lab. Never regenerate enrollment keys or change installation identity merely to make a restored service start.

After a [wearable-to-gateway transition](device-trust-maintenance.md#move-an-assigned-wearable-to-a-new-gateway), inventory both identities. Preserve the ended assignment, original event bytes, archived node and its `retired_hardware_id` alongside the new gateway registration. Back up the protected operation directory separately. A pending `.<CHIP>.retiring` file indicates interrupted maintenance. Preserve it, pause admission and resume the exact operation before treating the installation as a completed baseline.

For offline verification, keep current hardware keys in `enrollment/` and the retired records from each operation in a separate `retired/` directory. Each retired filename is the lowercase SHA-256 hex digest of the original node ID in UTF-8 plus `.json`. Keep the retired directory outside runtime mounts. The verifier checks the inventories independently and uses a retired key only for its archived node. It cannot establish authenticity for legacy unsigned events or rule out forgery with a disclosed key. Preserve such records and document those limits. Never put a retired key back in the live directory.

Restrict directory/file access to the authorized recovery operator and required service users. The lab directory's observed Windows ACL permits OWNER RIGHTS, SYSTEM and Administrators only; this does not verify installation ACLs. Checksums establish byte integrity, not encryption or trustworthy custody. Protect off-host copies with the site's approved encryption/key-custody procedure; never place dumps, archives, passwords or key files in source control or shared diagnostic reports.

## Obtain a coherent recovery point

For a planned installation maintenance operation, first obtain separate authorization and identify the exact source database, installation UUID and source/image revisions. Record who may stop writers and approve recovery. Freeze ingestion, watchdog evaluation and operator mutations before capturing exact counts/relationships and external material. Wearables must retain local alarms and unreceipted events while communication is paused; do not assume that pausing the server disables local hazards.

Run PostgreSQL16 tools compatible with the recorded server. Use a protected password file or controlled environment; do not put passwords on the command line or echo environment contents. Produce binary dumps directly to files:

```text
pg_dump --format=custom --file=<new-protected-path>/database.dump --dbname=<explicit-source-database>
pg_dumpall --globals-only --no-role-passwords --file=<new-protected-path>/roles-review.sql
```

Check each exit status and review diagnostics privately. A successful dump command is a backup-creation result only. Do not redirect binary output through PowerShell text pipelines. Compute SHA-256 after the file is complete and record its size, UTC time, PostgreSQL/client versions, encoding/locale, required owners/grants, migrations, installation UUID and source/image hashes. Archive the matching external materials separately, verify that they did not change during capture, and record a file inventory with checksums in protected storage.

The globals file is a review input, not an automatic installation script. Recreate only the roles/tablespaces and privileges required by the application. Avoid copying unrelated cluster accounts or granting superuser merely because the lab source owner had it. Role passwords require separate protected handling; `--no-role-passwords` deliberately omits them.

## Restore into a new target

1. Select a separate, unused target database/server and verify its identity before connecting. Keep the old database, volumes and enrollment material. Refuse occupied targets; do not use `--clean`, `DROP DATABASE`, automatic migrations or bootstrap as a restoration shortcut.
2. Verify the dump/archive checksums against the trusted manifest before restoring or extracting. Extract external files into an exclusively created directory. Reject absolute/escaping paths, links, duplicate names, unexpected members and pre-existing destinations. Verify every extracted file checksum.
3. Create reviewed owner/login roles with the required privileges and protected credentials. Create the new database from `template0`, using the recorded encoding/locale and owner. Install any explicitly recorded extensions/tablespaces before restoration. Do not migrate or bootstrap this target first.
4. Restore the custom archive with strict error handling:

   ```text
   pg_restore --exit-on-error --single-transaction --dbname=<explicit-new-target> <protected-path>/database.dump
   ```

   Run as a reviewed restore administrator capable of assigning the recorded owners. Preserve application ownership/grants. A missing role or other restoration error must fail the operation. Inspect whether the target stayed empty after rollback; do not continue from an unexplained partial restore.
5. Restore the matching application revision and external material. Override only the reviewed destination settings, such as the new database endpoint/name. Preserve the installation UUID, device keys and Django secret. Validate certificate names/chains, local time and service-user filesystem access before enabling traffic.
6. Before starting writers or logging in, compare the exact public table set and all counts, including empty tables; canonical PK-ordered row digests; sequence definitions/last values/`is_called`; schema columns, indexes, owners, grants, constraints and migration history. Verify all FK relationships and representative event/incident/assignment/custody/audit links. Compare original signed-body bytes and their digests and validate enrollment hardware/site/installation binding.
7. PostgreSQL can reparse an equivalent CHECK expression into different cast/array text during dump restoration. Preserve both raw definitions. The verifier must compare canonical PostgreSQL expressions and all validation/deferrability/inheritance flags; it must still reject a genuinely changed allowed value or weaker constraint. Never ignore a constraint mismatch simply because row counts agree.
8. Run application smoke tests only after the untouched restored baseline matches. Confirm session login with CSRF, site/role restrictions, original successful receipt after duplicate signed replay, changed-body conflict rejection without overwrite, and one newly persisted event with correct sequence/relationships. A missing enrollment key must fail closed. Account for expected smoke-test session, security/audit/rejection and operational writes separately from baseline equality.
9. Run readiness and deployment checks against the restored settings. Saved worker snapshots are historical evidence; they do not establish current worker connectivity/progress. Resume workers/devices only within the separately authorized maintenance procedure and after reconciliation.

For the small lab fixture, failing smoke rows roll back together. PostgreSQL sequences can still advance on a rolled-back transaction. A failed drill therefore may require another fresh disposable restore target; do not set sequences backward or overwrite a target to hide a failure.

## Reproduce the isolated software drill

The lab orchestrator is deliberately restricted to named Goal F resources and synthetic material. It checks container identity/labels, private-network membership, no public ports, exact application database settings and installation identity. Application stages mount a frozen allowlist of backend code/public test fixtures, not the repository's operational environment or device-key directories. Child output is retained only as bounded exit/byte-count/digest metadata; stage reports contain controlled diagnostics.

With the separately prepared Goal F lab present, execute one stage at a time:

```text
python tools/verify_pilot_restore.py --stage setup --run
python tools/verify_pilot_restore.py --stage prepare --run
python tools/verify_pilot_restore.py --stage backup --run
python tools/verify_pilot_restore.py --stage restore --run
python tools/verify_pilot_restore.py --stage verify --run
```

The setup creates only `compallete_pilot_f_recovery_source`; the target uses a distinct temporary PostgreSQL cluster and `compallete_pilot_f_recovery_target`. Existing resources/outputs cause refusal. The tool has no production path and never resets a database. Preserve failed outputs; read-only `snapshot`/`compare` stages and separately named outputs support diagnosis without weakening comparison.

The lab deliberately attempts restoration before creating the owner role and verifies transactional rollback, then restores with a least-privileged application owner. It also refuses a corrupt external archive and an occupied target. Public reports contain result metadata; the dump, full baseline, credentials, signed frames and external archive remain below ignored `build/goal-f/recovery`.

## Recovery limits and review

Record backup duration, strict restore duration and time through successful smoke completion. The small representative drill does not measure restoration time for F1's full thirty-day database. Assign actual backup frequency, retention, protected off-host capacity, recovery-point objective and recovery-time objective before release.

A persistence receipt permits devices to clear their retained copy. Restoring a database backup from an earlier time can therefore lose events committed after that backup even if devices behaved correctly. The communication-outage queue guarantee is not zero-loss database disaster recovery. This program does not add continuous WAL/PITR infrastructure; the operating procedure must state and accept the actual recovery point.

Device flash/queue exports need separate custody and hardware verification. A whole-flash archive may contain enrollment secrets and old sequence reservations. It is evidence, not permission to restore stale sequence state onto a running device. Preserve sequence high-water marks and original signed bytes during any separately reviewed hardware recovery.

This procedure follows [PostgreSQL16 SQL backup guidance](https://www.postgresql.org/docs/16/backup-dump.html), [pg_dump](https://www.postgresql.org/docs/16/app-pgdump.html) and [pg_restore](https://www.postgresql.org/docs/16/app-pgrestore.html). Physical/site acceptance and an authorized go/no-go decision remain separate.
