#pragma once
#include "EnrollmentValidation.h"

namespace Enrollment {
// The storage adapter distinguishes a missing file from a failed inspection.
// No operation formats storage, edits an existing bundle or touches a queue.
enum class Result {
  Ready, Missing, MissingPartition, MountFailed, InvalidKey, InvalidDefaults,
  InvalidCredential, InvalidArguments, Exists, InvalidTrust, HardwareMismatch,
  GatewayMissing, InvalidGateway, GatewayMismatch, NodeMismatch, Partial,
  ReadFailed, QueuePresent, ScanFailed, CreateFailed, WriteFailed, SyncFailed,
  CloseFailed, VerifyFailed, RemoveFailed, PartialRemoval, Empty, Removed
};
const char* diagnostic(Result result);
struct Identity {
  const char* hardware;
  const char* node;
  bool gateway;
};
struct Defaults {
  const char* installation;
  int site;
  const char* ntp;
};
struct Material {
  uint8_t key[32]{};
  char installation[37]{};
  int site = 0;
  char credential[64]{};
  char ntp[254]{};
};
constexpr const char* DeviceFile = "/device-trust.json";
constexpr const char* GatewayFile = "/gateway-credentials.json";

enum class FileState { Absent, Present, Error };
struct Storage {
  virtual FileState probe(const char* name) = 0;
  virtual bool read(const char* name, char* data, size_t capacity) = 0;
  virtual Result create(const char* name, const char* data, size_t length) = 0;
  virtual bool remove(const char* name) = 0;
  virtual Result queues() = 0;
protected:
  ~Storage() = default;
};
Result inspect(Storage& storage, Identity id, Material& out);
Result provision(Storage& storage, Identity id, Defaults defaults, const char* key, const char* credential);
Result previewRemoval(Storage& storage);
Result removeTrust(Storage& storage);

// Split only complete command tokens. Never accept truncated keys or echo input.
inline bool command(const char* line, const char* token) {
  const size_t n = strlen(token);
  return !strncmp(line, token, n) && (!line[n] || line[n] == ' ' || line[n] == '\t');
}
inline char* argument(char*& p) {
  p += strspn(p, " \t");
  if (!*p) return nullptr;
  char* token = p;
  p += strcspn(p, " \t");
  if (*p) *p++ = '\0';
  return token;
}
inline Result arguments(char* args, bool gateway, char*& key, char*& credential) {
  key = argument(args);
  credential = argument(args);
  if (!key || argument(args) || (!gateway && credential)) return Result::InvalidArguments;
  uint8_t decoded[32];
  if (!decodeKey(key, decoded)) return Result::InvalidKey;
  if (gateway && !gatewayCredential(credential)) return Result::InvalidCredential;
  return Result::Ready;
}
inline bool confirmation(char* args, const char* chip) {
  const char* action = argument(args);
  const char* hardware = argument(args);
  return action && !strcmp(action, "confirm") && hardware && !strcmp(hardware, chip) && !argument(args);
}
}
