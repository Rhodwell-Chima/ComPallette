#pragma once
#include <stddef.h>
#include <stdint.h>
#include <array>
#include <functional>

// Volatile scheduling only. Event bytes/receipts remain in the originating
// durable store. One owner calls ready -> submit -> attempted, even on failure.
class PriorityReplay {
public:
  static constexpr size_t MaxKeys = 12;
  static constexpr uint32_t MinimumAttemptGapMs = 250;
  bool ready(const char* key, uint32_t now);
  void attempted(const char* key, uint32_t now, uint32_t randomUint32);
  void forget(const char* key);
  void retainOnly(const std::function<bool(const char*)>& existingKey);
  size_t count() const;
  uint32_t fullSlotCount() const { return fullSlots; } // Rejected checks/attempts since boot.
  uint32_t invalidKeyCount() const { return invalidKeys; }
private:
  struct Slot {
    char key[65] = {};
    uint32_t attemptedAt = 0, intervalMs = 0;
    uint8_t step = 0;
  };
  std::array<Slot, MaxKeys> slots{};
  uint32_t lastAttempt = 0, fullSlots = 0, invalidKeys = 0;
  bool hasAttempted = false;
  static bool valid(const char*);
  Slot* find(const char*);
  Slot* available();
};
