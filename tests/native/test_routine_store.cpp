#include "../../ComPallete/RoutineStore.h"
#include <cstdio>
#include <cstring>
#include <functional>
#include <limits>
#include <stdexcept>
#include <type_traits>

namespace Routine {
struct RoutineStoreTestAccess {
  static void generation(RoutineStore& store, uint64_t value) { store.lastGeneration = value; }
  static Counters& counters(RoutineStore& store) { return store.losses; }
};
}
using namespace Routine;
namespace {
#define CHECK(expression) do { if (!(expression)) throw std::runtime_error( \
  std::string(__func__) + ":" + std::to_string(__LINE__) + ": " #expression); } while (false)
Identity id(unsigned number, uint8_t type = 2) {
  Identity value{};
  std::snprintf(value.sender, sizeof(value.sender), "NODE-%u", number);
  value.type = type;
  return value;
}
Item head(const RoutineStore& store) {
  Item item; CHECK(store.peek(item)); return item;
}
void fillRoutineBudget(RoutineStore& store) {
  for (unsigned n = 0; n < 16; ++n)
    CHECK(store.put(id(n), {1, 0}, n < 10 ? Traffic::Wearable : Traffic::Infrastructure,
                    std::string(MaxFrameBytes, 'x')) == Result::Stored);
  CHECK(store.routineBytes() == MaxRoutineBytes);
}

void stableTokenAndInflightSnapshot() {
  RoutineStore store;
  CHECK(store.put(id(1), {1, 0}, Traffic::Wearable, "A") == Result::Stored);
  const Item inflight = head(store);
  CHECK(store.contains(inflight.token));
  CHECK(store.put(id(1), {1, 0}, Traffic::Wearable, "A") == Result::Duplicate);
  CHECK(head(store).token.generation == inflight.token.generation);
  CHECK(store.put(id(1), {2, 0}, Traffic::Wearable, "A-new") == Result::Replaced);
  const Item latest = head(store);
  CHECK(!store.contains(inflight.token) && store.contains(latest.token));
  CHECK(!store.erase(inflight.token));
  CHECK(head(store).raw == "A-new" && inflight.raw == "A");
  CHECK(latest.token.generation > inflight.token.generation);
  CHECK(store.erase(latest.token) && !store.erase(latest.token));
  CHECK(store.put(id(1), {3, 0}, Traffic::Wearable, "next") == Result::Stored);
  CHECK(head(store).token.generation > latest.token.generation);
  CHECK(!store.contains({0}) && !store.erase({0}));
  CHECK(store.counters().coalesced == 1 && store.count() == 1);
}

void reservedIdentityAndTypeSlots() {
  RoutineStore store;
  for (unsigned n = 0; n < 10; ++n)
    CHECK(store.put(id(n), {1, 0}, Traffic::Wearable, "t") == Result::Stored);
  for (unsigned n = 10; n < 25; ++n)
    CHECK(store.put(id(n), {1, 0}, Traffic::Infrastructure, "t") == Result::Stored);
  CHECK(store.put(id(100), {1, 0}, Traffic::Wearable, "extra") == Result::CapacityRejected);
  CHECK(store.put(id(101), {1, 0}, Traffic::Infrastructure, "extra") == Result::CapacityRejected);
  for (unsigned n = 0; n < 25; ++n)
    CHECK(store.put(id(n, 1), {2, 0}, n < 10 ? Traffic::Wearable : Traffic::Infrastructure, "h") == Result::Stored);
  CHECK(store.routineCount() == 50 && store.count() == 50 && store.bytes() == 50);
  CHECK(store.counters().capacityRejected == 2 && store.controlRejected() == 0);
  CHECK(store.put(id(0), {3, 0}, Traffic::Infrastructure, "role confusion") == Result::Malformed);
  CHECK(store.count() == 50);
}

void identitySlotsReclaimedAfterLastItem() {
  RoutineStore store;
  CHECK(store.put(id(0), {1, 0}, Traffic::Wearable, "t") == Result::Stored);
  const auto telemetry = head(store).token;
  CHECK(store.put(id(0, 1), {2, 0}, Traffic::Wearable, "h") == Result::Stored);
  for (unsigned n = 1; n < 10; ++n)
    CHECK(store.put(id(n), {1, 0}, Traffic::Wearable, "t") == Result::Stored);
  CHECK(store.erase(telemetry));
  const auto heartbeat = head(store).token;
  CHECK(store.put(id(10), {1, 0}, Traffic::Wearable, "new") == Result::CapacityRejected);
  CHECK(store.erase(heartbeat));
  CHECK(store.put(id(10), {1, 0}, Traffic::Wearable, "new") == Result::Stored);
  // Churn through 25 more senders; quota tracks retained identities, not every
  // sender that has existed since boot. Drain at each turnover.
  while (store.count()) CHECK(store.erase(head(store).token));
  for (unsigned n = 30; n < 55; ++n) {
    CHECK(store.put(id(n), {1, 0}, Traffic::Wearable, "x") == Result::Stored);
    CHECK(store.erase(head(store).token));
  }
  CHECK(store.count() == 0 && store.bytes() == 0);
}

void payloadBudgetAndReplacementDelta() {
  RoutineStore store; fillRoutineBudget(store);
  CHECK(store.put(id(30), {1, 0}, Traffic::Infrastructure, "x") == Result::MemoryRejected);
  const auto original = head(store);
  CHECK(store.put(id(0), {2, 0}, Traffic::Wearable, std::string(MaxFrameBytes, 'y')) == Result::Replaced);
  CHECK(store.routineBytes() == MaxRoutineBytes && !store.contains(original.token));
  CHECK(store.put(id(0), {3, 0}, Traffic::Wearable, std::string(1024, 'z')) == Result::Replaced);
  CHECK(store.routineBytes() == MaxRoutineBytes - 1024);
  const auto smaller = head(store);
  CHECK(store.put(id(30), {1, 0}, Traffic::Infrastructure, std::string(1024, 'n')) == Result::Stored);
  CHECK(store.put(id(0), {4, 0}, Traffic::Wearable, std::string(MaxFrameBytes, 'q')) == Result::MemoryRejected);
  CHECK(store.contains(smaller.token) && head(store).raw == smaller.raw);
  CHECK(store.routineBytes() == MaxRoutineBytes && store.counters().memoryRejected == 2);
}

void controlFifoSeparateBudgetAndCounters() {
  RoutineStore store; fillRoutineBudget(store);
  for (unsigned n = 0; n < 8; ++n)
    CHECK(store.put(id(n, uint8_t(6 + n % 4)), {n, 0}, Traffic::Control,
                    std::string(MaxFrameBytes, char('a' + n))) == Result::Stored);
  const auto first = head(store);
  CHECK(first.traffic == Traffic::Control && first.raw[0] == 'a');
  CHECK(store.controlBytes() == MaxControlBytes && store.controlCount() == ControlSlots);
  CHECK(store.bytes() == MaxRoutineBytes + MaxControlBytes);
  CHECK(store.put(first.identity, first.order, Traffic::Control, first.raw) == Result::Duplicate);
  CHECK(head(store).token.generation == first.token.generation);
  CHECK(store.put(id(99, 9), {1, 0}, Traffic::Control, "overflow") == Result::CapacityRejected);
  CHECK(store.counters().capacityRejected == 0 && store.controlRejected() == 1);
  CHECK(store.counters().controlCapacityRejected == 1);
  for (unsigned n = 0; n < 8; ++n) {
    const auto current = head(store);
    CHECK(current.traffic == Traffic::Control && current.raw[0] == char('a' + n));
    CHECK(store.erase(current.token));
  }
  CHECK(store.controlBytes() == 0 && head(store).traffic != Traffic::Control);
  CHECK(store.routineBytes() == MaxRoutineBytes);
}

void knownCaptureOrderingAndUnknownFallback() {
  RoutineStore store;
  CHECK(store.put(id(1), {10, 10000}, Traffic::Wearable, "fresh") == Result::Stored);
  const auto initial = head(store).token;
  CHECK(store.put(id(1), {11, 9000}, Traffic::Wearable, "older capture") == Result::StaleDiscarded);
  CHECK(store.contains(initial));
  CHECK(store.put(id(1), {9, 11000}, Traffic::Wearable, "newer capture") == Result::Replaced);
  CHECK(store.put(id(1), {10, 11000}, Traffic::Wearable, "tie higher seq") == Result::Replaced);
  CHECK(store.put(id(1), {11, 0}, Traffic::Wearable, "unknown higher seq") == Result::Replaced);
  CHECK(store.put(id(1), {10, 12000}, Traffic::Wearable, "known lower seq") == Result::StaleDiscarded);
  CHECK(store.put(id(1), {12, 0}, Traffic::Wearable, "unknown newer") == Result::Replaced);
  const auto current = head(store);
  CHECK(store.put(id(1), {12, 0}, Traffic::Wearable, "changed bytes") == Result::Malformed);
  CHECK(store.put(id(1), {12, 15000}, Traffic::Wearable, current.raw) == Result::Malformed);
  CHECK(store.contains(current.token) && head(store).raw == current.raw);
  CHECK(store.counters().staleDiscarded == 2 && store.counters().malformed == 2);
  CHECK(store.counters().coalesced == 4);
}

void distinctControlsNeverCoalesce() {
  RoutineStore store;
  CHECK(store.put(id(1, 9), {1, 0}, Traffic::Control, "first result") == Result::Stored);
  const auto first = head(store);
  CHECK(store.put(id(1, 9), {2, 0}, Traffic::Control, "second result") == Result::Stored);
  CHECK(store.controlCount() == 2 && head(store).token.generation == first.token.generation);
  CHECK(store.put(id(1, 9), {3, -1}, Traffic::Control, "negative clock") == Result::Malformed);
  CHECK(store.put(id(1, 9), {3, 0}, Traffic::Control, std::string(MaxFrameBytes + 1, 'x')) == Result::Malformed);
  CHECK(store.controlRejected() == 2 && store.counters().malformed == 0);
  CHECK(store.erase(first.token));
  const auto second = head(store);
  CHECK(second.raw == "second result" && second.token.generation > first.token.generation);
  CHECK(!store.contains(first.token) && store.contains(second.token));
  CHECK(store.counters().coalesced == 0 && store.counters().controlCapacityRejected == 0);
}

void malformedInputsAndSafetyTypesRejected() {
  RoutineStore store;
  Identity empty{}; empty.type = 2;
  CHECK(store.put(empty, {1, 0}, Traffic::Wearable, "x") == Result::Malformed);
  auto unterminated = id(1); std::memset(unterminated.sender, 'x', sizeof(unterminated.sender));
  CHECK(store.put(unterminated, {1, 0}, Traffic::Wearable, "x") == Result::Malformed);
  CHECK(store.put(id(1), {0, 0}, Traffic::Wearable, "x") == Result::Malformed);
  CHECK(store.put(id(1), {UINT32_MAX, 0}, Traffic::Wearable, "x") == Result::Malformed);
  CHECK(store.put(id(1), {1, -1}, Traffic::Wearable, "x") == Result::Malformed);
  CHECK(store.put(id(1), {1, 0}, Traffic::Wearable, "") == Result::Malformed);
  CHECK(store.put(id(1), {1, 0}, Traffic::Wearable, std::string(2049, 'x')) == Result::Malformed);
  CHECK(store.put(id(1), {1, 0}, Traffic::Wearable, std::string("a\0b", 3)) == Result::Malformed);
  CHECK(store.put(id(1), {1, 0}, static_cast<Traffic>(99), "x") == Result::Malformed);
  for (uint8_t type : {uint8_t(0), uint8_t(3), uint8_t(4), uint8_t(5), uint8_t(10)}) {
    CHECK(store.put(id(1, type), {1, 0}, Traffic::Wearable, "x") == Result::Malformed);
    CHECK(store.put(id(1, type), {1, 0}, Traffic::Control, "x") == Result::Malformed);
  }
  CHECK(store.count() == 0 && store.bytes() == 0);
  CHECK(store.controlRejected() == 5 && store.counters().malformed == 14);
  CHECK(store.counters().capacityRejected == 0 && store.counters().controlCapacityRejected == 0);
  auto longest = id(1); std::memset(longest.sender, 'n', 32); longest.sender[32] = 0;
  CHECK(store.put(longest, {INT32_MAX, 0}, Traffic::Infrastructure, "valid") == Result::Stored);
}

void clearPreservesCountersAndTokenGeneration() {
  RoutineStore store;
  CHECK(store.put(id(1), {1, 0}, Traffic::Wearable, "a") == Result::Stored);
  const auto old = head(store).token;
  CHECK(store.put(id(1), {2, 0}, Traffic::Wearable, "b") == Result::Replaced);
  const auto routine = head(store).token;
  CHECK(store.put(id(1, 9), {1, 0}, Traffic::Control, "c") == Result::Stored);
  const auto control = head(store).token;
  store.clear();
  CHECK(store.count() == 0 && store.bytes() == 0);
  CHECK(!store.contains(old) && !store.contains(routine) && !store.contains(control));
  CHECK(!store.erase(control));
  CHECK(store.counters().coalesced == 1 && store.counters().manualDiscarded == 1);
  CHECK(store.controlRejected() == 1 && store.counters().controlCapacityRejected == 0);
  store.clear();
  CHECK(store.controlRejected() == 1 && store.counters().manualDiscarded == 1);
  CHECK(store.put(id(1), {3, 0}, Traffic::Wearable, "d") == Result::Stored);
  CHECK(head(store).token.generation > control.generation);
  RoutineStore reboot;
  CHECK(reboot.count() == 0 && reboot.counters().coalesced == 0);
}

void generationExhaustionFailsClosed() {
  RoutineStore store;
  RoutineStoreTestAccess::generation(store, UINT64_MAX - 1);
  CHECK(store.put(id(1), {1, 0}, Traffic::Wearable, "last token") == Result::Stored);
  const auto last = head(store);
  CHECK(last.token.generation == UINT64_MAX && store.contains(last.token));
  CHECK(store.put(id(1), {1, 0}, Traffic::Wearable, last.raw) == Result::Duplicate);
  CHECK(store.put(id(1), {2, 0}, Traffic::Wearable, "replacement") == Result::GenerationExhausted);
  CHECK(store.put(id(2), {1, 0}, Traffic::Wearable, "new") == Result::GenerationExhausted);
  CHECK(store.put(id(1, 9), {1, 0}, Traffic::Control, "control") == Result::GenerationExhausted);
  CHECK(store.count() == 1 && head(store).raw == last.raw && store.contains(last.token));
  CHECK(store.counters().generationRejected == 2 && store.controlRejected() == 1);
  store.clear();
  CHECK(store.put(id(1), {1, 0}, Traffic::Wearable, "after clear") == Result::GenerationExhausted);
  CHECK(store.count() == 0 && !store.contains({0}));
}

void countersSaturateWithoutWrap() {
  static_assert(std::is_same<decltype(Counters{}.coalesced), uint32_t>::value, "32-bit wire counters");
  RoutineStore store;
  auto& counters = RoutineStoreTestAccess::counters(store);
  counters.coalesced = counters.staleDiscarded = counters.capacityRejected = UINT32_MAX - 1;
  counters.malformed = counters.manualDiscarded = UINT32_MAX - 1;
  CHECK(store.put(id(0), {1, 0}, Traffic::Wearable, "a") == Result::Stored);
  for (unsigned seq : {2u, 3u})
    CHECK(store.put(id(0), {seq, 0}, Traffic::Wearable, "b") == Result::Replaced);
  for (unsigned n = 1; n < 10; ++n)
    CHECK(store.put(id(n), {1, 0}, Traffic::Wearable, "a") == Result::Stored);
  for (unsigned repeat = 0; repeat < 2; ++repeat) {
    CHECK(store.put(id(0), {1, 0}, Traffic::Wearable, "old") == Result::StaleDiscarded);
    CHECK(store.put(id(20), {1, 0}, Traffic::Wearable, "extra") == Result::CapacityRejected);
    CHECK(store.put(id(0), {4, -1}, Traffic::Wearable, "invalid") == Result::Malformed);
  }
  store.clear();
  CHECK(counters.coalesced == UINT32_MAX && counters.staleDiscarded == UINT32_MAX);
  CHECK(counters.capacityRejected == UINT32_MAX && counters.malformed == UINT32_MAX);
  CHECK(counters.manualDiscarded == UINT32_MAX);
  RoutineStore memory; fillRoutineBudget(memory);
  RoutineStoreTestAccess::counters(memory).memoryRejected = UINT32_MAX - 1;
  for (unsigned n = 0; n < 2; ++n)
    CHECK(memory.put(id(30), {1, 0}, Traffic::Infrastructure, "x") == Result::MemoryRejected);
  CHECK(memory.counters().memoryRejected == UINT32_MAX);
  RoutineStore control;
  for (unsigned n = 0; n < 8; ++n)
    CHECK(control.put(id(n, 9), {1, 0}, Traffic::Control, "x") == Result::Stored);
  auto& controlCounters = RoutineStoreTestAccess::counters(control);
  controlCounters.controlRejected = controlCounters.controlCapacityRejected = UINT32_MAX - 1;
  for (unsigned n = 0; n < 2; ++n)
    CHECK(control.put(id(30, 9), {1, 0}, Traffic::Control, "x") == Result::CapacityRejected);
  control.clear();
  CHECK(control.controlRejected() == UINT32_MAX && controlCounters.controlCapacityRejected == UINT32_MAX);
  RoutineStore exhausted; RoutineStoreTestAccess::generation(exhausted, UINT64_MAX);
  RoutineStoreTestAccess::counters(exhausted).generationRejected = UINT32_MAX - 1;
  for (unsigned n = 0; n < 2; ++n)
    CHECK(exhausted.put(id(1), {1, 0}, Traffic::Wearable, "x") == Result::GenerationExhausted);
  CHECK(exhausted.counters().generationRejected == UINT32_MAX);
}

void deferralFallthroughCoalescingAndControlCap() {
  RoutineStore store;
  CHECK(store.put(id(1, 9), {1, 0}, Traffic::Control, "ctrl-1") == Result::Stored);
  CHECK(store.put(id(2, 2), {1, 0}, Traffic::Wearable, "wear-1") == Result::Stored);
  CHECK(store.put(id(3, 1), {1, 0}, Traffic::Infrastructure, "gw-hb-1") == Result::Stored);

  Item picked;
  CHECK(store.peekReady(picked, 1000) && picked.raw == "ctrl-1");
  const Token ctrlToken = picked.token;
  // Deferring ctrl-1 falls through to wear-1; deferring wear-1 falls through to gw-hb-1.
  CHECK(store.defer(ctrlToken, 1000, DeliveryDeferral::Reason::RetryableRejection)); // 10s
  CHECK(store.deferredControlCount(1000) == 1);
  CHECK(store.peekReady(picked, 1000) && picked.raw == "wear-1");
  const Token wearToken = picked.token;
  CHECK(store.defer(wearToken, 1000, DeliveryDeferral::Reason::RetryableRejection)); // 10s
  CHECK(store.deferredRoutineCount(1000) == 1);
  CHECK(store.peekReady(picked, 1000) && picked.raw == "gw-hb-1");

  // Coalescing wear-1 preserves active deferral while updating payload/token.
  CHECK(store.put(id(2, 2), {2, 0}, Traffic::Wearable, "wear-2") == Result::Replaced);
  CHECK(!store.defer(wearToken, 2000, DeliveryDeferral::Reason::Timeout)); // Stale token ignored.
  CHECK(!store.discardRejected(wearToken)); // Stale token cannot delete newer replacement.
  CHECK(store.deferredRoutineCount(2000) == 1); // Coalesced replacement keeps cooldown.
  CHECK(store.peekReady(picked, 2000) && picked.raw == "gw-hb-1");

  // Permanent rejection discards exact token cleanly.
  CHECK(store.discardRejected(picked.token));
  CHECK(store.counters().manualDiscarded == 1);
  CHECK(!store.peekReady(picked, 5000)); // ctrl-1 and wear-2 both cooling down until 11000.

  // At t=11000 both become ready; ctrl-1 wins Control-first priority.
  CHECK(store.peekReady(picked, 11000) && picked.raw == "ctrl-1");
  CHECK(store.peekReady(picked, 11000) && picked.raw == "ctrl-1");

  // Escalate ctrl-1 across MaxDeferredControlAttempts (7) RetryableRejections -> auto-evicted.
  for (uint8_t step = 2; step < MaxDeferredControlAttempts; ++step) {
    CHECK(store.defer(ctrlToken, 11000 + step, DeliveryDeferral::Reason::RetryableRejection));
    CHECK(store.contains(ctrlToken));
  }
  CHECK(store.defer(ctrlToken, 20000, DeliveryDeferral::Reason::RetryableRejection));
  CHECK(!store.contains(ctrlToken) && store.controlCount() == 0 && store.controlRejected() == 1);

  // clearTransientDeferrals clears Timeout without touching RetryableRejection.
  CHECK(store.put(id(4, 1), {1, 0}, Traffic::Infrastructure, "gw-hb-2") == Result::Stored);
  CHECK(store.peekReady(picked, 20000) && picked.raw == "wear-2");
  const Token wear2 = picked.token;
  CHECK(store.defer(wear2, 20000, DeliveryDeferral::Reason::RetryableRejection));
  CHECK(store.peekReady(picked, 20000) && picked.raw == "gw-hb-2");
  CHECK(store.defer(picked.token, 20000, DeliveryDeferral::Reason::Timeout));
  store.clearTransientDeferrals();
  CHECK(store.deferredRoutineCount(20000) == 1);
  CHECK(store.peekReady(picked, 20000) && picked.raw == "gw-hb-2");
}
}

int main() {
  const std::vector<std::pair<const char*, std::function<void()>>> tests = {
    {"exact tokens protect coalesced inflight replacement", stableTokenAndInflightSnapshot},
    {"reserved 20/30 slots and 10/15 identity quotas", reservedIdentityAndTypeSlots},
    {"last-item removal reclaims sender quota", identitySlotsReclaimedAfterLastItem},
    {"32-KiB budget and safe replacement delta", payloadBudgetAndReplacementDelta},
    {"separate 8-control FIFO/budget/rejection counters", controlFifoSeparateBudgetAndCounters},
    {"capture ordering and sequence fallback", knownCaptureOrderingAndUnknownFallback},
    {"distinct same-key controls remain FIFO without coalescing", distinctControlsNeverCoalesce},
    {"malformed and priority types cannot enter", malformedInputsAndSafetyTypesRejected},
    {"clear preserves counters and token generation", clearPreservesCountersAndTokenGeneration},
    {"generation exhaustion rejects without token reuse", generationExhaustionFailsClosed},
    {"all loss counters saturate at uint32 maximum", countersSaturateWithoutWrap},
    {"deferral fallthrough, coalescing preservation, and control cap", deferralFallthroughCoalescingAndControlCap},
  };
  size_t failed = 0;
  for (const auto& test : tests) {
    try { test.second(); std::printf("PASS %s\n", test.first); }
    catch (const std::exception& error) {
      ++failed; std::fprintf(stderr, "FAIL %s: %s\n", test.first, error.what());
    }
  }
  std::printf("Production RoutineStore: %zu/%zu groups PASS; MCU heap/transport integration NOT RUN\n",
              tests.size() - failed, tests.size());
  return failed ? 1 : 0;
}
