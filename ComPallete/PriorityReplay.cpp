#include "PriorityReplay.h"
#include <cstring>

namespace {
void increment(uint32_t& value) { if (value != UINT32_MAX) ++value; }
constexpr uint32_t Intervals[] = {1000, 2000, 4000, 8000, 16000, 30000};
constexpr uint8_t LastStep = sizeof(Intervals) / sizeof(Intervals[0]) - 1;
}
bool PriorityReplay::valid(const char* key) {
  if (!key || strnlen(key, 65) != 64) return false;
  for (size_t n = 0; n < 64; ++n)
    if (!((key[n] >= '0' && key[n] <= '9') || (key[n] >= 'a' && key[n] <= 'f'))) return false;
  return true;
}
PriorityReplay::Slot* PriorityReplay::find(const char* key) {
  for (auto& slot : slots) if (slot.key[0] && !strcmp(slot.key, key)) return &slot;
  return nullptr;
}
PriorityReplay::Slot* PriorityReplay::available() {
  for (auto& slot : slots) if (!slot.key[0]) return &slot;
  return nullptr;
}
bool PriorityReplay::ready(const char* key, uint32_t now) {
  if (!valid(key)) { increment(invalidKeys); return false; }
  // Unsigned elapsed arithmetic handles millis() rollover. The owner polls
  // during normal operation; no persisted deadline is imported across restart.
  if (hasAttempted && uint32_t(now - lastAttempt) < MinimumAttemptGapMs) return false;
  if (const auto* slot = find(key))
    return uint32_t(now - slot->attemptedAt) >= slot->intervalMs;
  if (!available()) { increment(fullSlots); return false; }
  return true; // An unattempted retained event gets an immediate first attempt.
}
void PriorityReplay::attempted(const char* key, uint32_t now, uint32_t randomUint32) {
  // Submission failure still consumes global airtime and advances backoff.
  lastAttempt = now; hasAttempted = true;
  if (!valid(key)) { increment(invalidKeys); return; }
  auto* slot = find(key);
  if (!slot) {
    slot = available();
    if (!slot) { increment(fullSlots); return; }
    memcpy(slot->key, key, sizeof(slot->key));
  }
  const uint32_t nominal = Intervals[slot->step];
  const uint32_t jitter = nominal / 10;
  slot->intervalMs = nominal - jitter + randomUint32 % (2 * jitter + 1);
  slot->attemptedAt = now;
  if (slot->step < LastStep) ++slot->step;
}
void PriorityReplay::forget(const char* key) {
  if (!valid(key)) return;
  if (auto* slot = find(key)) *slot = {};
  // Receipt/removal must never bypass the global inter-attempt rate limit.
}
void PriorityReplay::retainOnly(const std::function<bool(const char*)>& existingKey) {
  if (!existingKey) return;
  for (auto& slot : slots) if (slot.key[0] && !existingKey(slot.key)) slot = {};
}
size_t PriorityReplay::count() const {
  size_t retained = 0;
  for (const auto& slot : slots) if (slot.key[0]) ++retained;
  return retained;
}
