#pragma once
#include <stdint.h>
#include <string.h>
#include <utility>

namespace InflightReceipts {
inline bool commandResultMatches(const char* status, const char* commandId, const char* receivedState,
                                 const char* expectedId, const char* expectedState) {
  return status && !strcmp(status, "ok") && commandId && *commandId && receivedState && *receivedState
    && expectedId && expectedState && !strcmp(commandId, expectedId) && !strcmp(receivedState, expectedState);
}
}

// Application-task-owned delivery policy. Frame owns its bytes and exact queue
// identity; a queue replacement/priority arrival cannot retarget a receipt.
// Transport acknowledgements never enter this API. The caller supplies the
// authoritative application-receipt matcher (including authentication).
template <typename Frame>
class InflightDelivery {
public:
  static constexpr uint32_t RetryMs = 5000;
  InflightDelivery() = default;
  InflightDelivery(const InflightDelivery&) = delete;
  InflightDelivery& operator=(const InflightDelivery&) = delete;

  bool start(Frame&& frame) {
    if (active_) return false;
    frame_ = std::move(frame);
    active_ = true;
    attempted_ = false;
    return true;
  }
  const Frame* current() const { return active_ ? &frame_ : nullptr; }
  bool ready(uint32_t now) const {
    return active_ && (!attempted_ || uint32_t(now - attemptedAt_) >= RetryMs);
  }
  void attempted(uint32_t now) {
    if (!active_) return;
    attemptedAt_ = now;
    attempted_ = true; // Enqueue failure also obeys the retry interval.
  }
  template <typename Receipt, typename Match, typename Complete>
  bool accept(const Receipt& receipt, Match&& match, Complete&& complete) {
    if (!active_ || !attempted_ || !match(receipt, static_cast<const Frame&>(frame_))) return false;
    // A valid persistence proof completes remote delivery even if exact local
    // cleanup fails. The owner retains/defers that record for duplicate proof.
    // A coalesced routine token similarly cannot remove its newer replacement.
    complete(static_cast<const Frame&>(frame_));
    frame_ = Frame{};
    active_ = false;
    attempted_ = false;
    return true;
  }
private:
  Frame frame_{};
  uint32_t attemptedAt_ = 0;
  bool active_ = false, attempted_ = false;
};
