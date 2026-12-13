#include "EnrollmentStore.h"
#include <ArduinoJson.h>

namespace Enrollment {
const char* diagnostic(Result result) {
  switch (result) {
    case Result::Ready: return "READY - local enrollment validated; check uplink separately";
    case Result::Missing: return "UNENROLLED - use trust-init for enrollment requirements";
    case Result::MissingPartition: return "PARTITION_MISSING - expected spiffs; verify board and partition scheme";
    case Result::MountFailed: return "MOUNT_FAILED - preserve flash and inspect the LittleFS image over USB";
    case Result::InvalidKey: return "INVALID_KEY - supply exactly 64 hexadecimal characters";
    case Result::InvalidDefaults: return "INVALID_DEFAULTS - check installation UUID, site and time host";
    case Result::InvalidCredential: return "INVALID_CREDENTIAL - use 32-63 letters, digits, _ or -";
    case Result::InvalidArguments: return "USAGE - supply the protected enrollment values for this role";
    case Result::Exists: return "ALREADY_PRESENT - inspect trust; existing files were preserved";
    case Result::InvalidTrust: return "INVALID_TRUST_FILE - inspect the protected device bundle";
    case Result::HardwareMismatch: return "HARDWARE_MISMATCH - check bundle and chip ID";
    case Result::GatewayMissing: return "GATEWAY_CREDENTIAL_MISSING - restore the matching gateway bundle";
    case Result::InvalidGateway: return "INVALID_GATEWAY_FILE - inspect the protected gateway bundle";
    case Result::GatewayMismatch: return "GATEWAY_CONTEXT_MISMATCH - check installation, site and hardware";
    case Result::NodeMismatch: return "GATEWAY_ID_MISMATCH - check the registered node ID";
    case Result::Partial: return "PARTIAL_ENROLLMENT - gateway file without device trust; inspect both files";
    case Result::ReadFailed: return "READ_FAILED - check file size, access and storage health";
    case Result::QueuePresent: return "QUEUE_PRESENT - reconcile retained events before maintenance";
    case Result::ScanFailed: return "SCAN_FAILED - storage inventory uncertain; maintenance blocked";
    case Result::CreateFailed: return "CREATE_FAILED - inspect storage access and free space";
    case Result::WriteFailed: return "WRITE_FAILED - inspect storage and any incomplete files";
    case Result::SyncFailed: return "SYNC_FAILED - inspect storage and any incomplete files";
    case Result::CloseFailed: return "CLOSE_FAILED - inspect storage and any incomplete files";
    case Result::VerifyFailed: return "VERIFY_FAILED - inspect stored files; operation unconfirmed";
    case Result::RemoveFailed: return "REMOVE_FAILED - inspect file access and retry after verification";
    case Result::PartialRemoval: return "PARTIAL_REMOVAL - trust disabled; inspect remaining gateway file";
    case Result::Empty: return "ALREADY_EMPTY - no enrollment files to remove";
    case Result::Removed: return "REMOVED - both enrollment files confirmed absent";
  }
  return "UNKNOWN - inspect storage";
}

namespace {
// ArduinoJson stops at the end of the first object. A damaged or appended
// bundle must not be accepted just because it starts with valid credentials.
bool parseBundle(JsonDocument& doc, const char* data) {
  struct Reader {
    const char* cursor;
    int read() { return *cursor ? static_cast<unsigned char>(*cursor++) : -1; }
  } reader{data};
  if (deserializeJson(doc, reader, DeserializationOption::NestingLimit(3))) return false;
  return doc.is<JsonObject>() && reader.cursor[strspn(reader.cursor, " \t\r\n")] == '\0';
}

const char* field(JsonVariantConst value) {
  if (!value.is<const char*>()) return "";
  const JsonString text = value.as<JsonString>();
  return text.size() == strlen(text.c_str()) ? text.c_str() : "";
}

Result load(Storage& storage, Identity id, Material& out) {
  const auto device = storage.probe(DeviceFile);
  const auto gateway = storage.probe(GatewayFile);
  if (device == FileState::Error || gateway == FileState::Error) return Result::ReadFailed;
  if (device == FileState::Absent)
    return gateway == FileState::Present ? Result::Partial : Result::Missing;
  char data[1024];
  StaticJsonDocument<1024> doc;
  if (!storage.read(DeviceFile, data, sizeof(data))) return Result::ReadFailed;
  if (!parseBundle(doc, data)) return Result::InvalidTrust;
  const char* uuid = field(doc["installation_id"]);
  const char* host = field(doc["ntp_host"]);
  if (!installation(uuid) || !doc["site_id"].is<int>() || doc["site_id"].as<int>() <= 0
      || !decodeKey(field(doc["key"]), out.key) || strlen(host) >= sizeof(out.ntp))
    return Result::InvalidTrust;
  if (strcmp(field(doc["hardware_id"]), id.hardware)) return Result::HardwareMismatch;
  strcpy(out.installation, uuid);
  strcpy(out.ntp, host);
  out.site = doc["site_id"].as<int>();
  // The USB wizard installs both files before it assigns the gateway role.
  if (!id.gateway) return Result::Ready;
  if (gateway == FileState::Absent) return Result::GatewayMissing;
  if (!storage.read(GatewayFile, data, sizeof(data))) return Result::ReadFailed;
  if (!parseBundle(doc, data)
      || !gatewayCredential(field(doc["credential"]))) return Result::InvalidGateway;
  if (strcmp(field(doc["installation_id"]), out.installation)
      || strcmp(field(doc["hardware_id"]), id.hardware)
      || !doc["site_id"].is<int>() || doc["site_id"].as<int>() != out.site)
    return Result::GatewayMismatch;
  if (strcmp(field(doc["node_id"]), id.node)) return Result::NodeMismatch;
  strcpy(out.credential, field(doc["credential"]));
  return Result::Ready;
}

Result save(Storage& storage, const char* name, const JsonDocument& doc) {
  char encoded[768];
  if (doc.overflowed() || measureJson(doc) >= sizeof(encoded)) return Result::WriteFailed;
  const size_t bytes = serializeJson(doc, encoded, sizeof(encoded));
  if (!bytes || bytes != measureJson(doc)) return Result::WriteFailed;
  return storage.create(name, encoded, bytes);
}
}

Result inspect(Storage& storage, Identity id, Material& out) {
  out = {};
  const Result result = load(storage, id, out);
  if (result != Result::Ready) out = {};
  return result;
}

Result provision(Storage& storage, Identity id, Defaults defaults, const char* key, const char* credential) {
  uint8_t decoded[32];
  if (!decodeKey(key, decoded)) return Result::InvalidKey;
  if (!installation(defaults.installation) || defaults.site <= 0 || !defaults.ntp || strlen(defaults.ntp) > 253)
    return Result::InvalidDefaults;
  if (id.gateway && !gatewayCredential(credential)) return Result::InvalidCredential;
  if (!id.gateway && credential) return Result::InvalidArguments;
  const auto preflight = previewRemoval(storage);
  if (preflight != Result::Empty) return preflight == Result::Ready ? Result::Exists : preflight;
  const auto queues = storage.queues();
  if (queues != Result::Ready) return queues;

  StaticJsonDocument<768> doc;
  doc["hardware_id"] = id.hardware;
  doc["installation_id"] = defaults.installation;
  doc["site_id"] = defaults.site;
  // Publish the device file last. Interrupted gateway creation cannot activate
  // just the device key on a subsequent configuration reset.
  if (id.gateway) {
    doc["node_id"] = id.node;
    doc["credential_version"] = 1;
    doc["credential"] = credential;
    const auto result = save(storage, GatewayFile, doc);
    if (result != Result::Ready) return result;
    doc.remove("node_id");
    doc.remove("credential_version");
    doc.remove("credential");
  }
  doc["key"] = key;
  doc["ntp_host"] = defaults.ntp;
  const auto result = save(storage, DeviceFile, doc);
  if (result != Result::Ready) return result;
  Material stored;
  const auto verified = inspect(storage, id, stored);
  if (verified != Result::Ready || memcmp(decoded, stored.key, sizeof(decoded))
      || strcmp(stored.installation, defaults.installation) || stored.site != defaults.site
      || strcmp(stored.ntp, defaults.ntp) || (id.gateway && strcmp(stored.credential, credential)))
    return Result::VerifyFailed;
  return Result::Ready;
}

Result previewRemoval(Storage& storage) {
  const auto device = storage.probe(DeviceFile);
  const auto gateway = storage.probe(GatewayFile);
  if (device == FileState::Error || gateway == FileState::Error) return Result::ScanFailed;
  if (device == FileState::Absent && gateway == FileState::Absent) return Result::Empty;
  return storage.queues();
}

Result removeTrust(Storage& storage) {
  const auto check = previewRemoval(storage);
  if (check != Result::Ready) return check;
  bool removedDevice = false;
  for (const char* name : {DeviceFile, GatewayFile}) {
    const auto before = storage.probe(name);
    if (before == FileState::Absent) continue;
    if (before == FileState::Error || !storage.remove(name) || storage.probe(name) != FileState::Absent)
      return removedDevice ? Result::PartialRemoval : Result::RemoveFailed;
    removedDevice = true;
  }
  return storage.probe(DeviceFile) == FileState::Absent && storage.probe(GatewayFile) == FileState::Absent
    ? Result::Removed : Result::VerifyFailed;
}
}
