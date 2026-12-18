#include "../../ComPallete/PriorityStore.h"
#include "priority_store_test_support.h"
#include <cstring>
#include <functional>
#include <stdexcept>

using namespace Retention;
using namespace PriorityStoreTest;

namespace {
constexpr const char* Installation = "11111111-1111-4111-8111-111111111111";
constexpr const char* OldInstallation = "22222222-2222-4222-8222-222222222222";

// Only this adapter is a double. Commit, recovery, framing, deduplication,
// capacity decisions, metadata indexing and deletion use PriorityStore.cpp.
class MemoryStorage final : public Storage {
public:
  explicit MemoryStorage(Image& image) : image(image) {}
  bool mounted() const override { return image.available; }
  size_t totalBytes() const override {
    return ++image.totalQueries == image.failTotalAt ? 0 : image.total;
  }
  size_t usedBytes() const override {
    return ++image.usedQueries == image.failUsedAt ? size_t(-1) : image.used();
  }
  bool list(std::function<void(const std::string&)> callback) override {
    ++image.lists;
    if (!image.available) return false;
    size_t visited = 0;
    for (const auto& file : image.files) {
      if (image.remainingListFailures && visited == image.listFailureAfter) {
        --image.remainingListFailures; return false;
      }
      callback(file.first); ++visited;
    }
    if (image.remainingListFailures) { --image.remainingListFailures; return false; }
    return true;
  }
  bool read(const std::string& path, std::string& data, size_t maximum) override {
    return image.read(path, data, maximum);
  }
  bool write(const std::string& path, const std::string& bytes) override { return image.write(path, bytes); }
  bool rename(const std::string& from, const std::string& to) override { return image.rename(from, to); }
  bool remove(const std::string& path) override { return image.remove(path); }
  bool exists(const std::string& path) override { return image.available && image.files.count(path); }
private:
  Image& image;
};

#define CHECK(expression) do { if (!(expression)) throw std::runtime_error( \
  std::string(__func__) + ":" + std::to_string(__LINE__) + ": " #expression); } while (false)

Identity identity(unsigned number, const char* installation = Installation) {
  Identity result{};
  std::strcpy(result.installation, installation);
  std::strcpy(result.key, key(number).c_str());
  CHECK(checksum("exact signed body " + std::to_string(number), result.bodyDigest));
  result.type = 3; // ALERT; parsing/authentication belongs to the caller.
  return result;
}

std::string eventPath(const Identity& id) { return std::string("/priority/") + id.key + ".evt"; }
std::string tempPath(const Identity& id) { return std::string("/priority/") + id.key + ".tmp"; }

std::string wire(size_t size, char fill = 'x') {
  const std::string prefix = "{\"fixture\":\"";
  const std::string suffix = "\"}";
  CHECK(size >= prefix.size() + suffix.size());
  return prefix + std::string(size - prefix.size() - suffix.size(), fill) + suffix;
}

void expectOne(PriorityStore& store, const Identity& expected, const std::string& payload) {
  CHECK(store.count() == 1);
  Entry entry; std::string loaded;
  CHECK(store.peek(entry, loaded));
  CHECK(!std::strcmp(entry.identity.installation, expected.installation));
  CHECK(!std::strcmp(entry.identity.key, expected.key));
  CHECK(!std::strcmp(entry.identity.bodyDigest, expected.bodyDigest));
  CHECK(entry.identity.type == expected.type);
  CHECK(entry.wireBytes == payload.size());
  CHECK(loaded == payload);
}

void roundtripAndDuplicate() {
  Image image; MemoryStorage fs(image);
  PriorityStore store(fs, checksum);
  CHECK(store.begin(Installation, MaxEvents));
  CHECK(store.capacityReady() && !store.degraded());
  const auto id = identity(1);
  const auto payload = wire(MaxFrameBytes);
  CHECK(store.put(id, payload) == Stored);
  CHECK(image.committedCount() == 1);
  CHECK(store.bytes() == image.files.at(eventPath(id)).size());
  expectOne(store, id, payload);
  const auto bytes = image.files;
  const auto writes = image.writes;
  CHECK(store.put(id, payload) == Duplicate);
  CHECK(image.files == bytes && image.writes == writes);
  auto altered = payload; altered[altered.size() / 2] ^= 1;
  CHECK(store.put(id, altered) == Conflict);
  auto differentDigest = id;
  CHECK(checksum("different body", differentDigest.bodyDigest));
  CHECK(store.put(differentDigest, payload) == Conflict);
  auto differentType = id; ++differentType.type;
  CHECK(store.put(differentType, payload) == Conflict);
  CHECK(image.files == bytes);
  PriorityStore reboot(fs, checksum);
  CHECK(reboot.begin(Installation, MaxEvents));
  expectOne(reboot, id, payload);
  CHECK(image.maxReadLimit <= MaxFrameBytes + 512);
}

void invalidInputs() {
  Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
  CHECK(store.begin(Installation, MaxEvents));
  const auto id = identity(1);
  CHECK(store.put(id, "") == Invalid);
  CHECK(store.put(id, wire(MaxFrameBytes + 1)) == Invalid);
  auto invalid = id; std::memset(invalid.installation, 'q', sizeof(invalid.installation));
  CHECK(store.put(invalid, wire(32)) == Invalid);
  invalid = id; std::memset(invalid.key, 'f', sizeof(invalid.key));
  CHECK(store.put(invalid, wire(32)) == Invalid);
  invalid = id; invalid.bodyDigest[4] = 'g';
  CHECK(store.put(invalid, wire(32)) == Invalid);
  invalid = id; invalid.type = 0;
  CHECK(store.put(invalid, wire(32)) == Invalid);
  CHECK(store.put(identity(1, OldInstallation), wire(32)) == Invalid);
  CHECK(image.files.empty() && image.writes == 0);
}

void invalidBeginCannotAccept() {
  for (size_t capacity : {size_t(0), MaxEvents + 1}) {
    Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
    CHECK(!store.begin(Installation, capacity));
    CHECK(!store.capacityReady());
    const auto result = store.put(identity(1), wire(32));
    CHECK(result != Stored && result != Duplicate);
    CHECK(image.files.empty() && store.count() == 0);
  }
}

void capacityLimits() {
  for (size_t capacity : {size_t(12), MaxEvents}) {
    Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
    CHECK(store.begin(Installation, capacity));
    for (size_t n = 0; n < capacity; ++n) {
      CHECK(store.put(identity(unsigned(n + 1)), wire(MaxFrameBytes)) == Stored);
      CHECK(image.used() + ReserveBytes <= image.total);
      CHECK(store.count() == n + 1 && store.count() <= MaxEvents);
    }
    const auto committed = image.files;
    CHECK(store.degraded());
    CHECK(store.put(identity(1000), wire(MaxFrameBytes)) == Full);
    CHECK(image.files == committed);
    CHECK(store.put(identity(1), wire(MaxFrameBytes)) == Duplicate);
    PriorityStore reboot(fs, checksum);
    CHECK(reboot.begin(Installation, capacity));
    CHECK(reboot.count() == capacity && image.committedCount() == capacity);
    for (size_t n = 0; n < capacity; ++n) {
      Entry entry; std::string restored;
      CHECK(reboot.peek(entry, restored));
      CHECK(restored == wire(MaxFrameBytes));
      CHECK(reboot.erase(entry.identity));
    }
    CHECK(reboot.count() == 0 && image.committedCount() == 0);
  }
}

void reserveAndCapacityGate() {
  Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
  CHECK(store.begin(Installation, MaxEvents));
  CHECK(store.put(identity(1), wire(MaxFrameBytes)) == Stored);
  const auto retained = image.files;
  // Emulate unrelated trust/configuration files consuming free space. A new
  // maximum frame plus its metadata must not eat into the required reserve.
  image.externalUsed += image.total - image.used() - ReserveBytes - MaxFrameBytes;
  CHECK(store.put(identity(2), wire(MaxFrameBytes)) == Full);
  CHECK(image.files == retained);
  CHECK(image.used() + ReserveBytes <= image.total);
  image.externalUsed += MaxFrameBytes + 1;
  CHECK(!store.capacityReady() && store.degraded());
  CHECK(store.put(identity(3), wire(32)) == Full);
  CHECK(image.files == retained);
  Image small; small.total = ReserveBytes + 4096;
  MemoryStorage smallFs(small); PriorityStore impossible(smallFs, checksum);
  CHECK(!impossible.begin(Installation, MaxEvents));
  CHECK(!impossible.capacityReady());
  CHECK(impossible.put(identity(1), wire(32)) != Stored);
  CHECK(small.files.empty());
  Image inconsistent; inconsistent.externalUsed = inconsistent.total + 1;
  MemoryStorage badFs(inconsistent); PriorityStore bad(badFs, checksum);
  CHECK(!bad.begin(Installation, MaxEvents));
  CHECK(bad.put(identity(1), wire(32)) != Stored);
  CHECK(inconsistent.files.empty());
}

void insertionInterruptionMatrix() {
  for (Stage stage : {Stage::Open, Stage::Write, Stage::Flush, Stage::Close, Stage::Rename}) {
    for (Fault fault : {Fault::FailBefore, Fault::FailAfter, Fault::PowerCutBefore, Fault::PowerCutAfter}) {
      Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
      CHECK(store.begin(Installation, MaxEvents));
      const auto old = identity(1), fresh = identity(2);
      const auto payload = wire(MaxFrameBytes);
      CHECK(store.put(old, payload) == Stored);
      const auto previouslyCommitted = image.files.at(eventPath(old));
      image.arm(stage, fault);
      Result outcome = IoFailure;
      bool cut = false;
      try { outcome = store.put(fresh, payload); }
      catch (const PowerCut&) { cut = true; }
      CHECK(cut || outcome != Stored);
      CHECK(image.files.at(eventPath(old)) == previouslyCommitted);
      image.resetFault();
      PriorityStore reboot(fs, checksum);
      CHECK(reboot.begin(Installation, MaxEvents));
      const bool renameCompleted = stage == Stage::Rename &&
        (fault == Fault::FailAfter || fault == Fault::PowerCutAfter);
      CHECK(reboot.count() == (renameCompleted ? 2u : 1u));
      CHECK(image.committedCount() == reboot.count());
      if (!renameCompleted) CHECK(!image.files.count(eventPath(fresh)));
      // Recovery may retain incomplete temporary bytes; they are not events.
      CHECK(reboot.put(old, payload) == Duplicate);
      if (renameCompleted) CHECK(reboot.put(fresh, payload) == Duplicate);
      else CHECK(reboot.put(fresh, payload) == Stored);
      CHECK(reboot.count() == 2);
    }
  }
}

void tempNeverBecomesCommitted() {
  Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
  CHECK(store.begin(Installation, MaxEvents));
  const auto id = identity(1);
  CHECK(store.put(id, wire(64)) == Stored);
  // Even a complete, checksum-valid record in the temp namespace is not a
  // commit. Simulate power loss immediately before the atomic rename.
  const auto record = image.files.at(eventPath(id));
  image.files.erase(eventPath(id));
  image.files[tempPath(id)] = record;
  image.files["/unrelated-config"] = "keep";
  const auto before = image.files;
  PriorityStore reboot(fs, checksum);
  CHECK(reboot.begin(Installation, MaxEvents));
  CHECK(reboot.count() == 0);
  Entry entry; std::string loaded;
  CHECK(!reboot.peek(entry, loaded));
  CHECK(image.files == before);
  CHECK(reboot.put(id, wire(64)) == Stored);
  CHECK(image.files.at("/unrelated-config") == "keep");
}

void committedReadbackRetry() {
  for (bool failRenameAfter : {false, true}) {
    Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
    CHECK(store.begin(Installation, MaxEvents));
    const auto id = identity(1); const auto payload = wire(128);
    if (failRenameAfter) image.arm(Stage::Rename, Fault::FailAfter);
    else { image.failedReadPath = eventPath(id); image.remainingReadFailures = 1; }
    CHECK(store.put(id, payload) == IoFailure);
    CHECK(image.files.count(eventPath(id)) == 1);
    CHECK(store.put(id, payload) == Duplicate);
    // An acknowledged duplicate must remain available for delivery in this
    // boot, including a commit whose final confirmation initially failed.
    expectOne(store, id, payload);
  }
}

void corruptionPreservedAndSkipped() {
  for (bool corruptAfterBegin : {false, true}) {
    Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
    CHECK(store.begin(Installation, MaxEvents));
    const auto broken = identity(1), good = identity(2);
    CHECK(store.put(broken, wire(128)) == Stored);
    CHECK(store.put(good, wire(128, 'y')) == Stored);
    if (corruptAfterBegin) {
      image.files.at(eventPath(broken)).back() ^= 1;
      const auto damaged = image.files.at(eventPath(broken));
      Entry entry; std::string loaded;
      CHECK(store.peek(entry, loaded));
      CHECK(!std::strcmp(entry.identity.key, good.key));
      CHECK(loaded == wire(128, 'y'));
      CHECK(store.corruptCount() == 1 && store.degraded());
      CHECK(image.files.at(eventPath(broken)) == damaged);
      CHECK(store.erase(good));
      CHECK(!store.peek(entry, loaded));
    } else {
      auto& bytes = image.files.at(eventPath(broken)); bytes[0] ^= 1;
      const auto before = image.files;
      PriorityStore reboot(fs, checksum);
      CHECK(reboot.begin(Installation, MaxEvents));
      CHECK(reboot.corruptCount() == 1 && reboot.degraded());
      expectOne(reboot, good, wire(128, 'y'));
      CHECK(image.files == before);
      CHECK(reboot.put(broken, wire(128)) == IoFailure);
      CHECK(image.files == before);
    }
  }
}

void corruptionAndPathMismatch() {
  Image original; MemoryStorage fs(original); PriorityStore store(fs, checksum);
  CHECK(store.begin(Installation, MaxEvents));
  const auto id = identity(1);
  CHECK(store.put(id, wire(MaxFrameBytes)) == Stored);
  const std::string record = original.files.at(eventPath(id));
  // One representative byte in magic, length, installation, identity, digest,
  // checksum, type and payload. Mutating metadata must invalidate the record.
  for (size_t offset : {size_t(0), size_t(4), size_t(6), size_t(43), size_t(108),
                        size_t(173), size_t(238), record.size() - 1}) {
    Image image = original; image.files.at(eventPath(id))[offset] ^= 1;
    MemoryStorage brokenFs(image); PriorityStore broken(brokenFs, checksum);
    const auto before = image.files;
    CHECK(broken.begin(Installation, MaxEvents));
    CHECK(broken.count() == 0 && broken.corruptCount() == 1);
    CHECK(image.files == before);
  }
  for (size_t length : {size_t(0), size_t(5), record.size() - 1}) {
    Image image = original; image.files.at(eventPath(id)).resize(length);
    MemoryStorage brokenFs(image); PriorityStore broken(brokenFs, checksum);
    CHECK(broken.begin(Installation, MaxEvents));
    CHECK(broken.count() == 0 && broken.corruptCount() == 1);
    CHECK(image.files.at(eventPath(id)).size() == length);
  }
  Image moved = original;
  moved.files[eventPath(identity(2))] = moved.files.at(eventPath(id));
  moved.files.erase(eventPath(id));
  MemoryStorage movedFs(moved); PriorityStore mismatch(movedFs, checksum);
  CHECK(mismatch.begin(Installation, MaxEvents));
  CHECK(mismatch.count() == 0 && mismatch.corruptCount() == 1);
  CHECK(moved.files.size() == 1);
}

void foreignInstallationProtected() {
  Image image; MemoryStorage fs(image); PriorityStore old(fs, checksum);
  CHECK(old.begin(OldInstallation, MaxEvents));
  const auto foreign = identity(1, OldInstallation);
  CHECK(old.put(foreign, wire(64)) == Stored);
  const auto foreignBytes = image.files.at(eventPath(foreign));
  PriorityStore current(fs, checksum);
  CHECK(current.begin(Installation, MaxEvents));
  CHECK(current.foreignCount() == 1 && current.degraded());
  CHECK(current.count() == 0 && !current.erase(foreign));
  const auto good = identity(2);
  CHECK(current.put(good, wire(64, 'y')) == Stored);
  expectOne(current, good, wire(64, 'y'));
  CHECK(current.erase(good));
  CHECK(image.files.at(eventPath(foreign)) == foreignBytes);
  // Even an unexpected same-key identity cannot overwrite a foreign record.
  auto collision = foreign; std::strcpy(collision.installation, Installation);
  CHECK(current.put(collision, wire(64)) == Conflict);
  CHECK(image.files.at(eventPath(foreign)) == foreignBytes);
}

void receiptIdentityDeletion() {
  Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
  CHECK(store.begin(Installation, MaxEvents));
  const auto id = identity(1); const auto payload = wire(128);
  CHECK(store.put(id, payload) == Stored);
  const auto retained = image.files;
  auto mismatch = id; ++mismatch.type;
  CHECK(!store.erase(mismatch));
  mismatch = id; std::strcpy(mismatch.installation, OldInstallation);
  CHECK(!store.erase(mismatch));
  mismatch = id; CHECK(checksum("wrong digest", mismatch.bodyDigest));
  CHECK(!store.erase(mismatch));
  mismatch = id; std::strcpy(mismatch.key, key(2).c_str());
  CHECK(!store.erase(mismatch));
  CHECK(image.files == retained && image.removes == 0);
  CHECK(store.erase(id));
  CHECK(store.count() == 0 && !image.files.count(eventPath(id)));
  CHECK(!store.erase(id));
  PriorityStore reboot(fs, checksum);
  CHECK(reboot.begin(Installation, MaxEvents));
  CHECK(reboot.count() == 0);
}

void exactLookupIdentityAndOwner() {
  Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
  CHECK(store.begin(Installation, 12));
  const auto id = identity(1); const auto payload = wire(MaxFrameBytes);
  CHECK(store.put(id, payload) == Stored);
  Entry entry; std::string loaded;
  CHECK(store.get(id, entry, loaded));
  CHECK(loaded == payload && entry.wireBytes == payload.size());
  CHECK(!std::strcmp(entry.identity.installation, id.installation));
  CHECK(!std::strcmp(entry.identity.key, id.key));
  CHECK(!std::strcmp(entry.identity.bodyDigest, id.bodyDigest));
  CHECK(entry.identity.type == id.type);
  const auto retained = image.files;
  auto mismatch = id; ++mismatch.type;
  CHECK(!store.get(mismatch, entry, loaded));
  mismatch = id; CHECK(checksum("another body", mismatch.bodyDigest));
  CHECK(!store.get(mismatch, entry, loaded));
  mismatch = id; std::strcpy(mismatch.key, key(2).c_str());
  CHECK(!store.get(mismatch, entry, loaded));
  mismatch = id; std::strcpy(mismatch.installation, OldInstallation);
  CHECK(!store.get(mismatch, entry, loaded));
  mismatch = id; std::memset(mismatch.key, 'a', sizeof(mismatch.key));
  CHECK(!store.get(mismatch, entry, loaded));
  CHECK(store.count() == 1 && image.files == retained);
  CHECK(image.writes == 1 && image.removes == 0);
  CHECK(store.erase(id));
  CHECK(!store.get(id, entry, loaded));

  // A valid foreign record physically present in the namespace cannot be read
  // through either its real identity or a forged current-installation identity.
  PriorityStore old(fs, checksum);
  CHECK(old.begin(OldInstallation, 12));
  const auto foreign = identity(3, OldInstallation);
  CHECK(old.put(foreign, wire(64)) == Stored);
  CHECK(store.begin(Installation, 12));
  CHECK(!store.get(foreign, entry, loaded));
  auto forgedOwner = foreign; std::strcpy(forgedOwner.installation, Installation);
  CHECK(!store.get(forgedOwner, entry, loaded));
  CHECK(image.files.count(eventPath(foreign)) == 1);
}

void exactLookupInitializationAndCapacity() {
  Image image; MemoryStorage fs(image); PriorityStore seed(fs, checksum);
  CHECK(seed.begin(Installation, 12));
  for (unsigned n = 1; n <= 12; ++n)
    CHECK(seed.put(identity(n), wire(64)) == Stored);
  const auto retained = image.files;
  Entry entry; std::string loaded;
  PriorityStore uninitialized(fs, checksum);
  CHECK(!uninitialized.get(identity(1), entry, loaded));
  for (size_t capacity : {size_t(0), MaxEvents + 1}) {
    // A failed reinitialization must not retain the previous permission to read
    // existing records or to accept duplicates, even if their files are valid.
    CHECK(seed.begin(Installation, 12));
    CHECK(!seed.begin(Installation, capacity));
    const auto reads = image.reads;
    CHECK(!seed.get(identity(1), entry, loaded));
    CHECK(seed.put(identity(1), wire(64)) != Duplicate);
    CHECK(seed.put(identity(20), wire(64)) != Stored);
    CHECK(seed.count() == 0 && image.reads == reads);
    CHECK(image.files == retained);
  }
  CHECK(seed.begin(Installation, 12));
  CHECK(seed.count() == 12);
  CHECK(seed.put(identity(20), wire(64)) == Full);
  // Full admission does not prevent an exact lookup of an already retained
  // event, and lookup cannot increase the bounded in-memory index.
  for (unsigned n = 1; n <= 12; ++n) {
    CHECK(seed.get(identity(n), entry, loaded));
    CHECK(!std::strcmp(entry.identity.key, identity(n).key));
    CHECK(loaded == wire(64) && seed.count() == 12);
  }
  CHECK(image.files == retained);
}

void exactLookupRevalidatesContents() {
  Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
  CHECK(store.begin(Installation, 12));
  const auto id = identity(1), unrelated = identity(2);
  CHECK(store.put(id, wire(64)) == Stored);
  CHECK(store.put(unrelated, wire(128, 'z')) == Stored);
  const auto correct = image.files.at(eventPath(id));
  Entry entry; std::string loaded;
  image.files.at(eventPath(id)).back() ^= 1;
  const auto corrupt = image.files;
  CHECK(!store.get(id, entry, loaded));
  CHECK(image.files == corrupt);
  CHECK(store.get(unrelated, entry, loaded) && loaded == wire(128, 'z'));
  // A valid checksum under the wrong path must still fail identity matching.
  image.files.at(eventPath(id)) = image.files.at(eventPath(unrelated));
  const auto replaced = image.files;
  CHECK(!store.get(id, entry, loaded));
  CHECK(image.files == replaced);
  image.files.at(eventPath(id)) = correct;
  image.failedReadPath = eventPath(id); image.remainingReadFailures = 1;
  CHECK(!store.get(id, entry, loaded));
  CHECK(store.get(id, entry, loaded) && loaded == wire(64));
  image.available = false;
  CHECK(!store.get(id, entry, loaded));
  image.available = true;
  CHECK(store.get(id, entry, loaded) && loaded == wire(64));
  CHECK(store.count() == 2 && image.removes == 0);
}

void deletionInterruptionMatrix() {
  for (Fault fault : {Fault::FailBefore, Fault::FailAfter, Fault::PowerCutBefore, Fault::PowerCutAfter}) {
    Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
    CHECK(store.begin(Installation, MaxEvents));
    const auto id = identity(1), unrelated = identity(2);
    CHECK(store.put(id, wire(64)) == Stored);
    CHECK(store.put(unrelated, wire(64, 'z')) == Stored);
    const auto unrelatedBytes = image.files.at(eventPath(unrelated));
    image.arm(Stage::Remove, fault);
    bool removed = false, cut = false;
    try { removed = store.erase(id); }
    catch (const PowerCut&) { cut = true; }
    CHECK(cut || !removed);
    CHECK(image.files.at(eventPath(unrelated)) == unrelatedBytes);
    image.resetFault();
    PriorityStore reboot(fs, checksum);
    CHECK(reboot.begin(Installation, MaxEvents));
    const bool deleteCompleted = fault == Fault::FailAfter || fault == Fault::PowerCutAfter;
    CHECK(reboot.count() == (deleteCompleted ? 1u : 2u));
    if (!deleteCompleted) CHECK(reboot.erase(id));
    expectOne(reboot, unrelated, wire(64, 'z'));
  }
}

void corruptRecordCannotBeDeletedFromStaleIndex() {
  Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
  CHECK(store.begin(Installation, MaxEvents));
  const auto id = identity(1);
  CHECK(store.put(id, wire(64)) == Stored);
  image.files.at(eventPath(id)).back() ^= 1;
  const auto damaged = image.files;
  CHECK(!store.erase(id));
  CHECK(image.files == damaged);
  CHECK(store.degraded());
}

void unavailableStoragePreserved() {
  Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
  CHECK(store.begin(Installation, MaxEvents));
  CHECK(store.put(identity(1), wire(64)) == Stored);
  const auto before = image.files;
  image.available = false;
  PriorityStore unavailable(fs, checksum);
  CHECK(!unavailable.begin(Installation, MaxEvents));
  CHECK(unavailable.degraded());
  CHECK(unavailable.put(identity(2), wire(64)) == Unavailable);
  CHECK(!unavailable.erase(identity(1)));
  CHECK(image.files == before);
  image.available = true;
  CHECK(unavailable.begin(Installation, MaxEvents));
  expectOne(unavailable, identity(1), wire(64));
  CHECK(image.files == before);
}

void hashFailureCannotAccept() {
  Image image; MemoryStorage fs(image);
  PriorityStore store(fs, [](const std::string&, char*) { return false; });
  CHECK(store.begin(Installation, MaxEvents));
  CHECK(store.put(identity(1), wire(64)) == Invalid);
  CHECK(image.files.empty() && store.count() == 0);
}

void transientPeekFailureRecoversWithoutReboot() {
  Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
  CHECK(store.begin(Installation, 12));
  const auto first = identity(1), other = identity(2);
  CHECK(store.put(first, wire(64)) == Stored);
  CHECK(store.put(other, wire(64, 'y')) == Stored);
  const auto retained = image.files;
  image.failedReadPath = eventPath(first); image.remainingReadFailures = 100;
  Entry entry; std::string loaded;
  CHECK(store.peek(entry, loaded));
  CHECK(!std::strcmp(entry.identity.key, other.key));
  CHECK(store.count() == 2 && store.corruptCount() == 0);
  CHECK(store.ioFailureCount() > 0 && store.degraded());
  CHECK(image.files == retained && image.removes == 0);
  CHECK(store.erase(other));
  const auto before = image.reads;
  CHECK(!store.peek(entry, loaded));
  CHECK(image.reads - before <= 3); // One sweep plus one attempt per indexed event.
  CHECK(store.count() == 1 && store.corruptCount() == 0);
  image.remainingReadFailures = 0;
  CHECK(store.peek(entry, loaded));
  CHECK(!std::strcmp(entry.identity.key, first.key) && loaded == wire(64));
  CHECK(!store.recoveryPending() && !store.degraded());
  CHECK(store.ioFailureCount() > 0); // Historical I/O evidence survives recovery.
  CHECK(store.erase(first) && store.count() == 0);
}

void beginReadFailureRecoversAndBlocksAdmission() {
  Image image; MemoryStorage fs(image); PriorityStore seed(fs, checksum);
  CHECK(seed.begin(Installation, 12));
  CHECK(seed.put(identity(1), wire(64)) == Stored);
  CHECK(seed.put(identity(2), wire(64, 'z')) == Stored);
  const auto retained = image.files;
  image.failedReadPath = eventPath(identity(1)); image.remainingReadFailures = 1;
  PriorityStore store(fs, checksum);
  CHECK(!store.begin(Installation, 12));
  CHECK(store.count() == 1 && store.recoveryPending());
  CHECK(!store.capacityReady() && store.ioFailureCount() == 1 && store.corruptCount() == 0);
  CHECK(store.put(identity(3), wire(64)) == Unavailable);
  CHECK(image.files == retained);
  Entry entry; std::string loaded;
  CHECK(store.peek(entry, loaded));
  CHECK(store.count() == 2 && !store.recoveryPending() && store.capacityReady());
  for (unsigned n : {1u, 2u}) CHECK(store.get(identity(n), entry, loaded));
  CHECK(store.corruptCount() == 0 && !store.degraded());
  CHECK(image.files == retained);
}

void listFailureDoesNotSilentlyLoseEvents() {
  for (size_t delivered : {size_t(0), size_t(1)}) {
    Image image; MemoryStorage fs(image); PriorityStore seed(fs, checksum);
    CHECK(seed.begin(Installation, 12));
    for (unsigned n = 1; n <= 3; ++n) CHECK(seed.put(identity(n), wire(64)) == Stored);
    const auto retained = image.files;
    image.remainingListFailures = 2; image.listFailureAfter = delivered;
    PriorityStore store(fs, checksum);
    CHECK(!store.begin(Installation, 12));
    CHECK(store.recoveryPending() && !store.capacityReady());
    CHECK(store.listFailureCount() == 1 && store.corruptCount() == 0);
    CHECK(store.put(identity(4), wire(64)) == Unavailable);
    Entry entry; std::string loaded;
    const auto scans = image.lists;
    const bool replayed = store.peek(entry, loaded);
    CHECK(image.lists == scans + 1); // Never spin until enumeration recovers.
    CHECK(replayed == (delivered != 0));
    CHECK(store.recoveryPending() && store.listFailureCount() == 2);
    CHECK(store.put(identity(4), wire(64)) == Unavailable);
    CHECK(image.files == retained && image.removes == 0);
    CHECK(store.peek(entry, loaded));
    CHECK(store.count() == 3 && !store.recoveryPending() && store.capacityReady());
    for (unsigned n = 1; n <= 3; ++n) CHECK(store.get(identity(n), entry, loaded));
    CHECK(store.corruptCount() == 0 && !store.degraded());
    CHECK(image.files == retained);
  }
}

void partialRecoveryKeepsPreviouslyKnownMetadata() {
  Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
  CHECK(store.begin(Installation, 12));
  CHECK(store.put(identity(1), wire(64)) == Stored);
  CHECK(store.put(identity(2), wire(64)) == Stored);
  image.failedReadPath = eventPath(identity(1)); image.remainingReadFailures = 100;
  Entry entry; std::string loaded;
  CHECK(store.peek(entry, loaded)); // Schedules recovery, leaves both entries indexed.
  image.remainingListFailures = 1; image.listFailureAfter = 0;
  CHECK(store.peek(entry, loaded)); // Known good entry remains replayable despite EIO at opendir.
  CHECK(!std::strcmp(entry.identity.key, identity(2).key));
  CHECK(store.count() == 2 && store.recoveryPending() && store.corruptCount() == 0);
  image.remainingReadFailures = 0;
  CHECK(store.peek(entry, loaded));
  CHECK(store.count() == 2 && !store.recoveryPending());
  CHECK(store.get(identity(1), entry, loaded));
}

void orphanTemporaryDiagnosticsAndProtection() {
  Image image;
  const auto id = identity(1);
  image.files[tempPath(id)] = "unknown-or-old-installation";
  image.files["/priority/torn.tmp"] = "partial";
  image.files["/unrelated.tmp"] = "outside queue";
  const auto protectedFiles = image.files;
  MemoryStorage fs(image); PriorityStore store(fs, checksum);
  CHECK(store.begin(Installation, 12));
  CHECK(store.temporaryCount() == 2);
  CHECK(store.temporaryBytes() == protectedFiles.at(tempPath(id)).size() + 7);
  CHECK(store.temporaryBytesComplete() && store.degraded());
  CHECK(store.count() == 0 && store.corruptCount() == 0);
  CHECK(store.put(id, wire(64)) == Stored);
  for (const auto& file : protectedFiles) CHECK(image.files.at(file.first) == file.second);
  CHECK(store.erase(id));
  CHECK(image.files == protectedFiles);
  // Storage has no stat API: oversized/unreadable temp bytes remain explicitly
  // unknown, not a fabricated zero or a reason to erase the file.
  image.files["/priority/oversized.tmp"] = std::string(MaxFrameBytes + 512, 'q');
  const auto withOversized = image.files;
  PriorityStore retry(fs, checksum);
  CHECK(!retry.begin(Installation, 12));
  CHECK(retry.temporaryCount() == 3 && !retry.temporaryBytesComplete());
  CHECK(retry.temporaryBytes() == store.temporaryBytes());
  CHECK(retry.corruptCount() == 0 && retry.ioFailureCount() > 0);
  CHECK(retry.put(identity(2), wire(64)) == Unavailable);
  Entry entry; std::string loaded;
  CHECK(!retry.peek(entry, loaded));
  CHECK(image.files == withOversized && image.maxReadLimit <= MaxFrameBytes + 512);
}

void transientChecksumFailureIsNotCorruption() {
  Image image; MemoryStorage fs(image); bool fail = false;
  PriorityStore store(fs, [&](const std::string& bytes, char* digest) {
    return !fail && checksum(bytes, digest);
  });
  CHECK(store.begin(Installation, 12));
  CHECK(store.put(identity(1), wire(64)) == Stored);
  const auto retained = image.files;
  fail = true;
  Entry entry; std::string loaded;
  CHECK(!store.peek(entry, loaded));
  CHECK(store.count() == 1 && store.corruptCount() == 0 && store.ioFailureCount() > 0);
  fail = false;
  CHECK(store.peek(entry, loaded) && loaded == wire(64));
  CHECK(!store.recoveryPending() && !store.degraded());
  CHECK(image.files == retained);
}

void filesystemQueryFailuresNeverUnderflowAdmission() {
  for (bool failTotal : {false, true}) {
    Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
    CHECK(store.begin(Installation, 12));
    image.totalQueries = image.usedQueries = 0;
    if (failTotal) image.failTotalAt = 1; else image.failUsedAt = 1;
    CHECK(!store.capacityReady());
    CHECK(image.totalQueries == 1 && image.usedQueries == 1);
    image.totalQueries = image.usedQueries = 0;
    CHECK(store.put(identity(1), wire(MaxFrameBytes)) == Unavailable);
    CHECK(image.totalQueries == 1 && image.usedQueries == 1);
    CHECK(image.files.empty() && store.count() == 0 && image.writes == 0);
    CHECK(store.ioFailureCount() > 0 && store.degraded());
  }
  for (bool failTotal : {false, true}) {
    Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
    CHECK(store.begin(Installation, 12));
    image.totalQueries = image.usedQueries = 0;
    // Admission has a valid snapshot; the next independent check fails after
    // commit. Preserve the durable event and report degradation without wrap.
    if (failTotal) image.failTotalAt = 2; else image.failUsedAt = 2;
    CHECK(store.put(identity(1), wire(MaxFrameBytes)) == Stored);
    CHECK(image.totalQueries == 2 && image.usedQueries == 2);
    CHECK(store.ioFailureCount() == 1 && store.degraded());
    CHECK(store.count() == 1 && image.committedCount() == 1);
    Entry entry; std::string loaded;
    CHECK(store.get(identity(1), entry, loaded) && loaded == wire(MaxFrameBytes));
  }
}
} // namespace

void confirmedCleanupDefersWithoutBlockingOtherEvents() {
  for (bool corrupted : {false, true}) {
    Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
    CHECK(store.begin(Installation, MaxEvents));
    const auto first = identity(1), second = identity(2);
    CHECK(store.put(first, wire(128)) == Stored);
    CHECK(store.put(second, wire(128, 'y')) == Stored);
    if (corrupted) image.files[eventPath(first)].back() ^= 1;
    else image.arm(Stage::Remove, Fault::FailBefore);
    CHECK(!store.erase(first));
    const auto protectedBytes = image.files.at(eventPath(first));
    store.defer(first);
    Entry next; std::string loaded;
    CHECK(store.peek(next, loaded));
    CHECK(!std::strcmp(next.identity.key, second.key));
    CHECK(image.files.at(eventPath(first)) == protectedBytes);
    CHECK(store.erase(second));
    if (corrupted) CHECK(store.corruptCount() > 0);
    else { expectOne(store, first, wire(128)); CHECK(store.erase(first)); }
  }
}

void deferralSkipsFlashReadsAllowsFallthroughAndSurvivesRecovery() {
  Image image; MemoryStorage fs(image); PriorityStore store(fs, checksum);
  CHECK(store.begin(Installation, MaxEvents));
  const auto first = identity(1), second = identity(2);
  CHECK(store.put(first, wire(128, 'a')) == Stored);
  CHECK(store.put(second, wire(128, 'b')) == Stored);

  // 1) Deferring first with RetryableRejection skips it without flash reads and serves second.
  store.defer(first, 1000, DeliveryDeferral::Reason::RetryableRejection); // 10s cooldown -> until 11000
  CHECK(store.deferredCount(1000) == 1);
  const size_t writesBeforeDup = image.writes;
  CHECK(store.put(first, wire(128, 'a')) == Duplicate);
  CHECK(image.writes == writesBeforeDup); // Zero flash writes on duplicate.
  Entry picked; std::string loaded;
  CHECK(store.peekReady(picked, loaded, 1000));
  CHECK(!std::strcmp(picked.identity.key, second.key));

  // 2) Deferring second leaves all entries cooling down -> peekReady returns false with ZERO flash reads.
  store.defer(second, 1000, DeliveryDeferral::Reason::PermanentRejection); // 60s cooldown -> until 61000
  CHECK(store.deferredCount(5000) == 2);
  const size_t readsBeforeSkip = image.reads;
  CHECK(!store.peekReady(picked, loaded, 5000));
  CHECK(image.reads == readsBeforeSkip);

  // 3) Transient recovery after I/O failure MUST preserve RAM deferral state.
  store.defer(first, 5000, DeliveryDeferral::Reason::Timeout); // 15s transient timeout -> until 20000
  image.failedReadPath = eventPath(second);
  image.remainingReadFailures = 1;
  CHECK(store.peek(picked, loaded)); // second fails read -> sets recoveryNeeded = true, then first succeeds.
  CHECK(store.recoveryPending());
  CHECK(store.peekReady(picked, loaded, 20000)); // Triggers recover(), then first is ready at 20000 while second stays deferred until 61000.
  CHECK(!std::strcmp(picked.identity.key, first.key));
  // Verify second is STILL cooling down after recover() at t=20000.
  store.defer(first, 20000, DeliveryDeferral::Reason::PermanentRejection);
  const size_t readsAfterRecover = image.reads;
  CHECK(!store.peekReady(picked, loaded, 30000));
  CHECK(image.reads == readsAfterRecover);

  // 4) clearTransientDeferrals clears Timeout only, preserving Rejection deferrals.
  store.defer(first, 30000, DeliveryDeferral::Reason::Timeout);
  store.clearTransientDeferrals();
  CHECK(store.deferredCount(30000) == 1); // Only second (PermanentRejection) remains deferred.
  CHECK(store.peekReady(picked, loaded, 30000));
  CHECK(!std::strcmp(picked.identity.key, first.key));
  CHECK(image.files.count(eventPath(first)) == 1 && image.files.count(eventPath(second)) == 1);

  // 5) UINT32_MAX wrap-safe cooldown.
  CHECK(store.erase(second));
  const uint32_t nearMax = UINT32_MAX - 2000;
  store.defer(first, nearMax, DeliveryDeferral::Reason::RetryableRejection);
  CHECK(store.deferredCount(uint32_t(nearMax + 9999)) == 1);
  CHECK(store.deferredCount(uint32_t(nearMax + 10000)) == 0);
}

int main() {
  const std::vector<std::pair<const char*, std::function<void()>>> tests = {
    {"roundtrip/exact duplicate/conflict", roundtripAndDuplicate},
    {"invalid identity and 2048-byte bound", invalidInputs},
    {"invalid begin fails closed", invalidBeginCannotAccept},
    {"12/120-event maximum-size capacity", capacityLimits},
    {"128-KiB reserve and capacity gate", reserveAndCapacityGate},
    {"write/flush/close/rename interruption matrix", insertionInterruptionMatrix},
    {"complete and incomplete temporary records ignored", tempNeverBecomesCommitted},
    {"uncertain committed write retry remains deliverable", committedReadbackRetry},
    {"corruption preserved and unrelated events readable", corruptionPreservedAndSkipped},
    {"metadata corruption/truncation/path mismatch", corruptionAndPathMismatch},
    {"old installation protected", foreignInstallationProtected},
    {"deletion bound to complete receipt identity", receiptIdentityDeletion},
    {"exact lookup binds identity and installation", exactLookupIdentityAndOwner},
    {"exact lookup respects initialization and bounded capacity", exactLookupInitializationAndCapacity},
    {"exact lookup revalidates current file contents", exactLookupRevalidatesContents},
    {"delete interruption matrix", deletionInterruptionMatrix},
    {"corrupt record protected from stale-index deletion", corruptRecordCannotBeDeletedFromStaleIndex},
    {"mount failure preserves all files", unavailableStoragePreserved},
    {"checksum failure cannot accept", hashFailureCannotAccept},
    {"transient peek I/O retries without loss or starvation", transientPeekFailureRecoversWithoutReboot},
    {"begin read I/O recovers without reboot and blocks new admission", beginReadFailureRecoversAndBlocksAdmission},
    {"partial/failed enumeration cannot silently omit events", listFailureDoesNotSilentlyLoseEvents},
    {"partial recovery retains previously known metadata", partialRecoveryKeepsPreviouslyKnownMetadata},
    {"orphan temporary bytes/count/completeness and preservation", orphanTemporaryDiagnosticsAndProtection},
    {"transient checksum failure is not corrupt data", transientChecksumFailureIsNotCorruption},
    {"filesystem info query failures never wrap free-space arithmetic", filesystemQueryFailuresNeverUnderflowAdmission},
    {"confirmed cleanup failure preserves bytes and permits other delivery", confirmedCleanupDefersWithoutBlockingOtherEvents},
    {"deferral skips flash reads, enables fallthrough, and survives recovery", deferralSkipsFlashReadsAllowsFallthroughAndSurvivesRecovery},
  };
  size_t failed = 0;
  for (const auto& test : tests) {
    try { test.second(); std::printf("PASS %s\n", test.first); }
    catch (const std::exception& error) {
      ++failed; std::fprintf(stderr, "FAIL %s: %s\n", test.first, error.what());
    }
  }
  std::printf("Production PriorityStore: %zu/%zu groups PASS; physical LittleFS/power-loss NOT RUN\n",
              tests.size() - failed, tests.size());
  return failed ? 1 : 0;
}
