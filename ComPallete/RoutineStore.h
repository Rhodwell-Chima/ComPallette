#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string>
#include <vector>
#include "DeliveryDeferral.h"

// Application-task-owned, volatile storage. Caller validates wire contents and
// enrollment. No filesystem, clock service, authentication or priority events.
namespace Routine {
constexpr size_t MaxFrameBytes = 2048;
constexpr size_t MaxRoutineBytes = 32 * 1024;
constexpr size_t WearableSenders = 10, InfrastructureSenders = 15;
constexpr size_t WearableSlots = 20, InfrastructureSlots = 30, ControlSlots = 8;
constexpr size_t MaxControlBytes = ControlSlots * MaxFrameBytes;
static constexpr uint8_t MaxDeferredControlAttempts = 7;
enum class Traffic { Wearable, Infrastructure, Control };
enum class Result {
  Stored, Replaced, Duplicate, StaleDiscarded, CapacityRejected, Malformed,
  MemoryRejected, GenerationExhausted
};
struct Identity { char sender[33] = {}; uint8_t type = 0; };
struct Order { uint32_t sequence = 0; int64_t capturedAtMs = 0; };
struct Token { uint64_t generation = 0; };
struct Item {
  Identity identity;
  Order order;
  Traffic traffic = Traffic::Wearable;
  Token token;
  std::string raw;
  DeliveryDeferral::State deferral;
};
struct Counters {
  uint32_t coalesced = 0, staleDiscarded = 0, capacityRejected = 0;
  uint32_t malformed = 0, memoryRejected = 0, generationRejected = 0;
  uint32_t manualDiscarded = 0;
  uint32_t controlRejected = 0, controlCapacityRejected = 0;
};
class RoutineStore {
public:
  RoutineStore();
  Result put(Identity, Order, Traffic, const std::string&);
  bool peek(Item&) const; // Control FIFO first; parent serves retained safety first.
  bool peekReady(Item&, uint32_t now);
  bool contains(Token) const;
  bool erase(Token);
  bool defer(Token, uint32_t now, DeliveryDeferral::Reason reason);
  bool discardRejected(Token);
  void clearTransientDeferrals();
  size_t deferredRoutineCount(uint32_t now) const;
  size_t deferredControlCount(uint32_t now) const;
  void clear(); // Counts volatile loss; preserves boot counters and generation.
  size_t count() const { return routine.size() + controls.size(); }
  size_t routineCount() const { return routine.size(); }
  size_t controlCount() const { return controls.size(); }
  size_t bytes() const { return routineSize + controlSize; }
  size_t routineBytes() const { return routineSize; }
  size_t controlBytes() const { return controlSize; }
  uint32_t controlRejected() const { return losses.controlRejected; }
  const Counters& counters() const { return losses; }
private:
  std::vector<Item> routine, controls;
  size_t routineSize = 0, controlSize = 0;
  uint64_t lastGeneration = 0;
  Counters losses;
  static bool sameSender(const Identity&, const Identity&);
  static bool sameKey(const Identity&, const Identity&);
  static bool valid(const Identity&, Order, Traffic, const std::string&);
  Result reject(Result, Traffic);
  // Test access changes only bounded-counter/exhaustion starting conditions;
  // it adds no runtime setter or test-specific production behavior.
  friend struct RoutineStoreTestAccess;
};
}
