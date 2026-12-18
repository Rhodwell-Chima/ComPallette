#pragma once
#include <stdint.h>
#include <string.h>
#include <utility>
#include "ReceiptValidation.h"

namespace InflightReceipts {
inline bool commandResultMatches(const char* status, const char* commandId, const char* receivedState,
                                 const char* expectedId, const char* expectedState) {
  return status && !strcmp(status, "ok") && commandId && *commandId && receivedState && *receivedState
    && expectedId && expectedState && !strcmp(commandId, expectedId) && !strcmp(receivedState, expectedState);
}
inline bool rejectionMatches(const char* status, const char* installationId, const char* frameDigest,
                             const char* expectedInstallation, const char* expectedDigest) {
  return status && !strcmp(status, "rejected")
    && installationId && *installationId && expectedInstallation && *expectedInstallation
    && !strcmp(installationId, expectedInstallation)
    && Receipts::digestValid(frameDigest) && Receipts::digestValid(expectedDigest)
    && !strcmp(frameDigest, expectedDigest);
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
  static constexpr uint8_t MaxAttemptsBeforeYield = 3;
  InflightDelivery() = default;
  InflightDelivery(const InflightDelivery&) = delete;
  InflightDelivery& operator=(const InflightDelivery&) = delete;

  bool start(Frame&& frame) {
    if (active_) return false;
    frame_ = std::move(frame);
    active_ = true;
    attempted_ = false;
    attempts_ = 0;
    return true;
  }
  const Frame* current() const { return active_ ? &frame_ : nullptr; }
  uint8_t attempts() const { return attempts_; }
  bool exhausted(uint32_t now) const {
    return active_ && attempted_ && attempts_ >= MaxAttemptsBeforeYield && uint32_t(now - attemptedAt_) >= RetryMs;
  }
  bool ready(uint32_t now) const {
    return active_ && !exhausted(now) && (!attempted_ || uint32_t(now - attemptedAt_) >= RetryMs);
  }
  void attempted(uint32_t now) {
    if (!active_) return;
    attemptedAt_ = now;
    attempted_ = true; // Enqueue failure also obeys the retry interval.
    if (attempts_ < 255) ++attempts_;
  }
  void resetAttempts() { attempts_ = 0; }
  void reset() {
    frame_ = Frame{};
    attemptedAt_ = 0;
    active_ = false;
    attempted_ = false;
    attempts_ = 0;
  }
  template <typename Receipt, typename Match, typename Complete>
  bool accept(const Receipt& receipt, Match&& match, Complete&& complete) {
    if (!active_ || !attempted_ || !match(receipt, static_cast<const Frame&>(frame_))) return false;
    // A valid persistence proof completes remote delivery even if exact local
    // cleanup fails. The owner retains/defers that record for duplicate proof.
    // A coalesced routine token similarly cannot remove its newer replacement.
    complete(static_cast<const Frame&>(frame_));
    reset();
    return true;
  }
  template <typename Receipt, typename Match, typename Handle>
  bool reject(const Receipt& receipt, Match&& match, Handle&& handle) {
    if (!active_ || !attempted_ || !match(receipt, static_cast<const Frame&>(frame_))) return false;
    handle(static_cast<const Frame&>(frame_));
    reset();
    return true;
  }
  template <typename Handle>
  bool yield(uint32_t now, Handle&& handle) {
    if (!exhausted(now)) return false;
    handle(static_cast<const Frame&>(frame_));
    reset();
    return true;
  }
private:
  Frame frame_{};
  uint32_t attemptedAt_ = 0;
  uint8_t attempts_ = 0;
  bool active_ = false, attempted_ = false;
};
