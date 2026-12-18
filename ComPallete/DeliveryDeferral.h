#pragma once
#include <stdint.h>
#include <stddef.h>

// Portable RAM-only deferral and exponential backoff state shared by
// PriorityStore and RoutineStore. Wrap-safe uint32_t millisecond arithmetic.
namespace DeliveryDeferral {
enum class Reason : uint8_t {
  None = 0,
  Timeout,
  RetryableRejection,
  PermanentRejection
};

inline uint32_t backoffMs(Reason reason, uint8_t step) {
  switch (reason) {
    case Reason::Timeout:
      if (step <= 1) return 15000UL;
      if (step == 2) return 30000UL;
      return 60000UL;
    case Reason::RetryableRejection:
      if (step <= 1) return 10000UL;
      if (step == 2) return 20000UL;
      if (step == 3) return 40000UL;
      return 60000UL;
    case Reason::PermanentRejection:
      if (step <= 1) return 60000UL;
      if (step == 2) return 180000UL;
      if (step == 3) return 300000UL;
      return 900000UL;
    case Reason::None:
    default:
      return 0UL;
  }
}

struct State {
  uint32_t atMs = 0, durationMs = 0;
  uint8_t step = 0;
  Reason reason = Reason::None;

  bool coolingDown(uint32_t now) const {
    return durationMs > 0 && uint32_t(now - atMs) < durationMs;
  }

  void clearIfExpired(uint32_t now) {
    if (durationMs > 0 && uint32_t(now - atMs) >= durationMs) {
      durationMs = 0;
    }
  }

  void arm(uint32_t now, Reason nextReason) {
    if (nextReason == Reason::None) {
      *this = {};
      return;
    }
    if (reason != nextReason) {
      reason = nextReason;
      step = 0;
    }
    if (step < 255) {
      ++step;
    }
    atMs = now;
    durationMs = backoffMs(reason, step);
  }

  void clearIfTransient() {
    if (reason == Reason::Timeout) {
      *this = {};
    }
  }
};
}
