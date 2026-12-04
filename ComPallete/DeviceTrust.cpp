#include "DeviceTrust.h"
#include "Logging.h"
#include "NodeConfigManager.h"
#include "Config.h"
#include "WireAuthentication.h"
#include "EnrollmentValidation.h"
#include <LittleFS.h>
#include <mbedtls/md.h>
#include <esp_timer.h>
#include <esp_system.h>
#include <sys/time.h>
#include <freertos/FreeRTOS.h>
#include <fcntl.h>
#include <unistd.h>

static const char* const TRUST_TAG = "CP_TRUST";

namespace {
uint8_t key[32] = {};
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

bool writeNewTrustFile(const char* path, const JsonDocument& document) {
  // Exclusive creation preserves existing material, including damaged files.
  // A partial new file is retained for explicit maintenance, never replaced.
  String encoded;
  if (!serializeJson(document, encoded)) return false;
  const int descriptor = ::open(path, O_WRONLY | O_CREAT | O_EXCL, 0600);
  if (descriptor < 0) return false;
  FILE* stream = fdopen(descriptor, "w");
  if (!stream) { ::close(descriptor); return false; }
  bool ok = fwrite(encoded.c_str(), 1, encoded.length(), stream) == encoded.length();
  if (fflush(stream) != 0) ok = false;
  if (fsync(descriptor) != 0) ok = false;
  if (fclose(stream) != 0) ok = false;
  return ok;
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
  configured = false;
  memset(key, 0, sizeof(key));
  installationId[0] = '\0';
  publishEnrollmentClockState(false);
  if (!LittleFS.begin(false)) return false; // Preserve trust and events on mount failure.

  File file = LittleFS.open("/device-trust.json", "r");
  StaticJsonDocument<1024> document;
  if (!file || deserializeJson(document, file)) {
    if (file) file.close();
    return false;
  }
  file.close();
  const String hardware = document["hardware_id"] | "";
  const String installation = document["installation_id"] | "";
  const String hex = document["key"] | "";
  if (hardware != nodeConfigManager.getChipId() || !Enrollment::installation(installation.c_str())
      || !document["site_id"].is<int>() || document["site_id"].as<int>() <= 0
      || !Enrollment::decodeKey(hex.c_str(), key)) return false;
  strlcpy(installationId, installation.c_str(), sizeof(installationId));
  nonce(bootChallenge);
  if (nodeConfigManager.getRole() == ROLE_GATEWAY) {
    File credentials = LittleFS.open("/gateway-credentials.json", "r");
    StaticJsonDocument<768> gateway;
    if (!credentials || deserializeJson(gateway, credentials)
        || String(gateway["installation_id"] | "") != installation
        || String(gateway["hardware_id"] | "") != hardware
        || gateway["site_id"].as<int>() != document["site_id"].as<int>()
        || String(gateway["node_id"] | "") != nodeConfigManager.getDeviceId()
        || !Enrollment::gatewayCredential(gateway["credential"] | "")) {
      if (credentials) credentials.close();
      return false;
    }
    credentials.close();
    if (!nodeConfigManager.loadGatewayCredential(gateway["credential"] | "")) return false;

    // TLS needs a local wall clock before the first broker connection. Certificate
    // checks remain enabled. Only the configured on-site host is queried.
    const char* host = document["ntp_host"] | "";
    if (*host) configTime(0, 0, host);
  }
  configured = true;
  publishEnrollmentClockState(true);
  return true;
}

bool DeviceTrust::provision(const char* hexKey, const char* gatewayCredential) {
  const char* chip = nodeConfigManager.getChipId();
  uint8_t validated[32];
  if (!Enrollment::decodeKey(hexKey, validated) || !Enrollment::installation(DEFAULT_INSTALLATION_ID)) {
    Serial.println("[TRUST ERROR] Explicit 64-hex-character key and valid installation UUID required.");
    return false;
  }
  if (nodeConfigManager.getRole() == ROLE_GATEWAY && !Enrollment::gatewayCredential(gatewayCredential)) {
    Serial.println("[TRUST ERROR] Explicit 32-63 character gateway credential required (letters, digits, _ or -).");
    return false;
  }
  if (!LittleFS.begin(false)) return false;
  if (LittleFS.exists("/device-trust.json") || LittleFS.exists("/gateway-credentials.json")) {
    Serial.println("[TRUST ERROR] Enrollment material exists; preserve it and use authorized re-enrollment maintenance.");
    return false;
  }
  StaticJsonDocument<512> doc;
  doc["hardware_id"] = chip;
  doc["site_id"] = DEFAULT_SITE_ID;
  doc["installation_id"] = DEFAULT_INSTALLATION_ID;
  doc["key"] = hexKey;
  doc["ntp_host"] = DEFAULT_NTP_HOST;
  if (!writeNewTrustFile("/littlefs/device-trust.json", doc)) return false;
  Serial.printf("[TRUST] Written /device-trust.json for hardware %s (site %d)\n", chip, DEFAULT_SITE_ID);

  if (nodeConfigManager.getRole() == ROLE_GATEWAY) {
    StaticJsonDocument<512> gwdoc;
    gwdoc["installation_id"] = DEFAULT_INSTALLATION_ID;
    gwdoc["site_id"] = DEFAULT_SITE_ID;
    gwdoc["hardware_id"] = chip;
    gwdoc["node_id"] = nodeConfigManager.getDeviceId();
    gwdoc["credential_version"] = 1;
    gwdoc["credential"] = gatewayCredential;
    if (!writeNewTrustFile("/littlefs/gateway-credentials.json", gwdoc)) return false;
    Serial.printf("[TRUST] Written /gateway-credentials.json for gateway %s\n", nodeConfigManager.getDeviceId());
  }

  return begin();
}

bool DeviceTrust::wipe() {
  if (!LittleFS.begin(false)) return false;
  LittleFS.remove("/device-trust.json");
  LittleFS.remove("/gateway-credentials.json");
  configured = false;
  publishEnrollmentClockState(false);
  installationId[0] = '\0';
  memset(key, 0, sizeof(key));
  Serial.println("[TRUST] Trust credentials wiped from LittleFS.");
  return true;
}

void DeviceTrust::printStatus() {
  Serial.println("\n+--------------------------------------------------------------+");
  Serial.println("|               LOCAL DEVICE TRUST & ENROLLMENT                |");
  Serial.println("+--------------------------------------------------------------+");
  Serial.printf("  Enrollment State : %s\n", configured ? "ENROLLED & ACTIVE" : "UNENROLLED / MISSING");
  Serial.printf("  Hardware Chip ID : %s\n", nodeConfigManager.getChipId());
  Serial.printf("  Installation ID  : %s\n", configured ? installationId : "(none)");
  Serial.printf("  Boot Nonce       : %s\n", configured ? bootChallenge : "(none)");
  Serial.printf("  Clock Status     : %s (Now: %lld s)\n", clockValid() ? "SYNCHRONIZED" : "UNSYNCHRONIZED", (long long)nowSeconds());
  if (LittleFS.begin(false)) {
    Serial.printf("  LittleFS Storage : %u KB total, %u KB used\n",
                  (unsigned)(LittleFS.totalBytes() / 1024), (unsigned)(LittleFS.usedBytes() / 1024));
    Serial.printf("  /device-trust    : %s\n", LittleFS.exists("/device-trust.json") ? "EXISTS" : "NOT FOUND");
    Serial.printf("  /gateway-cred    : %s\n", LittleFS.exists("/gateway-credentials.json") ? "EXISTS" : "NOT FOUND");
  } else {
    Serial.println("  LittleFS Storage : NOT MOUNTED");
  }
  Serial.println("+--------------------------------------------------------------+\n");
}
bool DeviceTrust::ready() { return configured; }
const char* DeviceTrust::installation() { return installationId; }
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
  if (!configured) return false;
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
  if (!configured) return false;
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
  if (!configured) return;
  nonce(syncChallenge); requestAt = millis();
  StaticJsonDocument<512> body;
  body["kind"] = "TIME_REQUEST";
  body["sync_nonce"] = syncChallenge;
  sign(body, payload["clock_request"].to<JsonObject>());
}
bool DeviceTrust::verifyPersistenceReceipt(JsonVariantConst frame, const Receipts::Identity& expected) {
  if (!configured || !expected.installation || !expected.hardware || !expected.sender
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
  if (!configured || !frame["signed_body"].is<const char*>() || !frame["mac"].is<const char*>()) return false;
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
