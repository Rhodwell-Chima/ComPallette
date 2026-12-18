#include "PriorityStore.h"
#include "ReceiptValidation.h"
#include <cstring>
#include <algorithm>
#include <limits>

namespace Retention {
namespace {
constexpr size_t Header = 4 + 2 + 37 + 65 + 65 + 65 + 1;
constexpr size_t WorkingMargin = 16 * 1024;
void increment(size_t& value, size_t amount = 1) {
  value += std::min(amount, std::numeric_limits<size_t>::max() - value);
}
bool ends(const std::string& value, const char* suffix) {
  const size_t n = strlen(suffix);
  return value.size() >= n && value.compare(value.size() - n, n, suffix) == 0;
}
}
bool PriorityStore::valid(const Identity& id) {
  return strnlen(id.installation, sizeof(id.installation)) == 36
    && strnlen(id.key, sizeof(id.key)) == 64 && Receipts::digestValid(id.key)
    && strnlen(id.bodyDigest, sizeof(id.bodyDigest)) == 64 && Receipts::digestValid(id.bodyDigest)
    && id.type != 0;
}
bool PriorityStore::same(const Identity& a, const Identity& b) {
  return valid(a) && valid(b) && !strcmp(a.installation, b.installation)
    && !strcmp(a.key, b.key) && !strcmp(a.bodyDigest, b.bodyDigest) && a.type == b.type;
}
std::string PriorityStore::path(const Identity& id) { return std::string("/priority/") + id.key + ".evt"; }
bool PriorityStore::encode(const Identity& id, const std::string& wire, std::string& record) const {
  if (!valid(id) || wire.empty() || wire.size() > MaxFrameBytes) return false;
  record.assign("CPQ1", 4);
  record.push_back(char(wire.size() & 255)); record.push_back(char(wire.size() >> 8));
  record.append(id.installation, sizeof(id.installation));
  record.append(id.key, sizeof(id.key)); record.append(id.bodyDigest, sizeof(id.bodyDigest));
  // Checksum covers metadata as well as exact event bytes.
  const std::string checked = record + char(id.type) + wire;
  char checksum[65] = {};
  if (!hash(checked, checksum) || !Receipts::digestValid(checksum)) return false;
  record.append(checksum, sizeof(checksum)); record.push_back(char(id.type)); record += wire;
  return true;
}
PriorityStore::Decoded PriorityStore::decode(const std::string& record, Entry& entry, std::string& wire) const {
  if (record.size() < Header || record.compare(0, 4, "CPQ1")) return Decoded::Corrupt;
  const auto length = size_t(uint8_t(record[4])) | (size_t(uint8_t(record[5])) << 8);
  if (!length || length > MaxFrameBytes || record.size() != Header + length) return Decoded::Corrupt;
  size_t offset = 6;
  memcpy(entry.identity.installation, record.data() + offset, 37); offset += 37;
  memcpy(entry.identity.key, record.data() + offset, 65); offset += 65;
  memcpy(entry.identity.bodyDigest, record.data() + offset, 65); offset += 65;
  char expected[65]; memcpy(expected, record.data() + offset, 65); offset += 65;
  entry.identity.type = uint8_t(record[offset++]);
  if (!valid(entry.identity) || expected[64] || !Receipts::digestValid(expected)) return Decoded::Corrupt;
  wire.assign(record, offset, length);
  std::string prefix = record.substr(0, offset - 66);
  char actual[65] = {};
  if (!hash(prefix + char(entry.identity.type) + wire, actual) || !Receipts::digestValid(actual))
    return Decoded::HashFailure;
  if (strcmp(expected, actual)) return Decoded::Corrupt;
  entry.wireBytes = uint16_t(length);
  return Decoded::Valid;
}
bool PriorityStore::capacityReady() const {
  if (!initialized || recoveryNeeded || !fs.mounted() || !limit || limit > MaxEvents) return false;
  size_t total, used;
  if (!space(total, used)) return false;
  // Arithmetic screening only; physical capacity and actual per-file overhead
  // remain a release gate. Admission also checks actual free bytes every time.
  return total >= limit * 4096 + ReserveBytes + 2 * WorkingMargin
    && total - used >= ReserveBytes;
}
bool PriorityStore::space(size_t& total, size_t& used) const {
  // Each adapter query can independently fail. Never validate one pair and
  // subtract a later pair: failure sentinels would otherwise wrap size_t.
  total = fs.totalBytes();
  used = fs.usedBytes();
  return total > 0 && used <= total;
}
bool PriorityStore::begin(const std::string& owner, size_t capacity) {
  entries.clear(); corrupt = foreign = 0; failed = false; initialized = false;
  ioFailures = listFailures = temporaryFiles = temporarySize = 0;
  recoveryNeeded = ioDegraded = temporaryComplete = false;
  installation = owner; limit = capacity;
  if (installation.size() != 36 || !limit || limit > MaxEvents || !fs.mounted()) {
    failed = true; return false;
  }
  entries.reserve(limit);
  initialized = true;
  recover();
  return capacityReady();
}
void PriorityStore::ioFailure(bool needsRecovery) {
  increment(ioFailures); ioDegraded = true;
  if (needsRecovery) recoveryNeeded = true;
}
bool PriorityStore::recover() {
  if (!initialized || !fs.mounted()) { ioFailure(); return false; }
  // A bounded metadata copy preserves already-known events if enumeration or
  // reads fail. No payload or unbounded list of failed paths is retained.
  auto previous = entries;
  entries.clear(); corrupt = foreign = temporaryFiles = temporarySize = 0;
  recoveryNeeded = false; temporaryComplete = true;
  const size_t failuresBefore = ioFailures;
  const auto add = [&](const Entry& entry) {
    const auto present = std::find_if(entries.begin(), entries.end(), [&](const Entry& e) {
      return !strcmp(e.identity.key, entry.identity.key);
    });
    if (present != entries.end()) return;
    if (entries.size() >= limit) { failed = true; recoveryNeeded = true; return; }
    entries.push_back(entry);
  };
  const bool listed = fs.list([&](const std::string& file) {
    if (file.compare(0, 10, "/priority/")) return;
    if (ends(file, ".tmp")) {
      increment(temporaryFiles);
      std::string bytes;
      if (fs.read(file, bytes, Header + MaxFrameBytes)) increment(temporarySize, bytes.size());
      else { temporaryComplete = false; ioFailure(); }
      return;
    }
    if (!ends(file, ".evt")) return;
    Entry entry; std::string record, wire;
    if (!fs.read(file, record, Header + MaxFrameBytes)) { ioFailure(); return; }
    const auto decoded = decode(record, entry, wire);
    if (decoded == Decoded::HashFailure) { ioFailure(); return; }
    const auto existing = std::find_if(previous.begin(), previous.end(), [&](const Entry& old) {
      return same(old.identity, entry.identity);
    });
    if (existing != previous.end()) entry.deferral = existing->deferral;
    previous.erase(std::remove_if(previous.begin(), previous.end(), [&](const Entry& old) {
      return path(old.identity) == file;
    }), previous.end());
    if (decoded == Decoded::Corrupt || path(entry.identity) != file) { increment(corrupt); return; }
    if (installation != entry.identity.installation) { increment(foreign); return; }
    add(entry);
  });
  if (!listed) { increment(listFailures); ioFailure(); temporaryComplete = false; }
  if (recoveryNeeded) {
    // Unknown/unreadable records are retried on the next peek. Entries absent
    // from a partial sweep are never silently forgotten or deleted.
    for (const auto& entry : previous) add(entry);
  }
  ioDegraded = ioFailures != failuresBefore;
  return !recoveryNeeded;
}
Result PriorityStore::put(const Identity& id, const std::string& wire) {
  if (!initialized) return Unavailable;
  if (!valid(id) || installation != id.installation || wire.empty() || wire.size() > MaxFrameBytes) return Invalid;
  if (!fs.mounted()) { ioFailure(); return Unavailable; }
  const std::string destination = path(id);
  if (fs.exists(destination)) {
    Entry saved; std::string record, previous;
    if (!fs.read(destination, record, Header + MaxFrameBytes)) { ioFailure(); return IoFailure; }
    const auto decoded = decode(record, saved, previous);
    if (decoded == Decoded::HashFailure) { ioFailure(); return IoFailure; }
    if (decoded == Decoded::Corrupt) { failed = true; recoveryNeeded = true; return IoFailure; }
    if (!same(saved.identity, id) || wire != previous) return Conflict;
    const auto indexed = std::find_if(entries.begin(), entries.end(), [&](const Entry& e) { return same(e.identity, id); });
    if (indexed == entries.end()) {
      if (entries.size() >= limit) return Full;
      entries.push_back(saved); // Reconcile a commit with uncertain final acknowledgement.
    }
    return Duplicate;
  }
  // An incomplete directory/read sweep cannot establish how much of the
  // configured event budget is already occupied. Existing replay stays usable.
  if (recoveryNeeded) return Unavailable;
  if (entries.size() >= limit) return Full;
  size_t total, used;
  if (!space(total, used)) { ioFailure(false); return Unavailable; }
  if (total < limit * 4096 + ReserveBytes + 2 * WorkingMargin
      || total - used < ReserveBytes + WorkingMargin) return Full;
  std::string record;
  if (!encode(id, wire, record)) return Invalid;
  const std::string prefix = std::string("/priority/") + id.key;
  std::string temporary = prefix + ".tmp";
  // Preserve unknown/old interrupted files. Retries use bounded alternative
  // names instead of truncating an orphan to make room for a new write.
  size_t attempt = 0;
  while (fs.exists(temporary) && attempt < MaxEvents) {
    temporary = prefix + "." + std::to_string(++attempt) + ".tmp";
  }
  if (fs.exists(temporary)) return Full;
  if (!fs.write(temporary, record)) { ioFailure(); return IoFailure; }
  std::string readback;
  if (!fs.read(temporary, readback, Header + MaxFrameBytes) || readback != record
      || !fs.rename(temporary, destination)) { ioFailure(); return IoFailure; }
  // Reopen the committed namespace before claiming durable acceptance.
  if (!fs.read(destination, readback, Header + MaxFrameBytes) || readback != record) {
    ioFailure(); return IoFailure;
  }
  Entry entry; entry.identity = id; entry.wireBytes = uint16_t(wire.size());
  entries.push_back(entry);
  if (!space(total, used)) { failed = true; ioFailure(false); }
  else if (total - used < ReserveBytes) failed = true;
  return Stored;
}
bool PriorityStore::peek(Entry& entry, std::string& wire) {
  if (!initialized) return false;
  if (recoveryNeeded) recover(); // At most one recovery sweep per call.
  const size_t attempts = entries.size();
  for (size_t n = 0; n < attempts && !entries.empty(); ++n) {
    std::string record;
    const Entry candidate = entries.front();
    if (!fs.read(path(candidate.identity), record, Header + MaxFrameBytes)) {
      ioFailure();
      std::rotate(entries.begin(), entries.begin() + 1, entries.end());
      continue;
    }
    const auto decoded = decode(record, entry, wire);
    if (decoded == Decoded::HashFailure) {
      ioFailure();
      std::rotate(entries.begin(), entries.begin() + 1, entries.end());
      continue;
    }
    if (decoded == Decoded::Valid && same(candidate.identity, entry.identity)) return true;
    // Only verified bad bytes are removed from the working index, never flash.
    increment(corrupt); failed = true; entries.erase(entries.begin());
  }
  return false;
}
bool PriorityStore::peekReady(Entry& entry, std::string& wire, uint32_t now) {
  if (!initialized) return false;
  if (recoveryNeeded) recover();
  size_t i = 0, remaining = entries.size();
  while (remaining > 0 && i < entries.size()) {
    --remaining;
    if (entries[i].deferral.coolingDown(now)) {
      ++i;
      continue;
    }
    entries[i].deferral.clearIfExpired(now);
    std::string record;
    const Entry candidate = entries[i];
    if (!fs.read(path(candidate.identity), record, Header + MaxFrameBytes)) {
      ioFailure();
      std::rotate(entries.begin() + i, entries.begin() + i + 1, entries.end());
      continue;
    }
    const auto decoded = decode(record, entry, wire);
    if (decoded == Decoded::HashFailure) {
      ioFailure();
      std::rotate(entries.begin() + i, entries.begin() + i + 1, entries.end());
      continue;
    }
    if (decoded == Decoded::Valid && same(candidate.identity, entry.identity)) {
      entry.deferral = candidate.deferral;
      return true;
    }
    increment(corrupt); failed = true; entries.erase(entries.begin() + i);
  }
  return false;
}
bool PriorityStore::erase(const Identity& id) {
  const auto found = std::find_if(entries.begin(), entries.end(), [&](const Entry& e) { return same(e.identity, id); });
  if (found == entries.end()) return false;
  Entry saved; std::string wire;
  if (!get(id, saved, wire)) return false;
  if (!fs.remove(path(id)) || fs.exists(path(id))) { ioFailure(); return false; }
  entries.erase(found); return true;
}
bool PriorityStore::get(const Identity& id, Entry& entry, std::string& wire) {
  if (!initialized || !valid(id) || installation != id.installation) return false;
  std::string record;
  if (!fs.read(path(id), record, Header + MaxFrameBytes)) {
    // A nonexistent lookup is a normal miss; an existing unreadable file needs
    // recovery. exists() alone can never authorize deletion or acceptance.
    if (fs.exists(path(id)) || !fs.mounted()) ioFailure();
    return false;
  }
  const auto decoded = decode(record, entry, wire);
  if (decoded == Decoded::HashFailure) { ioFailure(); return false; }
  if (decoded == Decoded::Corrupt) { failed = true; recoveryNeeded = true; return false; }
  return same(id, entry.identity);
}
void PriorityStore::defer(const Identity& id) {
  if (recoveryNeeded) recover();
  const auto found = std::find_if(entries.begin(), entries.end(), [&](const Entry& entry) {
    return same(entry.identity, id);
  });
  if (found != entries.end()) std::rotate(found, found + 1, entries.end());
}
void PriorityStore::defer(const Identity& id, uint32_t now, DeliveryDeferral::Reason reason) {
  if (recoveryNeeded) recover();
  const auto found = std::find_if(entries.begin(), entries.end(), [&](const Entry& entry) {
    return same(entry.identity, id);
  });
  if (found != entries.end()) {
    found->deferral.arm(now, reason);
    std::rotate(found, found + 1, entries.end());
  }
}
void PriorityStore::clearTransientDeferrals() {
  for (auto& entry : entries) entry.deferral.clearIfTransient();
}
size_t PriorityStore::deferredCount(uint32_t now) const {
  size_t count = 0;
  for (const auto& entry : entries) {
    if (entry.deferral.coolingDown(now)) ++count;
  }
  return count;
}
size_t PriorityStore::bytes() const {
  size_t total = 0; for (const auto& entry : entries) total += Header + entry.wireBytes; return total;
}
}
