#include "../../ComPallete/EnrollmentStore.h"
#include "../../ComPallete/CertificateTransfer.h"
#include "../../ComPallete/WireAuthentication.h"
#include <cassert>
#include <cstdio>
#include <map>
#include <string>
#ifndef _WIN32
#include "../../ComPallete/TrustFiles.h"
#include <sys/stat.h>
#endif

using namespace Enrollment;
static const Identity gateway{"ABCDEF", "GW-TEST", true}, wearable{"ABCDEF", "TEST", false};
static const Defaults defaults{"11111111-1111-4111-8111-111111111111", 1, "clock.local"};
static const std::string key(64, 'a'), credential(43, 'b');

struct Fake : Storage {
  std::map<std::string, std::string> files;
  Result createError = Result::Ready, queueState = Result::Ready;
  std::string failedFile;
  bool unreadable = false, uncertain = false, pretendDeleted = false;
  FileState probe(const char* name) override {
    return uncertain ? FileState::Error : files.count(name) ? FileState::Present : FileState::Absent;
  }
  bool read(const char* name, char* out, size_t capacity) override {
    if (unreadable || !files.count(name) || files.at(name).size() >= capacity) return false;
    strcpy(out, files.at(name).c_str());
    return true;
  }
  Result create(const char* name, const char* data, size_t length) override {
    if (failedFile == name) return createError;
    return files.emplace(name, std::string(data, length)).second ? Result::Ready : Result::Exists;
  }
  bool remove(const char* name) override {
    return pretendDeleted || (failedFile != name && files.erase(name) == 1);
  }
  Result queues() override { return queueState; }
};

static Result enroll(Storage& storage, Identity id = gateway) {
  return provision(storage, id, defaults, key.c_str(), id.gateway ? credential.c_str() : nullptr);
}

int main(int argc, char** argv) {
  assert(argc == 2 && argv[1]);
  assert(!command("apikey SECRET", "api") && !command("trust-initx", "trust-init"));
  assert(command("trust-init", "trust-init"));
  char *k, *c;
  char empty[] = "", wrong[] = " confirm OTHER", good[] = " confirm ABCDEF ", extra[] = "confirm ABCDEF yes";
  assert(arguments(empty, true, k, c) == Result::InvalidArguments);
  assert(!confirmation(wrong, gateway.hardware) && !confirmation(extra, gateway.hardware));
  assert(confirmation(good, gateway.hardware));
  auto only = key;
  assert(arguments(&only[0], true, k, c) == Result::InvalidCredential);
  auto both = "  " + key + "\t" + credential + " ";
  assert(arguments(&both[0], true, k, c) == Result::Ready && key == k && credential == c);
  auto longKey = key + "a";
  assert(arguments(&longKey[0], false, k, c) == Result::InvalidKey);
  auto more = key + " " + credential + " x";
  assert(arguments(&more[0], true, k, c) == Result::InvalidArguments);
  Material loaded;
  Fake f;
  assert(inspect(f, gateway, loaded) == Result::Missing && removeTrust(f) == Result::Empty);
  assert(enroll(f, wearable) == Result::Ready);
  assert(inspect(f, gateway, loaded) == Result::GatewayMissing && !loaded.key[0]);
  assert(inspect(f, wearable, loaded) == Result::Ready);
  assert(removeTrust(f) == Result::Removed);
  assert(enroll(f) == Result::Ready);
  const auto original = f.files;
  assert(inspect(f, wearable, loaded) == Result::Ready && !*loaded.credential); // USB pre-configuration
  assert(inspect(f, gateway, loaded) == Result::Ready && credential == loaded.credential);
  assert(inspect(f, {"OTHER", gateway.node, true}, loaded) == Result::HardwareMismatch);
  assert(inspect(f, {gateway.hardware, "OTHER", true}, loaded) == Result::NodeMismatch);
  assert(!loaded.key[0] && !*loaded.credential && !*loaded.installation);
  assert(enroll(f) == Result::Exists && original == f.files);
  f.files[DeviceFile] += "\r\n";
  assert(inspect(f, gateway, loaded) == Result::Ready);
  f.files[DeviceFile] += "{}";
  assert(inspect(f, gateway, loaded) == Result::InvalidTrust);
  f.files = original;
  f.files[GatewayFile] += "unexpected";
  assert(inspect(f, gateway, loaded) == Result::InvalidGateway);
  f.files[GatewayFile] = "{}";
  assert(inspect(f, gateway, loaded) == Result::InvalidGateway);
  f.files[DeviceFile] = "{";
  assert(inspect(f, gateway, loaded) == Result::InvalidTrust);
  assert(enroll(f) == Result::Exists && f.files[DeviceFile] == "{");
  f.files = original;
  f.uncertain = true;
  assert(removeTrust(f) == Result::ScanFailed && original == f.files);
  f.uncertain = false;
  for (const auto failure : {Result::QueuePresent, Result::ScanFailed}) {
    f.queueState = failure;
    assert(removeTrust(f) == failure && f.files == original);
    Fake emptyStorage;
    emptyStorage.queueState = failure;
    assert(enroll(emptyStorage) == failure && emptyStorage.files.empty());
  }
  f.queueState = Result::Ready;
  f.pretendDeleted = true;
  assert(removeTrust(f) == Result::RemoveFailed && original == f.files);
  f.pretendDeleted = false;
  f.failedFile = GatewayFile;
  assert(removeTrust(f) == Result::PartialRemoval && inspect(f, gateway, loaded) == Result::Partial);
  f.failedFile.clear();
  assert(removeTrust(f) == Result::Removed);
  for (const auto failure : {Result::CreateFailed, Result::WriteFailed, Result::SyncFailed, Result::CloseFailed}) {
    Fake fail;
    fail.failedFile = DeviceFile;
    fail.createError = failure;
    assert(enroll(fail) == failure && inspect(fail, gateway, loaded) == Result::Partial);
    assert(enroll(fail) == Result::Exists && !fail.files.count(DeviceFile));
  }
  f.unreadable = true;
  assert(enroll(f) == Result::VerifyFailed && inspect(f, gateway, loaded) == Result::ReadFailed);
#ifndef _WIN32
  TrustFiles real(argv[1]);
  Certificates::Transfer transfer;
  strcpy(transfer.expected[0], "authorized");
  assert(!transfer.append(2, "0", "41") && !transfer.append(1, "0", "41"));
  assert(!transfer.append(0, "3", "41") && !transfer.append(0, "0", "00"));
  assert(transfer.append(0, "0", "50454d") && transfer.used == 3);
  assert(!transfer.append(0, "0", "43") && transfer.append(0, "3", "0a"));
  assert(!strcmp(transfer.pem, "PEM\n"));
  transfer.complete();
  assert(!transfer.append(0, "0", "41"));
  assert(real.queues() == Result::Ready);
  assert(real.create("/mqtt-ca.pem", "test", 4) == Result::Ready);
  assert(enroll(real) == Result::Ready);
  assert(real.create(DeviceFile, "bad", 3) == Result::Exists);
  for (int boot = 0; boot < 10; ++boot) {
    TrustFiles reopened(argv[1]);
    assert(inspect(reopened, gateway, loaded) == Result::Ready && credential == loaded.credential);
  }
  assert(mkdir((std::string(argv[1]) + "/priority").c_str(), 0700) == 0);
  char pem[4097] = "test material", digest[65], check[1024], originalTrust[1024], originalLogin[1024];
  assert(real.read(DeviceFile, originalTrust, sizeof(originalTrust)));
  assert(real.read(GatewayFile, originalLogin, sizeof(originalLogin)));
  assert(real.create("/priority/preserved.evt", "alert", 5) == Result::Ready);
  assert(!real.publishCertificate(true, pem, sizeof(pem), "corrupt"));
  assert(real.read("/mqtt-ca.pem", check, sizeof(check)) && !strcmp(check, "test"));
  assert(WireAuthentication::storageSha256(pem, strlen(pem), digest));
  for (bool mqtt : {true, false}) {
    assert(real.publishCertificate(mqtt, pem, sizeof(pem), digest));
    assert(real.read(mqtt ? "/mqtt-ca.pem" : "/http-ca.pem", check, sizeof(check)) && !strcmp(check, "test material"));
    assert(real.read(DeviceFile, check, sizeof(check)) && !strcmp(originalTrust, check));
    assert(real.read(GatewayFile, check, sizeof(check)) && !strcmp(originalLogin, check));
    assert(real.read("/priority/preserved.evt", check, sizeof(check)) && !strcmp(check, "alert"));
  }
  assert(real.remove("/priority/preserved.evt"));
  for (const char* file : {"/priority/alert.evt", "/priority/unindexed.tmp", "/compallette_queue.bak"}) {
    assert(real.create(file, "x", 1) == Result::Ready);
    assert(removeTrust(real) == Result::QueuePresent && real.probe(DeviceFile) == FileState::Present);
    assert(real.remove(file));
  }
  assert(removeTrust(real) == Result::Removed && real.probe("/mqtt-ca.pem") == FileState::Present);
  assert(enroll(real) == Result::Ready);
#endif
  puts("Enrollment commands, storage faults, partial recovery and identity checks PASS");
}
