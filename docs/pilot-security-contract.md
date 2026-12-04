# Bounded-pilot security and identity contract

This contract is the C1 decision record for source `9c7f93eaca3c869927417b80a13f4b5613d03a9f` plus the sequential pilot working-tree increments. It freezes the intended C2–D4 boundary. It does not claim that those pending tasks already exist. No key, installation, database or hardware is changed by this record.

## Authorities and identities

| Identity | Authority and purpose | Must not mean |
| --- | --- | --- |
| Installation UUID | Protected enrollment plus the installation database; rejects another installation's traffic | Permission to import an old queue into a fresh database |
| Hardware ID | Registered `Node.hardware_id` and that site's protected 256-bit enrollment key | A caller-selected logical sender |
| Logical sender/node | Commissioned, active node in the gateway's permitted site/organisation | The forwarding gateway or the currently assigned person |
| Gateway | Active registration, individual transport credentials, TLS and topic ACL | The originating device's event identity |
| Boot nonce | Provenance, counter scope and signed control targeting | A fresh deduplication namespace |
| Event sequence | Originating device's reserved NVS sequence, 1–2,147,483,647 | A counter that can restart after reboot or key rotation |
| Operator | Authenticated user plus server-enforced site capability | A device's physical acknowledgement |

Logical uniqueness stays `(node, event_type, sequence)` inside the installation database. Neither gateway nor boot nonce participates. One event relayed by two authorized gateways is one event. The signed-body digest distinguishes identical replay from changed content using an existing identity. Changed content must conflict without overwriting the original (C3).

`NodeConfigManager::nextSequence` already reserves 256 values in separate `compseq` NVS before returning a value. Boot skips any unused reservation. Allocation fails with zero if storage/reservation/exhaustion fails; zero cannot identify an accepted event. Configuration/setup resets do not clear this namespace. Ordinary credential rotation must preserve it. Installation changes, hardware replacement and queue archival require the separate maintenance procedure; never repair these by silently resetting counters.

## Threats and required controls

| Threat | Required boundary/control | Goal C software checkpoint |
| --- | --- | --- |
| Unauthorized/revoked gateway | Per-gateway authentication, TLS, narrow Mosquitto ACL and live database revocation checks | Existing; current regression checks cover application authorization. Physical TLS/ACL delivery remains a bench gate. |
| Spoofed enrolled sender | C2 exact-byte HMAC using its registered hardware/site key; bind signed sender, hardware, role and installation to the registered node | C2 automated positive/negative controls PASS; physical delivery NOT RUN. |
| Modified operational data | Verify the MAC over the exact UTF-8 body before authoritative normalization/persistence | C2 automated checks PASS; outer routing cannot override signed values. |
| Replayed/changed event identity | Database uniqueness, node locking, digest comparison and repeat persistence receipt | C3 PostgreSQL duplicate, conflict, concurrency and commit/publication checks PASS. |
| Delayed but valid event presented as current | Frozen capture metadata, trustworthy age checks and separate receipt time | C4 implementation/evidence in the current register; physical clock/replay checks NOT RUN. |
| Forged persistence receipt | Device verifies an event-specific HMAC receipt, installation/hardware/sender/type/sequence/digest; gateway accepts backend receipts only through its authorized transport | C3 verification helper tests/builds PASS; D4 forwarding and durable deletion pending. |
| Expired/replayed control | Signed target hardware and boot nonce, fresh time challenge, expiry and command journal | Existing control path; preserve fail-closed unknown-clock behavior. |
| Queue saturation or loss | Durable admission boundary, bounded capacity, reserve, protected retained records and visible degradation | Pending D1–D4. No unlimited-event-storm guarantee. |

The backend is authoritative for accepted operational records and projections. Gateways may inspect bounded untrusted routing fields to schedule/forward opaque bytes; this is not device authentication or permission to create records. Device events use their own key, not a gateway key. A valid key for one enrolled device must not authenticate another sender or another site's hardware.

The protocol uses symmetric HMAC. The device and backend both hold the device secret; this does not provide non-repudiation or protection against that device's key being compromised. HMAC does not encrypt sensor data. Preserve the existing protected transport and local secret-storage procedures. No new key-sharing service, PKI, OTA or infrastructure is introduced.

Radio adjacency and anchor reports remain evidence with practical limits. A signed wearable report authenticates the reporter; it does not by itself establish adversarial RF ranging or prove another transmitter's physical position. C4 must qualify direct-anchor claims against registered stationary infrastructure, site/zone and trustworthy observation age. Do not label unauthenticated outer fields, unqualified claims, relay membership or stale observations as current presence. Physical coverage/body-shielding/site tests remain mandatory; no hostile-radio-location guarantee is made.

## Wire, receipts and maintenance invariants

- C2 introduces an outer v3 frame with hardware routing ID, exact `signed_body` string and HMAC-SHA256 MAC. The body repeats its protected identities and carries operational type, sequence, capture metadata, payload and available anchor evidence. Complete frames are at most 2,048 UTF-8 bytes. HTTP and MQTT use one normalization path.
- Production pilot ingestion requires signed v3 operational traffic. Old v1/v2 fixtures require an explicit isolated development/test selection. Commissioning/time/control validation remains a distinct path and cannot become an unsigned operational bypass.
- MQTT topic prefix `compallette/v1/gateways/<id>/` is a transport namespace; it does not select the operational wire version. Preserve its per-gateway ACLs.
- Successful persistence receipts are emitted only after the outer database transaction commits. Receipt loss causes identical replay and another successful receipt. Rejection and successful persistence are separate outcomes.
- Device receipts remain verifiable after ordinary reboot for an already retained event: match the event's identity and digest rather than requiring the device's new boot nonce. Control commands retain boot targeting and expiry.
- An event's bytes, capture metadata and digest freeze on creation/admission and remain unchanged during retries. An old event must not be re-signed into a new event to bypass deduplication.
- Drain/export and protect old queues before separately authorized credential/site/installation changes. A new key cannot automatically validate queued bytes signed with a replaced key. Preserve old coherent database/enrollment/application materials for rollback.

## Capability review framework

[NIST IR 8259A](https://csrc.nist.gov/pubs/ir/8259/a/final) is a design review framework here, not certification. The following mapping describes project work and outstanding checks:

| NIST capability | Project review point |
| --- | --- |
| Device Identification | Hardware/logical/site binding and persistent event identity (C1/C2). |
| Device Configuration | Validated local commissioning and protected enrollment; maintenance authorization (E1/F4). |
| Data Protection | Exact-byte event/receipt authentication, TLS and protected backups (C2/C3/E2/F2). |
| Logical Access to Interfaces | Per-gateway ACLs, site capabilities, HTTPS and bounded login protection (E2/E3). |
| Software Update | Controlled, separately authorized maintenance and coherent rollback; OTA remains excluded (F4). |
| Cybersecurity State Awareness | Degraded sensing/storage/trust/worker evidence exposed to authorized operators (B3/B5/E4–E6). |

Source inspection and the separately indexed automated tests/builds establish their recorded software behavior only. Physical NVS, ESP32 cryptographic execution, radio delivery, TLS distribution, receipt forwarding, storage durability and field security retain their own open evidence gates.
