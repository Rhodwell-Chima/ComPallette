#include "RoutineStore.h"
#include <algorithm>
#include <cstring>
#include <limits>
#include <utility>

namespace Routine {
namespace {
void increment(uint32_t& value) {
  if (value != UINT32_MAX) ++value;
}
bool sameOrder(Order a, Order b) {
  return a.sequence == b.sequence && a.capturedAtMs == b.capturedAtMs;
}
bool newer(Order incoming, Order previous) {
  if (incoming.capturedAtMs > 0 && previous.capturedAtMs > 0 &&
      incoming.capturedAtMs != previous.capturedAtMs)
    return incoming.capturedAtMs > previous.capturedAtMs;
  return incoming.sequence > previous.sequence;
}
}
RoutineStore::RoutineStore() = default;
bool RoutineStore::sameSender(const Identity& a, const Identity& b) {
  return !strcmp(a.sender, b.sender);
}
bool RoutineStore::sameKey(const Identity& a, const Identity& b) {
  return a.type == b.type && sameSender(a, b);
}
bool RoutineStore::valid(const Identity& id, Order order, Traffic traffic, const std::string& raw) {
  const size_t length = strnlen(id.sender, sizeof(id.sender));
  if (!length || length == sizeof(id.sender) || raw.empty() || raw.size() > MaxFrameBytes
      || raw.find('\0') != std::string::npos
      || order.capturedAtMs < 0 || order.sequence > INT32_MAX) return false;
  if (traffic == Traffic::Control) return id.type >= 6 && id.type <= 9;
  return (traffic == Traffic::Wearable || traffic == Traffic::Infrastructure)
    && (id.type == 1 || id.type == 2) && order.sequence > 0;
}
Result RoutineStore::reject(Result result, Traffic traffic) {
  if (traffic == Traffic::Control) {
    increment(losses.controlRejected);
    if (result == Result::CapacityRejected) increment(losses.controlCapacityRejected);
    return result;
  }
  switch (result) {
    case Result::StaleDiscarded: increment(losses.staleDiscarded); break;
    case Result::CapacityRejected: increment(losses.capacityRejected); break;
    case Result::MemoryRejected: increment(losses.memoryRejected); break;
    case Result::GenerationExhausted: increment(losses.generationRejected); break;
    default: increment(losses.malformed); break;
  }
  return result;
}
Result RoutineStore::put(Identity id, Order order, Traffic traffic, const std::string& raw) {
  if (!valid(id, order, traffic, raw)) return reject(Result::Malformed, traffic);
  const bool control = traffic == Traffic::Control;
  auto& queue = control ? controls : routine;
  auto found = queue.end();
  if (control) {
    // Exact retries reuse the existing FIFO item/token. Distinct control
    // messages never replace one another, even for the same sender/type.
    found = std::find_if(queue.begin(), queue.end(), [&](const Item& item) {
      return sameKey(id, item.identity) && sameOrder(order, item.order) && raw == item.raw;
    });
    if (found != queue.end()) return Result::Duplicate;
    if (controls.size() >= ControlSlots) return reject(Result::CapacityRejected, traffic);
  } else {
    const auto wrongClass = std::find_if(routine.begin(), routine.end(), [&](const Item& item) {
      return sameSender(id, item.identity) && item.traffic != traffic;
    });
    if (wrongClass != routine.end()) return reject(Result::Malformed, traffic);
    found = std::find_if(routine.begin(), routine.end(), [&](const Item& item) {
      return sameKey(id, item.identity);
    });
    if (found != routine.end()) {
      // One logical sequence cannot silently acquire different event bytes.
      if (order.sequence == found->order.sequence) {
        if (sameOrder(order, found->order) && raw == found->raw) return Result::Duplicate;
        return reject(Result::Malformed, traffic);
      }
      if (!newer(order, found->order)) return reject(Result::StaleDiscarded, traffic);
    } else {
      size_t slots = 0, senders = 0;
      bool known = false;
      for (auto item = routine.begin(); item != routine.end(); ++item) {
        if (item->traffic != traffic) continue;
        ++slots;
        if (sameSender(id, item->identity)) known = true;
        const auto earlier = std::find_if(routine.begin(), item, [&](const Item& other) {
          return other.traffic == traffic && sameSender(other.identity, item->identity);
        });
        if (earlier == item) ++senders;
      }
      const size_t senderLimit = traffic == Traffic::Wearable ? WearableSenders : InfrastructureSenders;
      const size_t slotLimit = traffic == Traffic::Wearable ? WearableSlots : InfrastructureSlots;
      if (slots >= slotLimit || (!known && senders >= senderLimit))
        return reject(Result::CapacityRejected, traffic);
    }
    const size_t retained = routineSize - (found == queue.end() ? 0 : found->raw.size());
    if (raw.size() > MaxRoutineBytes - retained) return reject(Result::MemoryRejected, traffic);
  }
  if (lastGeneration == std::numeric_limits<uint64_t>::max())
    return reject(Result::GenerationExhausted, traffic);
  // Parent checks transient heap margin before admission. Build first, so a
  // rejected replacement never destroys its prior bytes/token. Swap releases
  // oversized old string capacity instead of accumulating hidden payload heap.
  // Origin-only priority buffers never use this store. Allocate the bounded
  // metadata on first actual volatile admission instead of on every device.
  const bool replacing = found != queue.end();
  if (queue.capacity() == 0) queue.reserve(control ? ControlSlots : WearableSlots + InfrastructureSlots);
  Item incoming{id, order, traffic, Token{lastGeneration + 1}, raw, {}};
  if (replacing) {
    if (found->deferral.reason != DeliveryDeferral::Reason::None) {
      incoming.deferral = found->deferral;
    }
    routineSize = routineSize - found->raw.size() + raw.size();
    std::swap(*found, incoming);
    increment(losses.coalesced);
  } else {
    queue.push_back(std::move(incoming));
    if (control) controlSize += raw.size(); else routineSize += raw.size();
  }
  ++lastGeneration;
  return replacing ? Result::Replaced : Result::Stored;
}
bool RoutineStore::peek(Item& item) const {
  if (!controls.empty()) { item = controls.front(); return true; }
  if (!routine.empty()) { item = routine.front(); return true; }
  return false;
}
bool RoutineStore::peekReady(Item& item, uint32_t now) {
  for (auto* queue : {&controls, &routine}) {
    for (auto& entry : *queue) {
      if (entry.deferral.coolingDown(now)) continue;
      entry.deferral.clearIfExpired(now);
      item = entry;
      return true;
    }
  }
  return false;
}
bool RoutineStore::contains(Token token) const {
  if (!token.generation) return false;
  const auto has = [&](const std::vector<Item>& items) {
    return std::any_of(items.begin(), items.end(), [&](const Item& item) {
      return item.token.generation == token.generation;
    });
  };
  return has(routine) || has(controls);
}
bool RoutineStore::erase(Token token) {
  if (!token.generation) return false;
  for (auto* queue : {&controls, &routine}) {
    const auto found = std::find_if(queue->begin(), queue->end(), [&](const Item& item) {
      return item.token.generation == token.generation;
    });
    if (found == queue->end()) continue;
    if (queue == &controls) controlSize -= found->raw.size(); else routineSize -= found->raw.size();
    queue->erase(found);
    return true;
  }
  return false;
}
bool RoutineStore::defer(Token token, uint32_t now, DeliveryDeferral::Reason reason) {
  if (!token.generation) return false;
  for (auto* queue : {&controls, &routine}) {
    const auto found = std::find_if(queue->begin(), queue->end(), [&](const Item& item) {
      return item.token.generation == token.generation;
    });
    if (found == queue->end()) continue;
    found->deferral.arm(now, reason);
    if (queue == &controls && reason == DeliveryDeferral::Reason::RetryableRejection
        && found->deferral.step >= MaxDeferredControlAttempts) {
      controlSize -= found->raw.size();
      queue->erase(found);
      increment(losses.controlRejected);
      return true;
    }
    std::rotate(found, found + 1, queue->end());
    return true;
  }
  return false;
}
bool RoutineStore::discardRejected(Token token) {
  if (!token.generation) return false;
  for (auto* queue : {&controls, &routine}) {
    const auto found = std::find_if(queue->begin(), queue->end(), [&](const Item& item) {
      return item.token.generation == token.generation;
    });
    if (found == queue->end()) continue;
    if (queue == &controls) {
      controlSize -= found->raw.size();
      increment(losses.controlRejected);
    } else {
      routineSize -= found->raw.size();
      increment(losses.manualDiscarded);
    }
    queue->erase(found);
    return true;
  }
  return false;
}
void RoutineStore::clearTransientDeferrals() {
  for (auto* queue : {&controls, &routine}) {
    for (auto& item : *queue) item.deferral.clearIfTransient();
  }
}
size_t RoutineStore::deferredRoutineCount(uint32_t now) const {
  size_t total = 0;
  for (const auto& item : routine) {
    if (item.deferral.coolingDown(now)) ++total;
  }
  return total;
}
size_t RoutineStore::deferredControlCount(uint32_t now) const {
  size_t total = 0;
  for (const auto& item : controls) {
    if (item.deferral.coolingDown(now)) ++total;
  }
  return total;
}
void RoutineStore::clear() {
  for (size_t n = 0; n < routine.size(); ++n) increment(losses.manualDiscarded);
  for (size_t n = 0; n < controls.size(); ++n) increment(losses.controlRejected);
  routine.clear(); controls.clear(); routineSize = controlSize = 0;
}
}
