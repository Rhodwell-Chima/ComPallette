#include "../../ComPallete/PriorityReplay.h"
#include <cstdio>
#include <cstring>
#include <map>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <vector>

namespace {
#define CHECK(expression) do { if (!(expression)) throw std::runtime_error( \
  std::string(__func__) + ":" + std::to_string(__LINE__) + ": " #expression); } while (false)
std::string key(unsigned number) {
  char result[65];
  std::snprintf(result, sizeof(result), "%064x", number + 1);
  return result;
}

void immediateThenExponentialWithBoundedJitter() {
  const uint32_t nominal[] = {1000, 2000, 4000, 8000, 16000, 30000, 30000, 30000};
  for (unsigned mode = 0; mode < 3; ++mode) {
    PriorityReplay replay;
    const auto event = key(0);
    uint32_t now = 0;
    CHECK(replay.ready(event.c_str(), now));
    for (uint32_t interval : nominal) {
      const uint32_t jitter = interval / 10;
      const uint32_t random = mode == 0 ? 0 : mode == 1 ? jitter : 2 * jitter;
      const uint32_t expected = mode == 0 ? interval - jitter : mode == 1 ? interval : interval + jitter;
      replay.attempted(event.c_str(), now, random);
      CHECK(!replay.ready(event.c_str(), now));
      CHECK(!replay.ready(event.c_str(), now + expected - 1));
      CHECK(replay.ready(event.c_str(), now + expected));
      now += expected;
      CHECK(replay.count() == 1);
    }
  }
}

void failedMeshAttemptsStillConsumeGlobalGap() {
  PriorityReplay replay;
  const auto a = key(0), b = key(1);
  CHECK(replay.ready(a.c_str(), 0));
  // Fake failed mesh submission: attempted() is called regardless of outcome.
  replay.attempted(a.c_str(), 0, 0);
  CHECK(!replay.ready(b.c_str(), 0));
  CHECK(!replay.ready(b.c_str(), 249));
  CHECK(replay.ready(b.c_str(), 250));
  replay.attempted(b.c_str(), 250, UINT32_MAX);
  CHECK(!replay.ready(key(2).c_str(), 499));
  CHECK(replay.ready(key(2).c_str(), 500));
  CHECK(!replay.ready(a.c_str(), 899));
  CHECK(replay.ready(a.c_str(), 900));
}

void ownsKeysAndRejectsMalformedBeforeCopy() {
  PriorityReplay replay;
  const auto original = key(0);
  char callerBuffer[65]; std::strcpy(callerBuffer, original.c_str());
  replay.attempted(callerBuffer, 0, 0);
  callerBuffer[0] = 'f';
  CHECK(!replay.ready(original.c_str(), 899));
  CHECK(replay.ready(callerBuffer, 250)); // A different, untracked valid key.
  CHECK(replay.count() == 1);
  const std::vector<std::string> invalid = {
    "", std::string(63, 'a'), std::string(65, 'a'), std::string(64, 'g'), std::string(64, 'A')
  };
  for (const auto& value : invalid) CHECK(!replay.ready(value.c_str(), 1000));
  CHECK(!replay.ready(nullptr, 1000));
  char unterminated[65]; std::memset(unterminated, 'a', sizeof(unterminated));
  CHECK(!replay.ready(unterminated, 1000));
  CHECK(replay.invalidKeyCount() == 7 && replay.count() == 1);
  replay.forget(unterminated); replay.forget(nullptr);
  CHECK(replay.count() == 1);
  replay.forget(original.c_str()); CHECK(replay.count() == 0);
}

void boundedSlotsAndRetirementKeepGlobalRate() {
  PriorityReplay replay;
  for (unsigned n = 0; n < PriorityReplay::MaxKeys; ++n) {
    const uint32_t now = n * 250;
    CHECK(replay.ready(key(n).c_str(), now));
    replay.attempted(key(n).c_str(), now, 0);
  }
  CHECK(replay.count() == 12);
  const auto extra = key(12);
  CHECK(!replay.ready(extra.c_str(), 3000));
  CHECK(replay.fullSlotCount() == 1);
  replay.attempted(extra.c_str(), 3000, 0); // Misuse still cannot exceed bounded metadata.
  CHECK(replay.fullSlotCount() == 2 && replay.count() == 12);
  replay.forget(key(0).c_str());
  CHECK(!replay.ready(extra.c_str(), 3249));
  CHECK(replay.ready(extra.c_str(), 3250));
  replay.attempted(extra.c_str(), 3250, 0);
  size_t checked = 0;
  replay.retainOnly([&](const char* event) { ++checked; return extra == event; });
  CHECK(checked == 12 && replay.count() == 1);
  replay.retainOnly({}); CHECK(replay.count() == 1); // Missing predicate cannot discard state.
  CHECK(!replay.ready(key(13).c_str(), 3499));
  CHECK(replay.ready(key(13).c_str(), 3500));
}

void restartAndForgetNeverDeleteDurableBytes() {
  // Fixture represents the externally owned durable event store. This proves
  // scheduler ownership boundaries; it is not a flash/recovery implementation.
  std::map<std::string, std::string> persisted;
  persisted[key(0)] = std::string(2048, 'a');
  persisted[key(1)] = std::string(2048, 'b');
  const auto original = persisted;
  PriorityReplay before;
  before.attempted(key(0).c_str(), 1000, 0);
  CHECK(!before.ready(key(0).c_str(), 1250));
  PriorityReplay reboot;
  CHECK(reboot.ready(key(0).c_str(), 0));
  reboot.attempted(key(0).c_str(), 0, 0);
  reboot.forget(key(0).c_str());
  CHECK(!reboot.ready(key(1).c_str(), 249));
  CHECK(reboot.ready(key(1).c_str(), 250));
  reboot.attempted(key(1).c_str(), 250, 0);
  reboot.retainOnly([](const char*) { return false; });
  CHECK(reboot.count() == 0 && persisted == original);
  CHECK(!reboot.ready(key(0).c_str(), 499));
  CHECK(reboot.ready(key(0).c_str(), 500));
}

void millisRolloverPreservesRetryAndGlobalGap() {
  PriorityReplay replay;
  const auto event = key(0), another = key(1);
  const uint32_t start = UINT32_MAX - 100;
  CHECK(replay.ready(event.c_str(), start));
  replay.attempted(event.c_str(), start, 100); // Exactly 1,000 ms.
  CHECK(!replay.ready(another.c_str(), uint32_t(start + 249)));
  CHECK(replay.ready(another.c_str(), uint32_t(start + 250)));
  CHECK(!replay.ready(event.c_str(), uint32_t(start + 999)));
  CHECK(replay.ready(event.c_str(), uint32_t(start + 1000)));
  const uint32_t second = uint32_t(start + 1000);
  replay.attempted(event.c_str(), second, 200); // Exactly 2,000 ms after rollover.
  CHECK(!replay.ready(event.c_str(), uint32_t(second + 1999)));
  CHECK(replay.ready(event.c_str(), uint32_t(second + 2000)));
}

void thirtyMinuteNoNetworkSimulation() {
  PriorityReplay replay;
  std::map<std::string, std::string> persisted;
  for (unsigned n = 0; n < 12; ++n) persisted[key(n)] = std::string(2048, char('a' + n));
  const auto original = persisted;
  std::array<uint64_t, 12> previous{};
  std::array<unsigned, 12> counts{};
  size_t cursor = 0;
  uint32_t random = 42;
  uint64_t last = 0;
  bool sent = false;
  const uint32_t start = UINT32_MAX - 10000; // Cross rollover during the outage.
  for (uint64_t elapsed = 0; elapsed <= 30 * 60 * 1000; elapsed += 25) {
    const uint32_t now = uint32_t(uint64_t(start) + elapsed);
    // Owner rotates its retained-event iteration; scheduler imposes rate and
    // event backoff. Every fake submit fails; no receipt authorizes deletion.
    for (size_t offset = 0; offset < 12; ++offset) {
      const size_t n = (cursor + offset) % 12;
      const auto event = key(unsigned(n));
      if (!replay.ready(event.c_str(), now)) continue;
      if (sent) CHECK(elapsed - last >= PriorityReplay::MinimumAttemptGapMs);
      if (counts[n]) {
        const unsigned stage = counts[n] - 1;
        const uint32_t nominal = stage < 5 ? uint32_t(1000U << stage) : 30000;
        const auto gap = elapsed - previous[n];
        CHECK(gap >= nominal - nominal / 10);
        CHECK(gap <= nominal + nominal / 10 + 12 * 250 + 25);
      } else CHECK(elapsed <= 12 * 250);
      random = random * 1664525U + 1013904223U;
      replay.attempted(event.c_str(), now, random);
      previous[n] = elapsed; ++counts[n];
      last = elapsed; sent = true; cursor = (n + 1) % 12;
      break;
    }
  }
  for (unsigned attempts : counts) CHECK(attempts >= 50 && attempts <= 90);
  CHECK(replay.count() == 12 && replay.fullSlotCount() == 0 && replay.invalidKeyCount() == 0);
  CHECK(persisted == original);
}
}

int main() {
  const std::vector<std::pair<const char*, std::function<void()>>> tests = {
    {"immediate initial attempt, exponential retry and +/-10% jitter", immediateThenExponentialWithBoundedJitter},
    {"failed mesh submission still obeys global 250-ms gap", failedMeshAttemptsStillConsumeGlobalGap},
    {"copied keys and bounded validation before copy", ownsKeysAndRejectsMalformedBeforeCopy},
    {"12-slot bound, orphan retirement and global pacing", boundedSlotsAndRetirementKeepGlobalRate},
    {"restart/forget retain externally owned event bytes", restartAndForgetNeverDeleteDurableBytes},
    {"retry and global pacing survive millis rollover", millisRolloverPreservesRetryAndGlobalGap},
    {"30-minute, 12-event no-network virtual workload", thirtyMinuteNoNetworkSimulation},
  };
  size_t failed = 0;
  for (const auto& test : tests) {
    try { test.second(); std::printf("PASS %s\n", test.first); }
    catch (const std::exception& error) {
      ++failed; std::fprintf(stderr, "FAIL %s: %s\n", test.first, error.what());
    }
  }
  std::printf("Production PriorityReplay: %zu/%zu groups PASS; mesh/flash/hardware NOT RUN\n",
              tests.size() - failed, tests.size());
  return failed ? 1 : 0;
}
