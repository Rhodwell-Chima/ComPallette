#include "DeviceTrust.h"
#include "Logging.h"
#include "NodeConfigManager.h"
#include "Config.h"
#include "WireAuthentication.h"
#include "TrustFiles.h"
#include <esp_littlefs.h>
#include <esp_partition.h>
#include <LittleFS.h>
#include <mbedtls/md.h>
#include <esp_timer.h>
#include <esp_system.h>
#include <sys/time.h>
#include <freertos/FreeRTOS.h>
namespace {
using Enrollment::Result;
TrustFiles storage("/littlefs");
bool gatewayLoaded = false;
char boundNode[24] = {};
Result mountTrust() {
  if (!esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_ANY, "spiffs"))
    return Result::MissingPartition;
  return esp_littlefs_mounted("spiffs") || LittleFS.begin(false, "/littlefs", 10, "spiffs")
    ? Result::Ready : Result::MountFailed;
}
Enrollment::Identity currentIdentity() {
  return {nodeConfigManager.getChipId(), nodeConfigManager.getDeviceId(),
          nodeConfigManager.getRole() == ROLE_GATEWAY};
}
const char* fileStatus(const char* name) {
  switch (storage.probe(name)) {
    case Enrollment::FileState::Present: return "EXISTS";
    case Enrollment::FileState::Absent: return "NOT FOUND";
    default: return "INSPECTION FAILED";
  }
}
uint8_t key[32] = {};
int enrolledSite = 0;
char installationId[37] = {};
char bootChallenge[33] = {};
char syncChallenge[33] = {};
bool configured = false;
uint32_t requestAt = 0;
Observation::TrustedClock trustedClock;
portMUX_TYPE clockMux = portMUX_INITIALIZER_UNLOCKED;

void publishEnrollmentClockState(bool enrolled) {
  portENTER_CRITICAL(&clockMux);
  trustedClock = {};
  trustedClock.enrolled = enrolled;
  portEXIT_CRITICAL(&clockMux);
}

void deactivate() {
  enrolledSite = 0;
  configured = false;
  publishEnrollmentClockState(false);
  memset(key, 0, sizeof(key));
  memset(bootChallenge, 0, sizeof(bootChallenge));
  memset(syncChallenge, 0, sizeof(syncChallenge));
  installationId[0] = boundNode[0] = 0;
  gatewayLoaded = false;
  nodeConfigManager.clearGatewayCredential();
}
void nonce(char* output) {
  uint8_t bytes[16]; esp_fill_random(bytes, sizeof(bytes));
  for (size_t i = 0; i < sizeof(bytes); ++i) sprintf(output + i * 2, "%02x", bytes[i]);
}
bool digest(const String& input, char* output) {
  return WireAuthentication::mac(key, input.c_str(), input.length(), output);
}
}

bool DeviceTrust::begin() {
  deactivate();
  Enrollment::Material material;
  Result result = mountTrust();
  const auto id = currentIdentity();
  if (result == Result::Ready) result = Enrollment::inspect(storage, id, material);
  if (result != Result::Ready) {
    Serial.printf("[TRUST] %s\n", Enrollment::diagnostic(result));
    return false;
  }
  if (id.gateway) {
    if (!nodeConfigManager.loadGatewayCredential(material.credential)) return false;
    gatewayLoaded = true;
    strlcpy(boundNode, id.node, sizeof(boundNode));
    if (*material.ntp) configTime(0, 0, material.ntp);
  }
  memcpy(key, material.key, sizeof(key));
  enrolledSite = material.site;
  strlcpy(installationId, material.installation, sizeof(installationId));
  nonce(bootChallenge);
  configured = true;
  publishEnrollmentClockState(true);
  return true;
}

Enrollment::Result DeviceTrust::provision(const char* hexKey, const char* gatewayCredential) {
  const Result mount = mountTrust();
  if (mount != Result::Ready) return mount;
  return Enrollment::provision(storage, currentIdentity(),
    {DEFAULT_INSTALLATION_ID, DEFAULT_SITE_ID, DEFAULT_NTP_HOST}, hexKey, gatewayCredential);
}

Enrollment::Result DeviceTrust::previewWipe() {
  const Result mount = mountTrust();
  return mount == Result::Ready ? Enrollment::previewRemoval(storage) : mount;
}

Enrollment::Result DeviceTrust::wipe() {
  const Result result = previewWipe();
  if (result != Result::Ready) return result;
  deactivate();
  return Enrollment::removeTrust(storage);
}

void DeviceTrust::printStatus() {
  const auto id = currentIdentity();
  Serial.println("\n----- LOCAL DEVICE TRUST & ENROLLMENT -----");
  Serial.printf("  Enrollment State : %s\n", ready() ? "ENROLLED & ACTIVE" : "INACTIVE");
  Serial.printf("  Hardware Chip ID : %s\n  Node ID / Role   : %s (%s)\n",
                id.hardware, id.node, nodeRoleToString(nodeConfigManager.getRole()));
  Serial.printf("  Commissioned     : %s\n", nodeConfigManager.isProvisioned() ? "YES" : "NO");
  Serial.printf("  Installation ID  : %s\n", ready() ? installationId : "(none)");
  Serial.printf("  Boot Nonce       : %s\n", ready() ? bootChallenge : "(none)");
  Serial.printf("  Clock Status     : %s\n", clockValid() ? "SYNCHRONIZED" : "UNSYNCHRONIZED");
  Result result = mountTrust();
  if (result == Result::Ready) {
    size_t total = 0, used = 0;
    if (esp_littlefs_info("spiffs", &total, &used) == ESP_OK && total && used <= total)
      Serial.printf("  LittleFS Storage : %u KB total, %u KB used (spiffs)\n", unsigned(total/1024), unsigned(used/1024));
    else Serial.println("  LittleFS Storage : MOUNTED, usage unknown");
    Serial.printf("  /device-trust    : %s\n  /gateway-cred    : %s\n", fileStatus(Enrollment::DeviceFile), fileStatus(Enrollment::GatewayFile));
    Serial.printf("  /mqtt-ca.pem     : %s\n  /http-ca.pem     : %s\n", fileStatus("/mqtt-ca.pem"), fileStatus("/http-ca.pem"));
    Enrollment::Material material;
    result = Enrollment::inspect(storage, id, material);
    if (result == Result::Ready) {
      Serial.printf("  Stored site      : %d\n", material.site);
      if (!ready()) Serial.println("  Restart to activate the validated files.");
    }
  } else Serial.println("  LittleFS Storage : NOT MOUNTED");
  Serial.printf("  Local check      : %s\n\n", Enrollment::diagnostic(result));
}
bool DeviceTrust::ready() {
  return configured && gatewayLoaded == (nodeConfigManager.getRole() == ROLE_GATEWAY)
    && (!gatewayLoaded || !strcmp(boundNode, nodeConfigManager.getDeviceId()));
}
const char* DeviceTrust::installation() { return installationId; }
int DeviceTrust::site() { return enrolledSite; }

// Separate domains prevent a USB status proof from authorizing a write.
static bool certificateMac(const char* kind, const char* challenge, const char* mqtt, const char* http,
                           char* proof, const char* signature) {
  if (!DeviceTrust::ready() || !gatewayLoaded) return false;
  char body[320];
  int length = snprintf(body, sizeof(body), "%s|%s|%d|%s|%s|%s|%s|%s", kind, installationId,
                        enrolledSite, DeviceTrust::hardware(), boundNode, challenge, mqtt, http);
  if (length <= 0 || size_t(length) >= sizeof(body)) return false;
  return proof ? WireAuthentication::mac(key, body, length, proof)
               : WireAuthentication::verify(key, body, length, signature);
}
bool DeviceTrust::certificateProof(const char* challenge, const char* mqtt, const char* http, char output[65]) {
  return certificateMac("CA-READ1", challenge, mqtt, http, output, nullptr);
}
bool DeviceTrust::authorizeCertificates(const char* challenge, const char* mqtt, const char* http, const char* signature) {
  return certificateMac("CA-WRITE1", challenge, mqtt, http, nullptr, signature);
}
const char* DeviceTrust::hardware() { return nodeConfigManager.getChipId(); }
const char* DeviceTrust::bootNonce() { return bootChallenge; }
bool DeviceTrust::clockValid() {
  return captureEventNow().quality == Observation::ClockQuality::SignedSync;
}
int64_t DeviceTrust::nowSeconds() {
  return nowMilliseconds() / 1000;
}
int64_t DeviceTrust::nowMilliseconds() {
  return captureEventNow().capturedAtMs;
}
Observation::Capture DeviceTrust::captureEventNow() {
  const int64_t micros = esp_timer_get_time();
  const uint64_t uptime = micros > 0 ? uint64_t(micros / 1000) : 0;
  Observation::TrustedClock snapshot;
  // Only a small value copy is protected. No I2C, allocation, crypto, logging,
  // filesystem or network operation occurs with this spinlock held.
  portENTER_CRITICAL(&clockMux);
  snapshot = trustedClock;
  portEXIT_CRITICAL(&clockMux);
  return Observation::capture(snapshot, uptime);
}
bool DeviceTrust::sign(JsonDocument& body, JsonObject frame) {
  if (!ready()) return false;
  body["installation_id"] = installationId;
  body["hardware_id"] = nodeConfigManager.getChipId();
  body["boot_nonce"] = bootChallenge;
  if (body.overflowed() || measureJson(body) > 2048) return false;
  String encoded;
  if (!serializeJson(body, encoded)) return false;
  char mac[65];
  if (!digest(encoded, mac)) return false;
  frame["signed_body"] = encoded;
  frame["mac"] = mac;
  frame["hardware_id"] = nodeConfigManager.getChipId();
  return true;
}
bool DeviceTrust::encodeOperational(JsonDocument& body, String& output) {
  if (!ready()) return false;
  body["ver"] = 3;
  // Capture metadata is frozen by event creation, not by transmission/replay.
  if (!body["capture_uptime_ms"].is<uint64_t>() || !body["clock_quality"].is<const char*>()
      || !body.containsKey("captured_at_ms")) return false;
  StaticJsonDocument<3072> frame;
  if (!sign(body, frame.to<JsonObject>())) return false;
  frame["ver"] = 3;
  if (frame.overflowed() || measureJson(frame) > 2048) return false;
  output = "";
  return serializeJson(frame, output) > 0;
}
void DeviceTrust::clockRequest(JsonObject payload) {
  if (!ready()) return;
  nonce(syncChallenge); requestAt = millis();
  StaticJsonDocument<512> body;
  body["kind"] = "TIME_REQUEST";
  body["sync_nonce"] = syncChallenge;
  sign(body, payload["clock_request"].to<JsonObject>());
}
bool DeviceTrust::verifyPersistenceReceipt(JsonVariantConst frame, const Receipts::Identity& expected) {
  if (!ready() || !expected.installation || !expected.hardware || !expected.sender
      || strcmp(expected.installation, installationId) || strcmp(expected.hardware, nodeConfigManager.getChipId())
      || strcmp(expected.sender, nodeConfigManager.getDeviceId())
      || !frame["signed_body"].is<const char*>() || !frame["mac"].is<const char*>()) return false;
  const JsonString encoded = frame["signed_body"].as<JsonString>();
  const size_t length = encoded.size();
  if (length > 2048 || !WireAuthentication::verify(key, encoded.c_str(), length, frame["mac"].as<const char*>())) return false;
  StaticJsonDocument<1536> body;
  if (deserializeJson(body, encoded.c_str(), length, DeserializationOption::NestingLimit(6))) return false;
  if (body["kind"] != "PERSISTENCE_RECEIPT" || body["status"] != "PERSISTED"
      || !body["seq"].is<uint32_t>()) return false;
  const Receipts::Identity actual{body["installation_id"] | "", body["hardware_id"] | "",
    body["sender"] | "", body["event_type"] | "", body["body_digest"] | "", body["seq"].as<uint32_t>()};
  // Deliberately independent of the current boot and wall-clock validity:
  // a receipt for retained bytes must remain usable after an ordinary restart.
  return Receipts::matches(expected, actual);
}
bool DeviceTrust::decode(JsonVariantConst frame, JsonDocument& body) {
  if (!ready() || !frame["signed_body"].is<const char*>() || !frame["mac"].is<const char*>()) return false;
  String encoded = frame["signed_body"].as<String>();
  String supplied = frame["mac"].as<String>();
  if (encoded.length() > 1536 || supplied.length() != 64) return false;
  char expected[65];
  if (!digest(encoded, expected)) return false;
  uint8_t difference = 0;
  for (size_t i = 0; i < 64; ++i) difference |= expected[i] ^ supplied[i];
  if (difference || deserializeJson(body, encoded)) return false;
  return String(body["installation_id"] | "") == installationId
    && String(body["hardware_id"] | "") == nodeConfigManager.getChipId()
    && String(body["boot_nonce"] | "") == bootChallenge;
}
bool DeviceTrust::applyTime(JsonVariantConst body) {
  if (String(body["kind"] | "") != "TIME_RESPONSE" || !syncChallenge[0]
      || String(body["sync_nonce"] | "") != syncChallenge || millis() - requestAt > 15000) return false;
  int64_t epoch = body["server_time_ms"] | 0LL;
  if (epoch < 1700000000000LL) return false;
  const int64_t micros = esp_timer_get_time();
  portENTER_CRITICAL(&clockMux);
  trustedClock.epochMs = epoch;
  trustedClock.synchronizedUptimeMs = micros > 0 ? uint64_t(micros / 1000) : 0;
  trustedClock.enrolled = configured;
  portEXIT_CRITICAL(&clockMux);
  syncChallenge[0] = 0; // A signed response is accepted once, for this challenge.
  timeval value = { static_cast<time_t>(epoch / 1000), static_cast<suseconds_t>((epoch % 1000) * 1000) };
  settimeofday(&value, nullptr);
  return true;
}
