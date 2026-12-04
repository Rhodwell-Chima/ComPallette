#include "../../ComPallete/SamplingSchedule.h"
#include "../../ComPallete/SafetyLogic.h"
#include <assert.h>
#include <stdio.h>

int main() {
  Safety::SamplingSchedule cadence;
  Safety::FallDetector detector(0.5f, 2.6f, 1500);
  unsigned detected = 0;
  for (uint32_t now = 0; now <= 6000; now += 20) {
    assert(!cadence.observe(now));
    const float acceleration = now == 100 ? 0.2f : now == 200 ? 3.0f : 1.0f;
    detected += detector.update(now, acceleration);
  }
  assert(detected == 1); // Continuous 50 Hz acquisition, independent of telemetry.
  assert(cadence.maxGap() == 20 && cadence.missedDeadlines() == 0);
  assert(cadence.observe(6100)); // A stalled owner must be visible.
  assert(cadence.missedDeadlines() == 1 && cadence.maxGap() == 100);
  Safety::SamplingSchedule rollover;
  assert(!rollover.observe(UINT32_MAX - 9));
  assert(!rollover.observe(10));
  assert(rollover.maxGap() == 20);
  assert(!rollover.observe(50)); // Exactly 40 ms is the bench limit.
  assert(rollover.observe(91));
  assert(rollover.missedDeadlines() == 1);
  puts("Sampling cadence and realistic fall-sequence tests passed");
}
