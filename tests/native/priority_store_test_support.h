#pragma once

// Host-only fault model. These tests exercise the production retention core,
// not LittleFS crash consistency, flash capacity or cryptographic strength.
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <map>
#include <string>
#include <utility>
#include <vector>

namespace PriorityStoreTest {

enum class Stage { None, Open, Write, Flush, Close, Rename, Remove };
enum class Fault { None, FailBefore, FailAfter, PowerCutBefore, PowerCutAfter };
struct PowerCut {};

struct Image {
  std::map<std::string, std::string> files;
  size_t total = 2 * 1024 * 1024;
  size_t externalUsed = 4096;
  size_t fileOverhead = 128;
  bool available = true;
  Stage faultStage = Stage::None;
  Fault fault = Fault::None;
  size_t writes = 0, renames = 0, removes = 0, reads = 0;
  size_t maxReadLimit = 0;
  std::string failedReadPath;
  size_t remainingReadFailures = 0;
  size_t remainingListFailures = 0;
  size_t listFailureAfter = 0;
  size_t lists = 0;
  size_t totalQueries = 0, usedQueries = 0;
  size_t failTotalAt = 0, failUsedAt = 0;
  std::vector<std::pair<std::string, std::string>> renameLog;

  size_t used() const {
    size_t sum = externalUsed;
    for (const auto& file : files) sum += fileOverhead + file.second.size();
    return sum;
  }

  void arm(Stage stage, Fault selected) {
    faultStage = stage;
    fault = selected;
  }

  void resetFault() { arm(Stage::None, Fault::None); }

  bool trip(Stage stage, bool after) {
    if (stage != faultStage) return false;
    const bool fail = fault == (after ? Fault::FailAfter : Fault::FailBefore);
    const bool cut = fault == (after ? Fault::PowerCutAfter : Fault::PowerCutBefore);
    if (!fail && !cut) return false;
    resetFault(); // One interruption; recovery gets a fresh, healthy adapter.
    if (cut) throw PowerCut{};
    return true;
  }

  bool write(const std::string& path, const std::string& data) {
    ++writes;
    if (!available || trip(Stage::Open, false)) return false;
    files[path].clear();
    if (trip(Stage::Open, true) || trip(Stage::Write, false)) return false;
    // A torn write can leave a durable prefix, never a committed namespace entry.
    files[path] = data.substr(0, data.size() / 2);
    if (trip(Stage::Write, true)) return false;
    files[path] = data;
    if (trip(Stage::Flush, false) || trip(Stage::Flush, true)) return false;
    if (trip(Stage::Close, false) || trip(Stage::Close, true)) return false;
    return true;
  }

  bool rename(const std::string& from, const std::string& to) {
    ++renames;
    renameLog.emplace_back(from, to);
    if (!available || trip(Stage::Rename, false)) return false;
    auto source = files.find(from);
    if (source == files.end() || files.count(to)) return false;
    auto bytes = source->second;
    files.erase(source);
    files.emplace(to, std::move(bytes));
    return !trip(Stage::Rename, true);
  }

  bool remove(const std::string& path) {
    ++removes;
    if (!available || trip(Stage::Remove, false)) return false;
    if (!files.erase(path)) return false;
    return !trip(Stage::Remove, true);
  }

  bool read(const std::string& path, std::string& data, size_t maximum) {
    ++reads;
    maxReadLimit = std::max(maxReadLimit, maximum);
    if (path == failedReadPath && remainingReadFailures) {
      --remainingReadFailures;
      return false;
    }
    auto file = files.find(path);
    if (!available || file == files.end() || file->second.size() > maximum) return false;
    data = file->second;
    return true;
  }

  size_t committedCount() const {
    size_t n = 0;
    for (const auto& file : files) {
      if (file.first.rfind("/priority/", 0) == 0 &&
          file.first.size() >= 4 && file.first.compare(file.first.size() - 4, 4, ".evt") == 0) ++n;
    }
    return n;
  }
};

// Deterministic injectable checksum for retention tests. Actual SHA/HMAC known-
// answer tests live in test_wire_authentication.cpp; this is not a crypto proof.
inline bool checksum(const std::string& bytes, char out[65]) {
  static constexpr char digits[] = "0123456789abcdef";
  for (unsigned lane = 0; lane < 4; ++lane) {
    uint64_t value = UINT64_C(14695981039346656037) ^ (UINT64_C(0x9e3779b97f4a7c15) * lane);
    for (unsigned char byte : bytes) {
      value ^= byte;
      value *= UINT64_C(1099511628211);
    }
    for (unsigned digit = 0; digit < 16; ++digit)
      out[lane * 16 + digit] = digits[(value >> (60 - 4 * digit)) & 15];
  }
  out[64] = '\0';
  return true;
}

inline std::string key(unsigned number) {
  char result[65];
  assert(checksum("test-event-" + std::to_string(number), result));
  return result;
}

} // namespace PriorityStoreTest
