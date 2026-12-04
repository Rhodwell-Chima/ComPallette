#pragma once
#include <stdint.h>

// Used by the real sensor task and host tests. All differences are unsigned,
// including uptime rollover. Wall clock and transport never drive sampling.
namespace Safety {
class SamplingSchedule {
 public:
  static constexpr uint32_t PeriodMs = 20;
  bool observe(uint32_t now) {
    if (!started_) { started_ = true; last_ = now; return false; }
    const uint32_t gap = now - last_;
    last_ = now;
    if (gap > maxGap_) maxGap_ = gap;
    if (gap > PeriodMs) ++lateCycles_;
    if (gap > 2 * PeriodMs) { ++missedDeadlines_; return true; }
    return false;
  }
  uint32_t maxGap() const { return maxGap_; }
  uint32_t lateCycles() const { return lateCycles_; }
  uint32_t missedDeadlines() const { return missedDeadlines_; }
 private:
  bool started_ = false;
  uint32_t last_ = 0, maxGap_ = 0, lateCycles_ = 0, missedDeadlines_ = 0;
};
}
