#include "../../ComPallete/CaptureMetadata.h"
#include <cassert>
#include <cstdio>

int main() {
  Observation::TrustedClock clock{1700000000000LL, 1000, true};
  const auto event = Observation::capture(clock, 1500);
  assert(event.frozen && event.uptimeMs == 1500 && event.capturedAtMs == 1700000000500LL);
  assert(event.quality == Observation::ClockQuality::SignedSync);
  clock.epochMs += 30000; // A later synchronization cannot rewrite the old event.
  assert(event.capturedAtMs == 1700000000500LL);
  assert(Observation::capture(clock, 90999).quality == Observation::ClockQuality::SignedSync);
  assert(Observation::capture(clock, 91000).quality == Observation::ClockQuality::Unsynchronized);
  assert(Observation::capture(clock, 999).capturedAtMs == 0);
  clock.enrolled = false;
  assert(Observation::capture(clock, 2000).quality == Observation::ClockQuality::Unsynchronized);
  clock = {1700000000000LL, uint64_t(UINT32_MAX) - 10, true};
  const auto rollover = Observation::capture(clock, uint64_t(UINT32_MAX) + 10);
  assert(rollover.capturedAtMs == 1700000000020LL && rollover.uptimeMs > UINT32_MAX);
  clock = {INT64_MAX - 1, 0, true};
  assert(Observation::capture(clock, 2).quality == Observation::ClockQuality::Unsynchronized);
  puts("Production frozen capture metadata, 90-second expiry, overflow and wide-uptime tests passed");
}
