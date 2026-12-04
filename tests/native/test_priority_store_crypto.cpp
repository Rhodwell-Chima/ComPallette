#include "../../ComPallete/PriorityStore.h"
#include "../../ComPallete/WireAuthentication.h"
#include "priority_store_test_support.h"
#include <mbedtls/md.h>
#include <cstring>
#include <functional>
#include <stdexcept>

// Production retention and SHA code, with only filesystem and mbedTLS platform
// ports replaced. This does not exercise physical LittleFS or ESP32 crypto.
namespace {
using namespace Retention;
using PriorityStoreTest::Image;
constexpr const char* Installation = "11111111-1111-4111-8111-111111111111";

#define CHECK(expression) do { if (!(expression)) throw std::runtime_error( \
  std::string(__func__) + ":" + std::to_string(__LINE__) + ": " #expression); } while (false)

class MemoryStorage final : public Storage {
public:
  explicit MemoryStorage(Image& image) : image(image) {}
  bool mounted() const override { return image.available; }
  size_t totalBytes() const override { return image.total; }
  size_t usedBytes() const override { return image.used(); }
  bool list(std::function<void(const std::string&)> visit) override {
    for (const auto& file : image.files) visit(file.first);
    return true;
  }
  bool read(const std::string& path, std::string& data, size_t maximum) override {
    return image.read(path, data, maximum);
  }
  bool write(const std::string& path, const std::string& data) override { return image.write(path, data); }
  bool rename(const std::string& from, const std::string& to) override { return image.rename(from, to); }
  bool remove(const std::string& path) override { return image.remove(path); }
  bool exists(const std::string& path) override { return image.available && image.files.count(path); }
private:
  Image& image;
};

bool storageHash(const std::string& bytes, char* digest) {
  return WireAuthentication::storageSha256(bytes.data(), bytes.size(), digest);
}

std::string maximumFrame() {
  // Opaque JSON bytes at this boundary; operational authentication is tested
  // separately. Include UTF-8 and literal JSON escapes to catch byte rewriting.
  const std::string prefix = "{\"fixture\":\"caf\xC3\xA9 \\\"quoted\\\" \\n \\\\ ";
  const std::string suffix = "\"}";
  CHECK(prefix.size() + suffix.size() < MaxFrameBytes);
  return prefix + std::string(MaxFrameBytes - prefix.size() - suffix.size(), 'x') + suffix;
}

Identity identity(unsigned number, const std::string& frame) {
  Identity id{};
  std::strcpy(id.installation, Installation);
  const std::string logical = "crypto-retention-fixture-" + std::to_string(number);
  CHECK(WireAuthentication::sha256(logical.data(), logical.size(), id.key));
  CHECK(WireAuthentication::sha256(frame.data(), frame.size(), id.bodyDigest));
  id.type = 3; // ALERT; storage receives validated identity from its caller.
  return id;
}

std::string path(const Identity& id) { return std::string("/priority/") + id.key + ".evt"; }

void expectExact(PriorityStore& store, const Identity& id, const std::string& frame) {
  Entry entry{}; std::string loaded;
  CHECK(store.get(id, entry, loaded));
  CHECK(loaded == frame && entry.wireBytes == MaxFrameBytes);
  CHECK(!std::strcmp(entry.identity.installation, id.installation));
  CHECK(!std::strcmp(entry.identity.key, id.key));
  CHECK(!std::strcmp(entry.identity.bodyDigest, id.bodyDigest));
  CHECK(entry.identity.type == id.type);
}

void separateHashBounds() {
  const std::string bytes(4097, 'x');
  char wireDigest[65] = {}, storageDigest[65] = {};
  CHECK(WireAuthentication::sha256(bytes.data(), 2048, wireDigest));
  CHECK(WireAuthentication::storageSha256(bytes.data(), 2048, storageDigest));
  CHECK(!std::strcmp(wireDigest, storageDigest));
  CHECK(!WireAuthentication::sha256(bytes.data(), 2049, wireDigest));
  CHECK(WireAuthentication::storageSha256(bytes.data(), 2049, storageDigest));
  CHECK(WireAuthentication::storageSha256(bytes.data(), 4096, storageDigest));
  CHECK(!WireAuthentication::storageSha256(bytes.data(), 4097, storageDigest));
  CHECK(!WireAuthentication::storageSha256(nullptr, 1, storageDigest));
  CHECK(!WireAuthentication::storageSha256(bytes.data(), 1, nullptr));
}

void maximumFrameLifecycle() {
  Image image; MemoryStorage fs(image);
  const auto frame = maximumFrame(); const auto id = identity(1, frame);
  CHECK(frame.size() == 2048);
  {
    PriorityStore store(fs, storageHash);
    CHECK(store.begin(Installation, MaxEvents));
    CHECK(store.put(id, frame) == Stored);
    CHECK(image.files.at(path(id)).size() > 2048);
    expectExact(store, id, frame);
    const auto before = image.files; const auto writes = image.writes;
    CHECK(store.put(id, frame) == Duplicate);
    CHECK(image.files == before && image.writes == writes && store.count() == 1);
    auto changed = frame; changed[changed.size() - 3] ^= 1;
    CHECK(store.put(id, changed) == Conflict);
    CHECK(image.files == before);
  }
  {
    PriorityStore reboot(fs, storageHash);
    CHECK(reboot.begin(Installation, MaxEvents) && reboot.count() == 1);
    expectExact(reboot, id, frame);
    auto wrong = id; wrong.bodyDigest[0] = wrong.bodyDigest[0] == 'a' ? 'b' : 'a';
    CHECK(!reboot.erase(wrong));
    expectExact(reboot, id, frame);
    CHECK(reboot.erase(id));
    CHECK(!image.files.count(path(id)) && reboot.count() == 0);
  }
  PriorityStore afterDelete(fs, storageHash);
  CHECK(afterDelete.begin(Installation, MaxEvents) && afterDelete.count() == 0);
  Entry entry{}; std::string loaded;
  CHECK(!afterDelete.get(id, entry, loaded));
}

void maximumFrameCapacityAndRecovery() {
  const auto frame = maximumFrame();
  for (size_t capacity : {size_t(12), MaxEvents}) {
    Image image; MemoryStorage fs(image);
    {
      PriorityStore store(fs, storageHash);
      CHECK(store.begin(Installation, capacity));
      for (size_t n = 0; n < capacity; ++n)
        CHECK(store.put(identity(unsigned(n + 1), frame), frame) == Stored);
      CHECK(store.count() == capacity && image.committedCount() == capacity);
      CHECK(image.used() + ReserveBytes <= image.total);
      const auto before = image.files;
      CHECK(store.put(identity(1000, frame), frame) == Full);
      CHECK(image.files == before);
    }
    PriorityStore reboot(fs, storageHash);
    CHECK(reboot.begin(Installation, capacity) && reboot.count() == capacity);
    for (size_t n = 0; n < capacity; ++n) {
      const auto id = identity(unsigned(n + 1), frame);
      expectExact(reboot, id, frame);
      CHECK(reboot.erase(id));
    }
    CHECK(image.committedCount() == 0 && reboot.count() == 0);
  }
}

void corruptionRejectedWithoutErasure() {
  const auto frame = maximumFrame();
  for (bool metadata : {false, true}) {
    Image image; MemoryStorage fs(image);
    const auto bad = identity(1, frame), good = identity(2, frame);
    {
      PriorityStore store(fs, storageHash);
      CHECK(store.begin(Installation, MaxEvents));
      CHECK(store.put(bad, frame) == Stored && store.put(good, frame) == Stored);
      auto& record = image.files.at(path(bad));
      if (metadata) {
        const size_t offset = record.find(bad.bodyDigest);
        CHECK(offset != std::string::npos);
        record[offset] = record[offset] == 'a' ? 'b' : 'a';
      } else record.back() ^= 1;
      const auto damaged = image.files;
      Entry entry{}; std::string loaded;
      CHECK(!store.get(bad, entry, loaded));
      CHECK(!store.erase(bad));
      CHECK(image.files == damaged);
      expectExact(store, good, frame);
    }
    const auto damagedBytes = image.files.at(path(bad));
    PriorityStore reboot(fs, storageHash);
    CHECK(reboot.begin(Installation, MaxEvents));
    CHECK(reboot.corruptCount() == 1 && reboot.degraded());
    Entry entry{}; std::string loaded;
    CHECK(!reboot.get(bad, entry, loaded));
    CHECK(!reboot.erase(bad));
    expectExact(reboot, good, frame);
    CHECK(reboot.erase(good));
    CHECK(image.files.at(path(bad)) == damagedBytes);
  }
}

void productionHashFailureCannotAccept() {
  Image image; MemoryStorage fs(image); PriorityStore store(fs, storageHash);
  CHECK(store.begin(Installation, MaxEvents));
  const auto frame = maximumFrame(); const auto id = identity(1, frame);
  hostMacFailure = true;
  const auto result = store.put(id, frame);
  hostMacFailure = false;
  CHECK(result != Stored && result != Duplicate);
  CHECK(image.files.empty() && store.count() == 0);
  CHECK(store.put(id, frame) == Stored);
  expectExact(store, id, frame);
}
} // namespace

int main() {
  const std::vector<std::pair<const char*, std::function<void()>>> tests = {
    {"wire SHA 2048/storage SHA 4096 boundaries", separateHashBounds},
    {"2048-byte real-SHA put/get/duplicate/conflict/reboot/erase", maximumFrameLifecycle},
    {"12/120 maximum frames with real SHA and reboot recovery", maximumFrameCapacityAndRecovery},
    {"payload and metadata checksum corruption preserved", corruptionRejectedWithoutErasure},
    {"production hash failure cannot accept", productionHashFailureCannotAccept},
  };
  size_t failed = 0;
  for (const auto& test : tests) {
    try { test.second(); std::printf("PASS %s\n", test.first); }
    catch (const std::exception& error) {
      hostMacFailure = false;
      ++failed; std::fprintf(stderr, "FAIL %s: %s\n", test.first, error.what());
    }
  }
  std::printf("Production PriorityStore + WireAuthentication: %zu/%zu groups PASS; physical LittleFS/ESP32 crypto NOT RUN\n",
              tests.size() - failed, tests.size());
  return failed ? 1 : 0;
}
