#pragma once
#include <stdint.h>
#include <stddef.h>
#include <functional>
#include <string>
#include <vector>
#include "DeliveryDeferral.h"

// Portable production commit/recovery policy. The ESP32 adapter checks every
// write, fsync and close; tests inject failures at this same boundary.
namespace Retention {
constexpr size_t MaxFrameBytes = 2048, MaxEvents = 120, ReserveBytes = 128 * 1024;
struct Identity {
  char installation[37] = {}, key[65] = {}, bodyDigest[65] = {};
  uint8_t type = 0;
};
struct Entry {
  Identity identity;
  uint16_t wireBytes = 0;
  DeliveryDeferral::State deferral;
};
enum Result { Stored, Duplicate, Full, Unavailable, Conflict, Invalid, IoFailure, NotFound };
using HashFunction = std::function<bool(const std::string&, char*)>;
class Storage {
public:
  virtual ~Storage() = default;
  virtual bool mounted() const = 0;
  virtual size_t totalBytes() const = 0;
  virtual size_t usedBytes() const = 0;
  // True only after clean EOF. Partial enumeration must return false.
  virtual bool list(std::function<void(const std::string&)>) = 0;
  virtual bool read(const std::string&, std::string&, size_t maximum) = 0;
  virtual bool write(const std::string&, const std::string&) = 0;
  virtual bool rename(const std::string&, const std::string&) = 0;
  virtual bool remove(const std::string&) = 0;
  virtual bool exists(const std::string&) = 0;
};
class PriorityStore {
public:
  PriorityStore(Storage& storage, HashFunction hash) : fs(storage), hash(hash) {}
  bool begin(const std::string& installation, size_t capacity);
  Result put(const Identity&, const std::string& wire);
  bool peek(Entry&, std::string& wire);
  bool peekReady(Entry&, std::string& wire, uint32_t now);
  bool get(const Identity&, Entry&, std::string& wire);
  bool identityAt(size_t index, Identity& id) const {
    if (index >= entries.size()) return false;
    id = entries[index].identity; return true;
  }
  bool erase(const Identity& matching);
  void defer(const Identity&);
  void defer(const Identity&, uint32_t now, DeliveryDeferral::Reason reason);
  void clearTransientDeferrals();
  size_t deferredCount(uint32_t now) const;
  size_t count() const { return entries.size(); }
  size_t bytes() const;
  size_t corruptCount() const { return corrupt; }
  size_t foreignCount() const { return foreign; }
  size_t ioFailureCount() const { return ioFailures; } // Since begin; not corrupt files.
  size_t listFailureCount() const { return listFailures; }
  bool recoveryPending() const { return recoveryNeeded; }
  size_t temporaryCount() const { return temporaryFiles; }
  size_t temporaryBytes() const { return temporarySize; } // Known bytes; see completeness.
  bool temporaryBytesComplete() const { return temporaryComplete && !recoveryNeeded; }
  bool degraded() const {
    return failed || ioDegraded || corrupt || foreign || temporaryFiles ||
      entries.size() >= limit || !capacityReady();
  }
  bool capacityReady() const;
private:
  Storage& fs;
  HashFunction hash;
  std::string installation;
  std::vector<Entry> entries;
  size_t limit = 0, corrupt = 0, foreign = 0;
  bool failed = false, initialized = false;
  size_t ioFailures = 0, listFailures = 0, temporaryFiles = 0, temporarySize = 0;
  bool recoveryNeeded = false, ioDegraded = false, temporaryComplete = false;
  enum class Decoded { Valid, Corrupt, HashFailure };
  static bool valid(const Identity&);
  static bool same(const Identity&, const Identity&);
  static std::string path(const Identity&);
  Decoded decode(const std::string& record, Entry&, std::string& wire) const;
  bool encode(const Identity&, const std::string& wire, std::string& record) const;
  bool recover();
  bool space(size_t& total, size_t& used) const;
  void ioFailure(bool needsRecovery = true);
};
}
