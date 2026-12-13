# Device trust maintenance

## What persists and why

A normal sketch upload changes the program. With the same partition table and full flash erase disabled, the board keeps the settings and files that identify it. Opening Serial Monitor or restarting the ESP32 should not create a new identity.

| Storage | Purpose | How it changes |
|---|---|---|
| Hardware chip ID | Identifies the physical board across uploads | Read from hardware |
| Node configuration in NVS | Local role, ID, network and commissioning settings | Setup portal or serial settings. `reset` clears this configuration and the local assignment. |
| Separate NVS state | Event sequence reservations and local alarm state | Managed by firmware. Preserved by configuration reset and trust removal. |
| LittleFS | Device signing key, gateway login, CA certificates and retained priority events | Explicit enrollment or file maintenance. `trust-wipe` targets only the two enrollment JSON files. |
| Backend and broker | Authorized devices, key bindings, assignments, events and gateway access | Controlled separately. A local reset cannot end an assignment or revoke a credential. |

The device key signs event bodies so the backend can check the originating device even when a gateway relays them. A gateway also needs its own login to access the broker and backend. A CA certificate lets the board verify its server. The clock used for signed event time and the wall clock used for TLS have separate checks. An unsynchronized clock on an unenrolled board does not explain a missing command argument.

## Start with a read-only check

Connect by private USB at **115200 baud**. Use `status`, `trust` and `buffer`. Record only non-secret diagnostics. Never paste keys, passwords, bundles, raw serial history or flash images into tickets. The serial terminal itself may keep input history. Prefer protected file installation when history and capture cannot be disabled.

| Observation | Meaning and next action |
|---|---|
| Mounted, for example 896 KB total and 8 KB used, both files absent | LittleFS is accessible. There is no local enrollment to wipe. The usage figure alone cannot identify the contents. Check the backend registration and queues first. |
| `trust-init` with no values | Displays role-specific usage without writing. The old generic provisioning error could occur before any file access. |
| `PARTITION_MISSING` or `MOUNT_FAILED` | Check the board profile, actual partition table and image using [SETUP](../SETUP.md#34-check-and-prepare-littlefs-over-usb). Preserve the original flash. No automatic format or fallback to `ffat`. |
| `ALREADY_PRESENT`, invalid file, missing partner or mismatch | Preserve both files. Check hardware ID, installation, site, node ID and role against the approved bundles. Correct local settings first if they are wrong. |
| `QUEUE_PRESENT` or `SCAN_FAILED` | Stop maintenance. Reconcile the in-memory buffer and physical files. A missing or empty index does not prove that flash is empty. |
| Create, write, sync, close, read, verification or removal error | Inspect storage and both file states again. An interrupted operation may have left one file. Do not force replacement. |
| `ENROLLED & ACTIVE` and `READY` | The running firmware loaded trust and the stored files validate locally. Verify clock, server identity, broker login, permissions and a persisted event separately. A restart is required if the files validate but trust is inactive. |

## Deliberate local re-enrollment

1. Take the board out of service with replacement coverage arranged. Before any restart, record buffer status and reconcile outstanding deliveries. Secure a backup and matching, authorized replacement bundles. Follow the [queue reconciliation procedure](pilot-cutover-package.md#queue-export-and-identity-reconciliation) for the board and relevant gateways. Preserve original bytes, sequence state and receipts. Do not re-sign historical events or treat an MQTT acknowledgement as database persistence.
2. If the files are already absent, skip removal. Otherwise run `trust-wipe` to preview. Read the chip ID back from the physical board, then enter `trust-wipe confirm <CHIP_ID>` within 60 seconds using the exact ID. An incorrect or expired confirmation requires a fresh preview. The firmware rechecks queues and stops the gateway before removal. It checks the absence of each file and restarts after a removal attempt. Confirm the result with `trust`. This is file deletion, not a guarantee of physical flash sanitization.
3. Check that CA files, archives and queue evidence remain intact. Any entry under `/priority`, including partial or unrecognized files, blocks removal and new serial enrollment. So do `/compallette_buffer.jsonl`, `/compallette_queue.bak` and `/compallette_queue.tmp`. A legacy `buffer-archive` does not export priority events. Resolve blockers through the existing queue procedure.
4. If settings need changing, enter `setup`, wait for SoftAP mode and set the role and ID. This clears the local commissioning assignment. Verify `trust` shows the expected role, ID and chip. Use `role 2` and `id <REGISTERED_GATEWAY_ID>` for a gateway. Use [SETUP](../SETUP.md#44-configure-network-settings-on-the-gateway-esp32) for network settings. The old `key` and `apikey` commands only report credential availability. Legacy NVS values are ignored.
5. Install the matching protected files. For an already mounted, empty enrollment with the correct `Config.h` defaults for installation, site and NTP, the following are **input shapes only**. Supply real values only through a protected local session. Wearables and anchors use the first line. Gateways use the second line for version 1.

   ```text
   trust-init <64-hex-device-key>
   trust-init <64-hex-device-key> <gateway-credential>
   ```

   The gateway credential must contain 32–63 letters, digits, underscores or hyphens. Enrollment creates new files exclusively and verifies them by reading them back. The gateway file is written first. Success restarts the board. For a different version or configuration, use the original prepared files. Writing a complete LittleFS image replaces the whole partition and requires the separately backed-up, reconciled procedure in SETUP.
6. Verify local trust, clock, CA presence and server acceptance before returning to service. Keep an existing valid identity across ordinary uploads. If a key was exposed, retire it and issue a fresh one through the authorized maintenance workflow.

## Move an assigned wearable to a new gateway

Use this procedure for an active, commissioned physical wearable with a current assignment in the same site. The command preserves the original node ID, role, event links and assignment history. It records the previous hardware ID, ends the assignment with the operator and reason, and creates a separate uncommissioned gateway. Other gateway registrations stay unchanged. It does not upload firmware or activate broker access.

### Prepare the maintenance window

- Verify the physical chip, site, current assignment, replacement coverage and unused gateway ID with the authorized operator. Resolve open alerts and outstanding commands. Reconcile queues **before** retiring the old key. Isolate the board and pause conflicting enrollment and ingestion work. Use a disposable lab board for destructive and power-interruption tests first.
- Take and verify a [coherent recovery set](pilot-backup-restore.md) including protected enrollments. Preserve the original hardware and assignment record, event counts and digests. Check that no other registration, broker user or site requires the proposed ID.
- Stage the updated application image. Inspect `python manage.py migrate --plan` and `python manage.py sqlmigrate mining_api 0016`. During scheduled maintenance on the reviewed 0015 baseline run `python manage.py migrate mining_api 0016`. The nullable column has no default or backfill. PostgreSQL waits up to five seconds for locks within the migration. On timeout, let it roll back and retry in a clear window. Confirm the migration and update **all** API and worker processes before rotating. No old process should be able to ignore the maintenance marker.
- Use an active site operator with `manage_devices`. Prepare a **persistent private** export directory outside the repository and live key store. Restrict access to authorized custodians and the backend service user (UID 10001 in this image). Do not stage in the container's temporary filesystem. The backend mounts the live key directory read-write. The standard maintenance service mounts it read-only.

### Preview, apply and resume

These Bash templates run from the Compose host with the reviewed image and deployment configuration. Set the quoted variables from the verified site record. Use the actual Compose files for that installation. `SOURCE` is the original node ID. `GATEWAY_ID` is the new logical ID. `CHIP` is the six-character uppercase hardware ID.

```bash
manage=(docker compose run --rm --no-deps -v "$PRIVATE_DIR:/private" backend python manage.py)
transition=(repurpose_gateway --actor "$ACTOR" --site "$SITE" --source "$SOURCE"
            --hardware-id "$CHIP" --gateway-id "$GATEWAY_ID")
"${manage[@]}" "${transition[@]}"
```

Preview checks the binding and eligibility and returns `operation_id`, `expected_version` and `assignment`. It makes no reservation or changes. Record these as `OPERATION`, `VERSION` and `ASSIGNMENT` with the exact request and reason. Stop on drift or an unexpected owner. Set `NTP_HOST` to the reachable local time host. Only attest to queue reconciliation after checking the physical evidence.

```bash
"${manage[@]}" "${transition[@]}" --apply --operation-id "$OPERATION" \
  --expected-version "$VERSION" --assignment "$ASSIGNMENT" --reason "$REASON" \
  --ntp-host "$NTP_HOST" --directory /private --queues-reconciled
```

Check the audit entries, ended assignment, historical events and new pending registration. Record the returned numeric `gateway` as `GATEWAY_PK`. The operation directory holds `operation.json`, `retired/<sha256-of-original-node-id>.json` for offline history verification, and `new/device-trust.json` with fresh signing material. Keep the retired key isolated from live authentication and from the device.

**On interruption**, stop traffic and preserve the entire operation directory and live key store. PostgreSQL and the filesystem have separate commit points. A `.<CHIP>.retiring` marker blocks key use during publication. Retry the same apply command with the original UUID, arguments, operator and protected mount. The command verifies staged material and can finish publication without repeating retirement. If files are missing, mismatched or damaged, stop for recovery review. Never manually delete the marker or restore an exposed key to service. Once history exists, the reverse migration refuses to drop the column. Keep the expanded schema and use a compatible application release.

### Prepare credentials and activate

Do not run the new-device registration or `provision_device_trust` steps again. After a successful apply, prepare the gateway credential once in the new directory.

```bash
"${manage[@]}" provision_gateway_credentials prepare --actor "$ACTOR" \
  --gateway "$GATEWAY_PK" --directory "/private/$OPERATION/new"
python tools/install_gateway_broker_password.py \
  --bundle "$PRIVATE_DIR/$OPERATION/new/gateway-credentials.json" \
  --password-file "$MQTT_SECRETS_DIR/passwords"
```

If preparation was interrupted or a bundle already exists, preserve it and reconcile the registration before proceeding. Verify gateway-scoped topic permissions and existing accounts. Coordinate a broker reload or recreation as described in [SETUP](../SETUP.md#43-generate-device-trust--gateway-credentials). Recreating the broker disconnects clients. Confirm other gateways reconnect.

Follow the local procedure above using **only** the new files. Install the matching `mqtt-ca.pem` and, for HTTPS recovery, `http-ca.pem`. Verify the installation, site, role, node, trusted time and CA contents. Put a copy of the broker's public CA certificate at `$PRIVATE_DIR/mqtt-ca.pem` for the verification command. Use a broker certificate hostname reachable from the backend container.

```bash
"${manage[@]}" provision_gateway_credentials activate --actor "$ACTOR" \
  --gateway "$GATEWAY_PK" --directory "/private/$OPERATION/new" \
  --broker-host "$BROKER_HOST" --ca-file /private/mqtt-ca.pem
```

Activation checks the bundle and broker login over TLS. Keep the board isolated on failure. Use `mesh` when ready if configured through serial. Verify a fresh signed heartbeat reaches the new gateway row, duplicate delivery does not create duplicate events, existing gateways remain functional, and the old wearable remains archived with unchanged history. Confirm the cockpit shows the new gateway and the former owner's assignment ended. Capture a new protected recovery set.

## Physical acceptance checks

On disposable hardware, test missing and invalid files, mismatched IDs, failed mount, an interrupted write and removal, wrong and expired confirmations, queues with unindexed entries, and a valid re-enrollment. Check that diagnostics omit secrets. Repeat ten application-only uploads and cold boots with the same partition table and verify the stored identity, CA files, event sequence progression and local alarm behavior. Test offline retention, signed delivery, receipt-based cleanup, gateway topic restrictions and recovery after reconnection. Record actual board, partition table, firmware revision and results. A compile, native filesystem test or broker login alone cannot establish these physical results.
