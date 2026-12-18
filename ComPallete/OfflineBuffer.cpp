#include "OfflineBuffer.h"
#include "DeviceTrust.h"
#include "WireAuthentication.h"
#include "NodeConfigManager.h"
#include <LittleFS.h>
#include <algorithm>
#include <esp_heap_caps.h>
namespace {
void increment(uint32_t& value) { if (value != UINT32_MAX) ++value; }
uint32_t bounded(uint64_t value) { return uint32_t(std::min(value, uint64_t(UINT32_MAX))); }
}
OfflineBuffer::OfflineBuffer() : m_store(m_storage, [](const std::string& bytes, char* digest) {
  return WireAuthentication::storageSha256(bytes.data(), bytes.size(), digest);
}) {}
bool OfflineBuffer::begin(size_t ram, size_t priority) {
  if (ram != BUFFER_MAX_RAM_ITEMS || ram != Routine::WearableSlots + Routine::InfrastructureSlots) {
    Serial.println("[BUFFER] Unsupported routine capacity; pilot reservations cannot be reduced implicitly");
    m_retentionFailed = true; return false;
  }
  m_maxRamItems = ram; m_maxFlashItems = priority;
  m_peeked = {};
  if (!m_storage.begin()) { m_retentionFailed = true; return false; }
  m_cutoverBlocked = LittleFS.exists(BUFFER_FLASH_FILE) || LittleFS.exists("/compallette_queue.bak")
    || LittleFS.exists("/compallette_queue.tmp");
  return m_store.begin(DeviceTrust::installation(), priority) && !m_cutoverBlocked;
}
bool OfflineBuffer::identityFor(const String& raw, MessageType type, Retention::Identity& id) {
  StaticJsonDocument<3072> frame, body;
  if (raw.length() == 0 || raw.length() > Retention::MaxFrameBytes
      || deserializeJson(frame, raw, DeserializationOption::NestingLimit(8)) || frame["ver"] != 3
      || !frame["signed_body"].is<const char*>() || !inspectWirePacket(raw, body)) return false;
  const char* owner = body["installation_id"] | "";
  const char* sender = body["sender"] | "";
  const char* kind = body["type"] | "";
  const uint32_t seq = body["seq"] | 0UL;
  if (String(owner) != DeviceTrust::installation() || !*sender || strlen(sender) > 32 || !seq || seq > INT32_MAX
      || (type == MSG_ALERT ? strcmp(kind, "ALERT") : type == MSG_LOCAL_ACK ? strcmp(kind, "LOCAL_ACK") : true)) return false;
  strlcpy(id.installation, owner, sizeof(id.installation)); id.type = uint8_t(type);
  const String logical = String(owner) + "|" + sender + "|" + kind + "|" + String(seq);
  const char* encoded = frame["signed_body"];
  return WireAuthentication::sha256(logical.c_str(), logical.length(), id.key)
    && WireAuthentication::sha256(encoded, strlen(encoded), id.bodyDigest);
}
bool OfflineBuffer::push(const String& raw, MessageType type, bool priority) {
  (void)priority; // Operational safety classification cannot be downgraded by a caller.
  const bool safety = type == MSG_ALERT || type == MSG_LOCAL_ACK;
  const bool routine = type == MSG_TELEMETRY || type == MSG_HEARTBEAT;
  if (raw.length() == 0 || raw.length() > Retention::MaxFrameBytes) {
    if (safety) { m_retentionFailed = true; increment(m_priorityRejected); }
    else if (routine) increment(m_invalidRoutine); else increment(m_controlRejected);
    ++m_totalDropped; return false;
  }
  if (safety) {
    Retention::Identity identity;
    if (m_cutoverBlocked || !identityFor(raw, type, identity)) {
      m_retentionFailed = true; increment(m_priorityRejected); ++m_totalDropped; return false;
    }
    const auto result = m_store.put(identity, std::string(raw.c_str(), raw.length()));
    if (result == Retention::Stored || result == Retention::Duplicate) return true;
    m_retentionFailed = true; increment(m_priorityRejected); ++m_totalDropped;
    Serial.printf("[BUFFER] Priority admission failed; result=%u retained=%u used=%u total=%u\n",
      unsigned(result), unsigned(m_store.count()), unsigned(filesystemUsed()), unsigned(filesystemTotal()));
    return false;
  }
  // Leave heap headroom for priority serialization/storage and timing-critical
  // task/system work. Payload bytes also have an independent 32-KiB hard bound.
  if (ESP.getFreeHeap() < 32768 + raw.length() + 16384
      || heap_caps_get_largest_free_block(MALLOC_CAP_8BIT) < raw.length() + 8192) {
    if (routine) increment(m_heapRejected); else increment(m_controlRejected);
    ++m_totalDropped; return false;
  }
  StaticJsonDocument<3072> body;
  if (!inspectWirePacket(raw, body) || stringToMessageType(body["type"] | "") != type) {
    if (routine) increment(m_invalidRoutine); else increment(m_controlRejected);
    ++m_totalDropped; return false;
  }
  Routine::Identity identity;
  const char* sender = body["sender"] | "";
  if (!*sender || strlen(sender) > 32 || (routine && body["role"] != "WEARABLE"
      && body["role"] != "ANCHOR" && body["role"] != "GATEWAY")) {
    if (routine) increment(m_invalidRoutine); else increment(m_controlRejected);
    ++m_totalDropped; return false;
  }
  strlcpy(identity.sender, sender, sizeof(identity.sender));
  identity.type = uint8_t(type);
  Routine::Order order; order.sequence = body["seq"] | 0UL;
  order.capturedAtMs = body["clock_quality"] == "SIGNED_SYNC" ? (body["captured_at_ms"] | int64_t(0)) : 0;
  const auto traffic = !routine ? Routine::Traffic::Control : body["role"] == "WEARABLE"
    ? Routine::Traffic::Wearable : Routine::Traffic::Infrastructure;
  const auto result = m_routine.put(identity, order, traffic, std::string(raw.c_str(), raw.length()));
  if (result == Routine::Result::Stored || result == Routine::Result::Duplicate) return true;
  ++m_totalDropped;
  return result == Routine::Result::Replaced;
}
bool OfflineBuffer::peek(BufferedItem& out) {
  if (m_cutoverBlocked) return false;
  Retention::Entry entry; std::string wire;
  if (m_store.peek(entry, wire)) {
    out = {}; out.rawJson = wire.c_str(); out.type = MessageType(entry.identity.type);
    out.isPriority = true; out.retainedIdentity = entry.identity;
  } else {
    Routine::Item routine;
    if (!m_routine.peek(routine)) return false;
    out = {}; out.rawJson = routine.raw.c_str(); out.type = MessageType(routine.identity.type);
    out.routineToken = routine.token;
  }
  m_peeked = out; return true;
}
bool OfflineBuffer::peekReady(BufferedItem& out, uint32_t now) {
  if (m_cutoverBlocked) return false;
  Retention::Entry entry; std::string wire;
  if (m_store.peekReady(entry, wire, now)) {
    out = {}; out.rawJson = wire.c_str(); out.type = MessageType(entry.identity.type);
    out.isPriority = true; out.retainedIdentity = entry.identity;
  } else {
    Routine::Item routine;
    if (!m_routine.peekReady(routine, now)) return false;
    out = {}; out.rawJson = routine.raw.c_str(); out.type = MessageType(routine.identity.type);
    out.routineToken = routine.token;
  }
  m_peeked = out; return true;
}
bool OfflineBuffer::removeExact(const BufferedItem& item) {
  if (item.isPriority) {
    if (!m_store.erase(item.retainedIdentity)) return false;
  } else {
    if (!m_routine.erase(item.routineToken)) return false;
  }
  ++m_totalFlushed; return true;
}
bool OfflineBuffer::pop() { return removeExact(m_peeked); }
bool OfflineBuffer::completePersisted(const BufferedItem& item) {
  if (removeExact(item)) return true;
  if (!item.isPriority) return !m_routine.contains(item.routineToken); // A newer coalesced sample survives.
  m_retentionFailed = true;
  // A confirmed remote event no longer occupies the network inflight slot.
  // Preserve its file on cleanup error and retry it after other retained work.
  // Recovery skips confirmed corruption without erasing that evidence.
  m_store.defer(item.retainedIdentity, millis(), DeliveryDeferral::Reason::Timeout);
  return false;
}
void OfflineBuffer::handleRejected(const BufferedItem& item, uint32_t now, bool retryable) {
  if (item.isPriority) {
    m_store.defer(item.retainedIdentity, now,
      retryable ? DeliveryDeferral::Reason::RetryableRejection : DeliveryDeferral::Reason::PermanentRejection);
    return;
  }
  if (retryable) {
    m_routine.defer(item.routineToken, now, DeliveryDeferral::Reason::RetryableRejection);
  } else {
    m_routine.discardRejected(item.routineToken);
  }
}
void OfflineBuffer::deferTimeout(const BufferedItem& item, uint32_t now) {
  if (item.isPriority) {
    m_store.defer(item.retainedIdentity, now, DeliveryDeferral::Reason::Timeout);
  } else {
    m_routine.defer(item.routineToken, now, DeliveryDeferral::Reason::Timeout);
  }
}
void OfflineBuffer::clearTransientDeferrals() {
  m_store.clearTransientDeferrals();
  m_routine.clearTransientDeferrals();
}
bool OfflineBuffer::hasPriorityKey(const char* key) const {
  if (!key) return false;
  Retention::Identity identity;
  for (size_t i = 0; priorityIdentityAt(i, identity); ++i) if (!strcmp(identity.key, key)) return true;
  return false;
}
void OfflineBuffer::refreshPriority() {
  if (m_cutoverBlocked) return;
  Retention::Entry entry; std::string wire;
  m_store.peek(entry, wire); // Bounded recovery/skip; caller rate-limits filesystem work.
}
bool OfflineBuffer::readPriority(const Retention::Identity& id, BufferedItem& out) {
  if (m_cutoverBlocked) return false;
  Retention::Entry entry; std::string wire;
  if (!m_store.get(id, entry, wire)) return false;
  out = {}; out.isPriority = true; out.retainedIdentity = entry.identity;
  out.type = MessageType(entry.identity.type); out.rawJson = wire.c_str(); return true;
}
bool OfflineBuffer::acceptPersistenceReceipt(const String& raw) {
  if (m_cutoverBlocked || !DeviceTrust::ready() || raw.length() > 2048) return false;
  Retention::Identity id;
  {
    StaticJsonDocument<1536> frame, body;
    if (deserializeJson(frame, raw, DeserializationOption::NestingLimit(8))
        || !frame["signed_body"].is<const char*>()) return false;
    const JsonString encoded = frame["signed_body"].as<JsonString>();
    if (encoded.size() > 2048 || deserializeJson(body, encoded.c_str(), encoded.size(), DeserializationOption::NestingLimit(6))) return false;
    const char* digest = body["body_digest"] | "";
    const char* kind = body["event_type"] | "";
    const MessageType type = stringToMessageType(kind);
    if ((type != MSG_ALERT && type != MSG_LOCAL_ACK) || !Receipts::digestValid(digest)
        || !body["seq"].is<uint32_t>()) return false;
    const uint32_t sequence = body["seq"].as<uint32_t>();
    const Receipts::Identity expected{DeviceTrust::installation(), DeviceTrust::hardware(),
      nodeConfigManager.getDeviceId(), kind, digest, sequence};
    // Authenticate purpose and complete device identity before touching storage.
    // No boot/clock requirement: this proves persistence of retained old bytes.
    if (!DeviceTrust::verifyPersistenceReceipt(frame.as<JsonVariantConst>(), expected)) return false;
    id.type = uint8_t(type);
    strlcpy(id.installation, DeviceTrust::installation(), sizeof(id.installation));
    strlcpy(id.bodyDigest, digest, sizeof(id.bodyDigest));
    const String logical = String(expected.installation) + "|" + expected.sender + "|" + kind + "|" + String(sequence);
    if (!WireAuthentication::sha256(logical.c_str(), logical.length(), id.key)) return false;
  } // Keep only owned bounded identity metadata during filesystem validation.
  BufferedItem retained;
  if (!readPriority(id, retained)) return false;
  Retention::Identity decoded;
  if (!identityFor(retained.rawJson, MessageType(id.type), decoded) || strcmp(decoded.key, id.key)
      || strcmp(decoded.bodyDigest, id.bodyDigest)) return false;
  return removeExact(retained);
}
void OfflineBuffer::clear() {
  m_totalDropped = bounded(uint64_t(m_totalDropped) + m_routine.count());
  m_routine.clear();
}
QueueDiagnostics OfflineBuffer::diagnostics() const {
  QueueDiagnostics q; q.available = true;
  const auto& c = m_routine.counters();
  q.priority_count = bounded(m_store.count()); q.priority_bytes = bounded(m_store.bytes());
  q.priority_capacity = bounded(m_maxFlashItems); q.storage_full = isFull(); q.storage_degraded = storageDegraded();
  const size_t total = filesystemTotal(), used = filesystemUsed();
  q.filesystem_known = total > 0 && used <= total;
  if (q.filesystem_known) { q.fs_total_bytes = bounded(total); q.fs_used_bytes = bounded(used); }
  q.temporary_count = bounded(m_store.temporaryCount()); q.corrupt_count = bounded(m_store.corruptCount());
  q.foreign_count = bounded(m_store.foreignCount()); q.routine_coalesced = c.coalesced;
  q.routine_discarded = bounded(uint64_t(c.staleDiscarded) + c.manualDiscarded);
  q.routine_capacity_rejected = c.capacityRejected;
  q.routine_invalid = bounded(uint64_t(c.malformed) + m_invalidRoutine);
  q.routine_memory_rejected = bounded(uint64_t(c.memoryRejected) + m_heapRejected);
  q.routine_rejected = bounded(uint64_t(q.routine_capacity_rejected) + q.routine_invalid
    + q.routine_memory_rejected + c.generationRejected);
  q.control_rejected = bounded(uint64_t(c.controlRejected) + m_controlRejected);
  q.priority_rejected = m_priorityRejected;
  return q;
}
bool OfflineBuffer::archiveForCutover(const String& owner) {
  if (!isFlashAvailable() || !DeviceTrust::ready() || owner != DeviceTrust::installation()
      || m_store.count() || m_store.foreignCount() || m_store.corruptCount()) return false;
  const char* sources[] = {BUFFER_FLASH_FILE, "/compallette_queue.bak", "/compallette_queue.tmp"};
  for (unsigned i = 0; i < 3; ++i) {
    const String destination = String("/queue-precutover-") + String(i) + ".jsonl";
    if (LittleFS.exists(sources[i]) && (LittleFS.exists(destination) || !LittleFS.rename(sources[i], destination))) return false;
  }
  m_cutoverBlocked = false; return true;
}
