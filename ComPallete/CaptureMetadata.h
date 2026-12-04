#pragma once
#include <stdint.h>

namespace Observation {
enum class ClockQuality : uint8_t { Unsynchronized, SignedSync };
struct Capture {
  uint64_t uptimeMs = 0;
  int64_t capturedAtMs = 0; // Zero is internal unknown; wire representation is null.
  ClockQuality quality = ClockQuality::Unsynchronized;
  bool frozen = false;
};
struct TrustedClock {
  int64_t epochMs = 0;
  uint64_t synchronizedUptimeMs = 0;
  bool enrolled = false;
};
constexpr uint64_t TrustedClockLifetimeMs = 90000; // Existing policy; no drift-policy expansion.
inline Capture capture(const TrustedClock& clock, uint64_t uptimeMs) {
  Capture result;
  result.uptimeMs = uptimeMs;
  result.frozen = true;
  if (!clock.enrolled || clock.epochMs <= 0 || uptimeMs < clock.synchronizedUptimeMs) return result;
  const uint64_t elapsed = uptimeMs - clock.synchronizedUptimeMs;
  if (elapsed >= TrustedClockLifetimeMs || elapsed > uint64_t(INT64_MAX - clock.epochMs)) return result;
  result.capturedAtMs = clock.epochMs + int64_t(elapsed);
  result.quality = ClockQuality::SignedSync;
  return result;
}
}
