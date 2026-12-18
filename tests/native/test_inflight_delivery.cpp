#include "../../ComPallete/InflightDelivery.h"
#include "../../ComPallete/ReceiptValidation.h"
#include <cstdio>
#include <functional>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <vector>

namespace {
#define CHECK(expression) do { if (!(expression)) throw std::runtime_error( \
  std::string(__func__) + ":" + std::to_string(__LINE__) + ": " #expression); } while (false)

// Native substitute for BufferedItem: the production helper owns the same
// complete frame/token/retained-identity snapshot. No Arduino or transport port.
struct Frame {
  std::string raw, digest, installation = "installation", hardware = "hardware", sender = "wearable";
  std::string type = "ALERT";
  uint32_t sequence = 0;
  uint64_t token = 0;
  bool priority = true;
};
struct Proof {
  Frame event;
  bool authenticated = true;
  std::string kind = "PERSISTENCE_RECEIPT", status = "PERSISTED";
};
using Delivery = InflightDelivery<Frame>;
static_assert(!std::is_copy_constructible<Delivery>::value, "Cannot duplicate inflight ownership");
static_assert(!std::is_copy_assignable<Delivery>::value, "Cannot overwrite inflight ownership");
static_assert(std::is_same<decltype(std::declval<Delivery>().current()), const Frame*>::value,
              "Inflight snapshot must be immutable to its owner");

Frame frame(uint32_t sequence, bool priority = true) {
  Frame result;
  result.sequence = sequence; result.token = sequence; result.priority = priority;
  result.type = priority ? "ALERT" : "TELEMETRY";
  result.raw = "  exact signed frame " + std::to_string(sequence) + "\n";
  result.digest = std::string(64, char('a' + sequence % 6));
  return result;
}
Proof proof(const Frame& event) { return {event, true, "PERSISTENCE_RECEIPT", "PERSISTED"}; }
bool matches(const Proof& receipt, const Frame& sent) {
  // MQTT supplies matchesBackendPersistenceReceipt instead. Its purpose/MAC
  // checks remain at that trust boundary; this suite exercises the production
  // state machine with an explicit authentication outcome and real identities.
  const auto identity = [](const Frame& event) {
    return Receipts::Identity{event.installation.c_str(), event.hardware.c_str(), event.sender.c_str(),
      event.type.c_str(), event.digest.c_str(), event.sequence};
  };
  return receipt.authenticated && receipt.kind == "PERSISTENCE_RECEIPT" && receipt.status == "PERSISTED"
    && Receipts::matches(identity(sent), identity(receipt.event));
}
void ignore(const Frame&) {}

void ownedImmutableSnapshotAndOneSlot() {
  Delivery delivery;
  auto a = frame(1); const auto expected = a;
  CHECK(delivery.start(std::move(a)));
  a.raw = "caller reused its frame"; a.token = 99; a.digest.clear();
  CHECK(delivery.current()->raw == expected.raw && delivery.current()->token == expected.token);
  CHECK(delivery.current()->digest == expected.digest);
  auto b = frame(2); const auto bRaw = b.raw;
  CHECK(!delivery.start(std::move(b)) && b.raw == bRaw);
  CHECK(delivery.current()->raw == expected.raw);
}

void priorityArrivalCannotRetargetRoutineReceipt() {
  auto a = frame(1, false), b = frame(2);
  std::vector<Frame> queue{a}; Delivery delivery;
  CHECK(delivery.start(Frame(queue.front()))); delivery.attempted(100);
  queue.insert(queue.begin(), b); // New priority B becomes head while A is sent.
  unsigned completed = 0;
  CHECK(delivery.accept(proof(a), matches, [&](const Frame& sent) {
    CHECK(sent.raw == a.raw && sent.token == a.token && !sent.priority);
    CHECK(queue.front().raw == b.raw); queue.erase(queue.begin() + 1); ++completed;
  }));
  CHECK(completed == 1 && queue.size() == 1 && queue.front().raw == b.raw);
  CHECK(delivery.start(Frame(queue.front())) && delivery.ready(100)); // No five-second success throttle.
}

void incorrectAndUnauthenticatedReceiptsPreserveInflight() {
  const auto a = frame(1); Delivery delivery;
  CHECK(delivery.start(Frame(a))); delivery.attempted(0);
  std::vector<Proof> invalid;
  auto add = [&](const std::function<void(Proof&)>& mutate) { auto p = proof(a); mutate(p); invalid.push_back(p); };
  add([](Proof& p) { p.authenticated = false; });
  add([](Proof& p) { p.kind = "COMMAND_RESULT"; });
  add([](Proof& p) { p.status = "REJECTED"; });
  add([](Proof& p) { p.event.sequence++; });
  add([](Proof& p) { p.event.type = "LOCAL_ACK"; });
  add([](Proof& p) { p.event.digest = std::string(64, 'f'); });
  add([](Proof& p) { p.event.digest = "malformed"; });
  add([](Proof& p) { p.event.installation = "other installation"; });
  add([](Proof& p) { p.event.hardware = "other hardware"; });
  add([](Proof& p) { p.event.sender = "other wearable"; });
  unsigned completed = 0;
  for (const auto& p : invalid) {
    CHECK(!delivery.accept(p, matches, [&](const Frame&) { ++completed; }));
    CHECK(delivery.current()->raw == a.raw && !delivery.ready(4999));
  }
  CHECK(completed == 0 && delivery.accept(proof(a), matches, ignore));
}

void oldDuplicateLateAndUnknownReceiptsCannotCompleteNext() {
  const auto a = frame(1), b = frame(2); Delivery delivery;
  unsigned completions = 0;
  const auto complete = [&](const Frame&) { ++completions; };
  CHECK(!delivery.accept(proof(a), matches, complete)); // Unknown after restart.
  CHECK(delivery.start(Frame(a)));
  CHECK(!delivery.accept(proof(a), matches, complete)); // Not submitted yet.
  delivery.attempted(10);
  CHECK(delivery.accept(proof(a), matches, complete));
  CHECK(!delivery.accept(proof(a), matches, complete)); // Duplicate while idle.
  CHECK(delivery.start(Frame(b))); delivery.attempted(10);
  CHECK(!delivery.accept(proof(a), matches, complete)); // Late A while B inflight.
  CHECK(delivery.current()->raw == b.raw);
  CHECK(delivery.accept(proof(b), matches, complete) && completions == 2);
}

void retryIsExactFiveSecondsIncludingEnqueueFailureAndZeroTick() {
  Delivery delivery;
  CHECK(!delivery.ready(0)); delivery.attempted(0); CHECK(!delivery.current());
  const auto a = frame(1); CHECK(delivery.start(Frame(a)) && delivery.ready(0));
  delivery.attempted(0); // Enqueue failed; timestamp zero is still a real attempt.
  CHECK(!delivery.ready(0) && !delivery.ready(4999) && delivery.ready(5000));
  CHECK(delivery.current()->raw == a.raw && delivery.current()->digest == a.digest);
  delivery.attempted(5017); // Owner records actual time after storage/transport.
  CHECK(!delivery.ready(10016) && delivery.ready(10017));
  // Neither passage of time nor another publication/PUBACK completes delivery.
  CHECK(delivery.current()->sequence == a.sequence);
}

void retryAcrossRolloverAndReconnectKeepsSnapshot() {
  Delivery delivery; const auto a = frame(1);
  CHECK(delivery.start(Frame(a)));
  const uint32_t first = UINT32_MAX - 100;
  delivery.attempted(first);
  CHECK(!delivery.ready(uint32_t(first + 4999)));
  CHECK(delivery.ready(uint32_t(first + 5000)));
  // Reconnect does not start a new frame or replace its identity.
  CHECK(delivery.current()->raw == a.raw);
  delivery.attempted(uint32_t(first + 5000));
  CHECK(!delivery.ready(uint32_t(first + 9999)));
  CHECK(delivery.ready(uint32_t(first + 10000)));
}

void coalescedRoutineTokenNeverDeletesReplacement() {
  const auto a = frame(1, false), replacement = frame(2, false);
  Frame queued = a; Delivery delivery;
  CHECK(delivery.start(Frame(queued))); delivery.attempted(42);
  queued = replacement;
  CHECK(delivery.accept(proof(a), matches, [&](const Frame& sent) {
    CHECK(sent.token == a.token && queued.token != sent.token);
    return false; // Exact routine token already replaced; no deletion permitted.
  }));
  CHECK(!delivery.current() && queued.raw == replacement.raw);
  CHECK(delivery.start(Frame(queued)) && delivery.ready(42));
}

void deferredCleanupCompletesRemoteAndAllowsUnrelatedProgress() {
  const auto a = frame(1), b = frame(2);
  std::vector<Frame> retained{a, b}; Delivery delivery;
  bool degraded = false; unsigned forwards = 0;
  CHECK(delivery.start(Frame(retained.front()))); delivery.attempted(100);
  CHECK(delivery.accept(proof(a), matches, [&](const Frame& sent) {
    CHECK(sent.raw == a.raw && sent.digest == a.digest);
    ++forwards; degraded = true;
    retained.erase(retained.begin()); retained.push_back(a); // Owner defers, preserving A.
    return false;
  }));
  CHECK(degraded && !delivery.current() && retained.size() == 2 && forwards == 1);
  CHECK(!delivery.accept(proof(a), matches, [&](const Frame&) { ++forwards; }));
  CHECK(forwards == 1);
  CHECK(delivery.start(Frame(retained.front())) && delivery.ready(100));
  delivery.attempted(100);
  CHECK(delivery.accept(proof(b), matches, [&](const Frame& sent) {
    CHECK(sent.sequence == b.sequence); ++forwards; retained.erase(retained.begin()); return true;
  }));
  CHECK(retained.size() == 1 && retained.front().raw == a.raw);
  CHECK(delivery.start(Frame(retained.front())) && delivery.ready(100));
  delivery.attempted(100);
  CHECK(delivery.accept(proof(a), matches, [&](const Frame& sent) {
    CHECK(sent.raw == a.raw); ++forwards; retained.clear(); return true;
  }));
  CHECK(retained.empty() && !delivery.current() && forwards == 3);
}

void commandResultRequiresSuccessfulPersistenceAndNonemptyIdentity() {
  struct ResultReceipt { const char* status; const char* id; const char* state; };
  const auto matcher = [](const ResultReceipt& receipt, const Frame& sent) {
    return InflightReceipts::commandResultMatches(receipt.status, receipt.id, receipt.state,
      sent.sender.c_str(), sent.type.c_str());
  };
  auto a = frame(1, false); a.sender = "command-uuid"; a.type = "DEVICE_REJECTED";
  Delivery delivery; CHECK(delivery.start(Frame(a))); delivery.attempted(0);
  unsigned completions = 0;
  const auto complete = [&](const Frame&) { ++completions; };
  const ResultReceipt invalid[] = {
    {"error", "command-uuid", "DEVICE_REJECTED"},
    {"", "command-uuid", "DEVICE_REJECTED"},
    {nullptr, "command-uuid", "DEVICE_REJECTED"},
    {"ok", "", "DEVICE_REJECTED"}, {"ok", nullptr, "DEVICE_REJECTED"},
    {"ok", "command-uuid", ""}, {"ok", "command-uuid", nullptr},
    {"ok", "another-command", "DEVICE_REJECTED"},
    {"ok", "command-uuid", "DEVICE_CONFIRMED"},
  };
  for (const auto& receipt : invalid) CHECK(!delivery.accept(receipt, matcher, complete));
  CHECK(completions == 0 && delivery.current());
  // DEVICE_REJECTED is a valid persisted device outcome when transport status is ok.
  CHECK(delivery.accept(ResultReceipt{"ok", "command-uuid", "DEVICE_REJECTED"}, matcher, complete));
  CHECK(completions == 1 && !delivery.current());
  CHECK(!InflightReceipts::commandResultMatches("ok", "", "", "", ""));
  CHECK(!InflightReceipts::commandResultMatches("ok", "a", "b", nullptr, "b"));
  CHECK(!InflightReceipts::commandResultMatches("ok", "a", "b", "a", nullptr));
}

void rejectionMatchingRequiresInstallationAndExactDigest() {
  const std::string digest(64, 'b');
  const std::string other(64, 'c');
  CHECK(InflightReceipts::rejectionMatches("rejected", "inst-1", digest.c_str(), "inst-1", digest.c_str()));
  CHECK(!InflightReceipts::rejectionMatches("ok", "inst-1", digest.c_str(), "inst-1", digest.c_str()));
  CHECK(!InflightReceipts::rejectionMatches(nullptr, "inst-1", digest.c_str(), "inst-1", digest.c_str()));
  CHECK(!InflightReceipts::rejectionMatches("rejected", "", digest.c_str(), "inst-1", digest.c_str()));
  CHECK(!InflightReceipts::rejectionMatches("rejected", "inst-2", digest.c_str(), "inst-1", digest.c_str()));
  CHECK(!InflightReceipts::rejectionMatches("rejected", "inst-1", other.c_str(), "inst-1", digest.c_str()));
  CHECK(!InflightReceipts::rejectionMatches("rejected", "inst-1", "short", "inst-1", digest.c_str()));
  CHECK(!InflightReceipts::rejectionMatches("rejected", "inst-1", std::string(64, 'A').c_str(), "inst-1", digest.c_str()));

  struct RejectNotice { std::string status, installation, digest; };
  const auto rejectMatcher = [](const RejectNotice& n, const Frame& sent) {
    return InflightReceipts::rejectionMatches(n.status.c_str(), n.installation.c_str(), n.digest.c_str(),
      sent.installation.c_str(), sent.digest.c_str());
  };
  auto f = frame(1);
  Delivery delivery;
  CHECK(delivery.start(Frame(f)));
  unsigned handled = 0;
  // Cannot reject before first attempt.
  CHECK(!delivery.reject(RejectNotice{"rejected", f.installation, f.digest}, rejectMatcher, [&](const Frame&) { ++handled; }));
  delivery.attempted(100);
  // Mismatched rejection preserves inflight.
  CHECK(!delivery.reject(RejectNotice{"rejected", f.installation, other}, rejectMatcher, [&](const Frame&) { ++handled; }));
  CHECK(delivery.current() && handled == 0);
  // Exact rejection clears inflight and invokes handler without persistence completion.
  CHECK(delivery.reject(RejectNotice{"rejected", f.installation, f.digest}, rejectMatcher, [&](const Frame& sent) {
    CHECK(sent.raw == f.raw && sent.digest == f.digest);
    ++handled;
  }));
  CHECK(handled == 1 && !delivery.current());
}

void timeoutYieldAfterThreeAttemptsAcrossRolloverAndReconnectReset() {
  Delivery delivery;
  const auto f = frame(7);
  CHECK(delivery.start(Frame(f)));
  CHECK(delivery.attempts() == 0 && delivery.ready(0) && !delivery.exhausted(0));

  // Attempt 1 at t=0, Attempt 2 at t=5000, Attempt 3 at t=10000 -> yields at t=15000.
  delivery.attempted(0);
  CHECK(delivery.attempts() == 1 && !delivery.ready(4999) && delivery.ready(5000) && !delivery.exhausted(5000));
  delivery.attempted(5000);
  CHECK(delivery.attempts() == 2 && !delivery.ready(9999) && delivery.ready(10000) && !delivery.exhausted(10000));
  delivery.attempted(10000);
  CHECK(delivery.attempts() == 3 && !delivery.exhausted(14999) && !delivery.ready(14999));
  CHECK(delivery.exhausted(15000) && !delivery.ready(15000));

  // Reconnect resets attempt count while preserving snapshot and 5s retry spacing.
  delivery.resetAttempts();
  CHECK(delivery.attempts() == 0 && !delivery.exhausted(15000) && delivery.ready(15000));
  delivery.attempted(15000);
  delivery.attempted(20000);
  delivery.attempted(25000);
  CHECK(!delivery.exhausted(29999) && delivery.exhausted(30000));

  unsigned yielded = 0;
  CHECK(delivery.yield(30000, [&](const Frame& sent) { CHECK(sent.raw == f.raw); ++yielded; }));
  CHECK(yielded == 1 && !delivery.current() && delivery.attempts() == 0);

  // Wrap-safe across UINT32_MAX rollover.
  Delivery rollover;
  CHECK(rollover.start(Frame(f)));
  const uint32_t nearMax = UINT32_MAX - 2000;
  rollover.attempted(nearMax);
  rollover.attempted(uint32_t(nearMax + 5000));
  rollover.attempted(uint32_t(nearMax + 10000));
  CHECK(!rollover.exhausted(uint32_t(nearMax + 14999)));
  CHECK(rollover.exhausted(uint32_t(nearMax + 15000)));
  CHECK(rollover.yield(uint32_t(nearMax + 15000), ignore) && !rollover.current());

  // Explicit reset clears active snapshot.
  CHECK(rollover.start(Frame(f)));
  rollover.reset();
  CHECK(!rollover.current() && !rollover.ready(0) && !rollover.exhausted(0));
}
}

int main() {
  const std::vector<std::pair<const char*, std::function<void()>>> tests = {
    {"one owned immutable snapshot", ownedImmutableSnapshotAndOneSlot},
    {"priority arrival preserves exact routine inflight and immediate progress", priorityArrivalCannotRetargetRoutineReceipt},
    {"forged, malformed and identity-mismatched receipts preserve inflight", incorrectAndUnauthenticatedReceiptsPreserveInflight},
    {"unknown, old, duplicate, late and unsubmitted receipts", oldDuplicateLateAndUnknownReceiptsCannotCompleteNext},
    {"five-second retries including failure, zero tick and actual attempt time", retryIsExactFiveSecondsIncludingEnqueueFailureAndZeroTick},
    {"rollover and reconnect preserve retry identity", retryAcrossRolloverAndReconnectKeepsSnapshot},
    {"coalescing cannot delete newer routine token", coalescedRoutineTokenNeverDeletesReplacement},
    {"cleanup failure preserves record, forwards once and allows progress", deferredCleanupCompletesRemoteAndAllowsUnrelatedProgress},
    {"command results require ok persistence and nonempty exact identity", commandResultRequiresSuccessfulPersistenceAndNonemptyIdentity},
    {"rejection notices match exact installation and frame digest", rejectionMatchingRequiresInstallationAndExactDigest},
    {"timeout yields after 3 attempts across rollover and reconnect reset", timeoutYieldAfterThreeAttemptsAcrossRolloverAndReconnectReset},
  };
  size_t failed = 0;
  for (const auto& test : tests) {
    try { test.second(); std::printf("PASS %s\n", test.first); }
    catch (const std::exception& error) { ++failed; std::fprintf(stderr, "FAIL %s: %s\n", test.first, error.what()); }
  }
  std::printf("Production InflightDelivery: %zu/%zu groups PASS; MQTT/radio/flash NOT RUN\n",
    tests.size() - failed, tests.size());
  return failed ? 1 : 0;
}
