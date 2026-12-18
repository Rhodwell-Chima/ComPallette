#include "DeviceTrust.h"
#include "CommandHandler.h"
#include "painlessMesh.h"
#include <ArduinoJson.h>
#include <esp_system.h>
#include "Config.h"
#include "Protocol.h"
#include "GatewayManager.h"
#include "SensorHAL.h"
#include "SensorRuntime.h"
#include "LocalAlarmStore.h"
#include "NodeConfigManager.h"
#include "CaptivePortalManager.h"
#include "ZoneTracker.h"
#include "RadioDiagnostics.h"
#include "Logging.h"
#include "PriorityReplay.h"
#include "UsbSetup.h"
#include "UsbCertificates.h"

static const char* const BOOT_TAG = "CP_BOOT";
static const char* const MESH_TAG = "CP_MESH";
static const char* const WIFI_TAG = "CP_WIFI";
static const char* const PROTO_TAG = "CP_PROTO";
static const char* const ALERT_TAG = "CP_ALERT";
static const char* const PROV_TAG = "CP_PROV";
static const char* const TRUST_TAG = "CP_TRUST";
static const char* const ZONE_TAG = "CP_ZONE";

// ============================================================================
// COMPALLETTE - SUBTERRANEAN MESH MONITORING NODE FIRMWARE (Dynamic Provisioning)
// ============================================================================

// --- GLOBAL INSTANCES ---
painlessMesh mesh;
Scheduler userScheduler;
ZoneTracker zoneTracker;
GatewayManager gatewayManager;
OfflineBuffer originPriorityBuffer;
PriorityReplay originPriorityReplay;

// Track mesh network topology
int lastNodeCount = 0;

// SoftAP Setup button tracking (hold onboard BOOT button Pin 0 >= 3s to enter SoftAP Setup)
static uint32_t g_bootButtonHoldStartTime = 0;
static bool     g_bootSetupArmed = false;

// Forward declarations
void handleSerialCLI();
void printDiagnosticBanner();
void printHelpMenu();
void printStatusDashboard();
void runI2CScan();
void runWiFiScan();
void printBootDiagnostics();
void gatewayWiFiEvent(WiFiEvent_t event, WiFiEventInfo_t info);
int  calculateHopDistance(uint32_t targetNodeId);

// Task declarations
void sendTelemetryTask();
void sendHeartbeatTask();
void sendProvRequestTask();
void sendLocalAckEvent(uint8_t clearedAlarms, uint32_t heldMs, uint32_t sosSequence, uint32_t fallSequence, const Observation::Capture& capture);
void sendReservedAlert(AlertSeverity severity, const char* code, const char* details, float triggerVal,
                       uint32_t sequence, uint32_t observedMs, const Observation::Capture& capture);

static uint8_t g_latchedMask = 0;
static uint32_t g_sosSequence = 0, g_fallSequence = 0;
static bool g_alarmStateDirty = false, g_sequenceFailure = false, g_alarmInitFailure = false;
static bool g_originEnabled = false, g_deliveryAdmissionFailed = false;
static uint32_t g_deliveryPreAdmissionFailures = 0;

static QueueDiagnostics deliveryDiagnostics() {
  QueueDiagnostics queue;
  if (nodeConfigManager.getRole() == ROLE_GATEWAY) queue = gatewayManager.getBuffer().diagnostics();
  else if (g_originEnabled) queue = originPriorityBuffer.diagnostics();
  if (queue.available) {
    const uint64_t rejected = uint64_t(queue.priority_rejected) + g_deliveryPreAdmissionFailures;
    queue.priority_rejected = rejected > UINT32_MAX ? UINT32_MAX : uint32_t(rejected);
    queue.storage_degraded |= g_deliveryAdmissionFailed || g_sequenceFailure;
  }
  return queue;
}

static void updatePersistenceHealth() {
  const bool deliveryStorage = nodeConfigManager.getRole() == ROLE_GATEWAY
    ? gatewayManager.getBuffer().storageDegraded() : g_originEnabled && originPriorityBuffer.storageDegraded();
  sensorRuntime.setPersistenceDegraded(g_alarmInitFailure || g_alarmStateDirty || g_sequenceFailure
    || g_deliveryAdmissionFailed || deliveryStorage);
}
static void deliveryFailed(bool beforeBuffer) {
  g_deliveryAdmissionFailed = true;
  if (beforeBuffer && g_deliveryPreAdmissionFailures != UINT32_MAX) ++g_deliveryPreAdmissionFailures;
  updatePersistenceHealth();
}
static bool retainPriorityEvent(const String& packet, MessageType type) {
  if (nodeConfigManager.getRole() == ROLE_GATEWAY) {
    if (!gatewayManager.getBuffer().push(packet, type, true)) { deliveryFailed(false); return false; }
    mesh.sendBroadcast(packet); // Submission alone never deletes the durable copy.
    return true;
  }
  if (!g_originEnabled) { deliveryFailed(true); return false; }
  if (!originPriorityBuffer.push(packet, type, true)) { deliveryFailed(false); return false; }
  return true;
}
static void updateOriginDelivery() {
  if (!g_originEnabled || !DeviceTrust::ready() || captivePortal.isActive()) return;
  static bool checked = false;
  static uint32_t lastCheck = 0;
  static size_t nextIndex = 0;
  const uint32_t now = millis();
  if (checked && uint32_t(now - lastCheck) < PriorityReplay::MinimumAttemptGapMs) return;
  checked = true; lastCheck = now;
  originPriorityBuffer.refreshPriority();
  originPriorityReplay.retainOnly([](const char* key) { return originPriorityBuffer.hasPriorityKey(key); });
  const size_t count = originPriorityBuffer.getPriorityCount();
  for (size_t n = 0; n < count; ++n) {
    const size_t index = (nextIndex + n) % count;
    Retention::Identity id;
    if (!originPriorityBuffer.priorityIdentityAt(index, id) || !originPriorityReplay.ready(id.key, now)) continue;
    BufferedItem event;
    if (originPriorityBuffer.readPriority(id, event)) {
      mesh.sendBroadcast(event.rawJson);
      // Failed mesh submission gets the same bounded retry; its file remains.
      originPriorityReplay.attempted(id.key, millis(), esp_random());
      nextIndex = (index + 1) % count;
      break;
    }
  }
  if (originPriorityReplay.fullSlotCount() || originPriorityReplay.invalidKeyCount()) {
    g_deliveryAdmissionFailed = true;
    static DiagnosticInterval<ARDUHAL_LOG_LEVEL_ERROR> schedulerLog;
    if (schedulerLog.ready()) ESP_LOGE(ALERT_TAG, "Priority replay degraded; slot_rejects=%u invalid_keys=%u",
      originPriorityReplay.fullSlotCount(), originPriorityReplay.invalidKeyCount());
  }
}
static bool consumePersistenceReceipt(const String& raw) {
  if (raw.length() > 2048) return false;
  {
    StaticJsonDocument<1536> frame, body;
    if (deserializeJson(frame, raw, DeserializationOption::NestingLimit(8))
        || !frame["signed_body"].is<const char*>()) return false;
    const JsonString encoded = frame["signed_body"].as<JsonString>();
    if (encoded.size() > 2048 || deserializeJson(body, encoded.c_str(), encoded.size(), DeserializationOption::NestingLimit(6))
        || body["kind"] != "PERSISTENCE_RECEIPT") return false;
  } // Release routing documents before authenticated storage processing.
  if (g_originEnabled) originPriorityBuffer.acceptPersistenceReceipt(raw);
  // Irrelevant/forged receipts cannot become control commands or operational
  // events. Only the origin's authenticated exact-receipt path can delete.
  return true;
}

static void persistLocalAlarmState() {
  g_alarmStateDirty = !localAlarmStore.save(g_latchedMask, g_sosSequence, g_fallSequence);
  updatePersistenceHealth();
}

Task taskSendTelemetry(TELEMETRY_INTERVAL_MS, TASK_FOREVER, &sendTelemetryTask);
Task taskSendHeartbeat(HEARTBEAT_INTERVAL_MS, TASK_FOREVER, &sendHeartbeatTask);
Task taskSendProvRequest(8000, TASK_FOREVER, &sendProvRequestTask);

// ----------------------------------------------------------------------------
// IMMEDIATE ALERT DISPATCHER (Event-Driven)
// ----------------------------------------------------------------------------
void sendAlertEvent(AlertSeverity severity, const char* code, const char* details, float triggerVal) {
  if (captivePortal.isActive() || !nodeConfigManager.isProvisioned() || !DeviceTrust::ready()) return;
  const auto captured = DeviceTrust::captureEventNow();
  const uint32_t sequence = nodeConfigManager.nextSequence();
  sendReservedAlert(severity, code, details, triggerVal, sequence, uint32_t(captured.uptimeMs), captured);
}

void sendReservedAlert(AlertSeverity severity, const char* code, const char* details, float triggerVal,
                       uint32_t sequence, uint32_t observedMs, const Observation::Capture& capture) {
  if (captivePortal.isActive() || !nodeConfigManager.isProvisioned() || !DeviceTrust::ready()) return;
  if (!sequence) { g_sequenceFailure = true; deliveryFailed(true); return; }
  MessageEnvelope env{};
  env.version = PROTOCOL_VERSION;
  env.msg_type = MSG_ALERT;
  env.seq = sequence;
  if (env.seq == 0) return;
  strlcpy(env.sender_id, nodeConfigManager.getDeviceId(), sizeof(env.sender_id));
  strlcpy(env.role, nodeRoleToString(nodeConfigManager.getRole()), sizeof(env.role));
  const char* activeZone = (nodeConfigManager.getRole() == ROLE_WEARABLE) ? zoneTracker.getCurrentZone() : nodeConfigManager.getZoneId();
  strlcpy(env.zone_id, activeZone, sizeof(env.zone_id));
  env.uptime_ms = observedMs;
  env.capture = capture;

  // Populate direct anchor context (wearables only)
  if (nodeConfigManager.getRole() == ROLE_WEARABLE) {
    strlcpy(env.anchor_id, zoneTracker.getNearestAnchorId(), sizeof(env.anchor_id));
    strlcpy(env.anchor_zone, zoneTracker.getCurrentZone(), sizeof(env.anchor_zone));
    strlcpy(env.link_state, zoneTracker.getLinkStateString(), sizeof(env.link_state));
    env.hop_distance = (int8_t)zoneTracker.getHopDistance();
    env.rssi = (int8_t)zoneTracker.getRssi();
  }

  AlertData alert{};
  alert.severity = severity;
  strlcpy(alert.alert_code, code, sizeof(alert.alert_code));
  strlcpy(alert.details, details, sizeof(alert.details));
  alert.trigger_value = triggerVal;

  String packet;
  if (serializeAlert(env, alert, packet)) {
    if (retainPriorityEvent(packet, MSG_ALERT)) ESP_LOGI(ALERT_TAG, "Alert durably retained; severity=%u", unsigned(severity));
  } else {
    deliveryFailed(true);
    ESP_LOGE(ALERT_TAG, "Alert serialization failed");
  }
}

void sendLocalAckEvent(uint8_t clearedAlarms, uint32_t heldMs, uint32_t sosSequence, uint32_t fallSequence, const Observation::Capture& capture) {
  if (captivePortal.isActive() || !nodeConfigManager.isProvisioned() || !DeviceTrust::ready()) return;
  MessageEnvelope env{};
  env.version = PROTOCOL_VERSION;
  env.msg_type = MSG_LOCAL_ACK;
  env.seq = nodeConfigManager.nextSequence();
  if (env.seq == 0) { g_sequenceFailure = true; deliveryFailed(true); return; }
  strlcpy(env.sender_id, nodeConfigManager.getDeviceId(), sizeof(env.sender_id));
  strlcpy(env.role, nodeRoleToString(nodeConfigManager.getRole()), sizeof(env.role));
  const char* activeZone = (nodeConfigManager.getRole() == ROLE_WEARABLE) ? zoneTracker.getCurrentZone() : nodeConfigManager.getZoneId();
  strlcpy(env.zone_id, activeZone, sizeof(env.zone_id));
  env.uptime_ms = uint32_t(capture.uptimeMs);
  env.capture = capture;

  if (nodeConfigManager.getRole() == ROLE_WEARABLE) {
    strlcpy(env.anchor_id, zoneTracker.getNearestAnchorId(), sizeof(env.anchor_id));
    strlcpy(env.anchor_zone, zoneTracker.getCurrentZone(), sizeof(env.anchor_zone));
    strlcpy(env.link_state, zoneTracker.getLinkStateString(), sizeof(env.link_state));
    env.hop_distance = (int8_t)zoneTracker.getHopDistance();
    env.rssi = (int8_t)zoneTracker.getRssi();
  }

  LocalAckData ack{};
  ack.cleared_alarms = clearedAlarms;
  ack.held_ms = heldMs;
  if (sosSequence) ack.cleared_event_sequences[ack.cleared_event_count++] = sosSequence;
  if (fallSequence) ack.cleared_event_sequences[ack.cleared_event_count++] = fallSequence;
  strlcpy(ack.device_id, nodeConfigManager.getDeviceId(), sizeof(ack.device_id));

  String packet;
  if (serializeLocalAck(env, ack, packet)) {
    if (retainPriorityEvent(packet, MSG_LOCAL_ACK)) {
      ESP_LOGI(ALERT_TAG, "Local alarm clear durably retained; hold_ms=%" PRIu32 " mask=0x%02X",
               heldMs, static_cast<unsigned>(clearedAlarms));
    }
  } else { deliveryFailed(true); ESP_LOGE(ALERT_TAG, "Local acknowledgement serialization failed"); }
}

// ----------------------------------------------------------------------------
// NETWORK EVENT CALLBACKS
// ----------------------------------------------------------------------------
void newConnectionCallback(uint32_t) {
  static DiagnosticInterval<ARDUHAL_LOG_LEVEL_INFO> peerLog;
  if (peerLog.ready()) ESP_LOGI(MESH_TAG, "Peer connected");
}

void changedConnectionCallback() {
  SimpleList<uint32_t> nodeList = mesh.getNodeList();
  int currentNodeCount = nodeList.size();

  static DiagnosticInterval<ARDUHAL_LOG_LEVEL_DEBUG> topologyLog;
  if (topologyLog.ready()) ESP_LOGD(MESH_TAG, "Topology callback; peers=%d", currentNodeCount);

  if (currentNodeCount < lastNodeCount) {
    if (nodeConfigManager.getRole() == ROLE_WEARABLE && zoneTracker.hasAnchor()) {
      uint32_t anchorNode = zoneTracker.getNearestAnchorNodeId();
      bool anchorStillPresent = false;
      for (auto it = nodeList.begin(); it != nodeList.end(); ++it) {
        if (*it == anchorNode) {
          anchorStillPresent = true;
          break;
        }
      }
      if (!anchorStillPresent) {
        zoneTracker.handleDirectDisconnect(anchorNode);
      }
    }
  }

  lastNodeCount = currentNodeCount;
}

// Gateway Wi-Fi preflight & disconnect diagnostics (read-only observations;
// painlessMesh remains the sole owner of STA association via stationManual()).
enum class GatewayWifiPreflightState : uint8_t {
  NotRun = 0,
  EmptySsid,
  ScanFailed,
  MatchedChannel,
  ChannelMismatch,
  NotFound24Ghz
};

struct GatewayWifiDiagnostics {
  GatewayWifiPreflightState preflight = GatewayWifiPreflightState::NotRun;
  uint8_t commissionedChannel = MESH_CHANNEL;
  uint8_t detectedChannel = 0;
  int32_t detectedRssi = 0;
  volatile uint8_t lastDisconnectReason = 0;
  volatile uint32_t lastDisconnectMs = 0;
  volatile uint32_t disconnectCount = 0;
};

static GatewayWifiDiagnostics g_gwWifiDiag;

static const char* wifiDisconnectReasonHint(uint8_t reason) {
  switch (reason) {
    case 2:   return "AUTH_EXPIRE (check password/security mode)";
    case 8:   return "ASSOC_LEAVE (station disconnected)";
    case 15:  return "4WAY_HANDSHAKE_TIMEOUT (likely wrong password)";
    case 201: return "NO_AP_FOUND (AP missing on commissioned channel)";
    case 202: return "AUTH_FAIL (check password/WPA2-PSK)";
    case 203: return "ASSOC_FAIL (router rejected association)";
    case 204: return "HANDSHAKE_TIMEOUT (likely wrong password)";
    case 205: return "CONNECTION_FAIL (AP connection failed)";
    default:  return "see ESP-IDF wifi_err_reason_t";
  }
}

static void runGatewayWifiPreflight(const char* ssid, uint8_t meshChannel) {
  g_gwWifiDiag = GatewayWifiDiagnostics{};
  g_gwWifiDiag.commissionedChannel = meshChannel;
  if (!ssid || !*ssid) {
    g_gwWifiDiag.preflight = GatewayWifiPreflightState::EmptySsid;
    ESP_LOGW(WIFI_TAG, "Gateway uplink SSID is empty; configure via setup portal, USB setup, or 'uplink' CLI");
    return;
  }

  WiFi.mode(WIFI_STA);
  WiFi.disconnect(false, false);
  const int16_t found = WiFi.scanNetworks(false, false);
  if (found < 0) {
    g_gwWifiDiag.preflight = GatewayWifiPreflightState::ScanFailed;
    ESP_LOGW(WIFI_TAG, "Pre-mesh 2.4 GHz scan failed; status=%d", static_cast<int>(found));
    return;
  }

  bool matched = false;
  int32_t matchedRssi = -127;
  bool otherFound = false;
  uint8_t otherChannel = 0;
  int32_t otherRssi = -127;

  for (int16_t i = 0; i < found; ++i) {
    if (WiFi.SSID(i) != ssid) continue;
    const int32_t ch = WiFi.channel(i);
    const int32_t rssi = WiFi.RSSI(i);
    if (ch == static_cast<int32_t>(meshChannel)) {
      if (!matched || rssi > matchedRssi) {
        matched = true;
        matchedRssi = rssi;
      }
    } else if (ch >= 1 && ch <= 13) {
      if (!otherFound || rssi > otherRssi) {
        otherFound = true;
        otherChannel = static_cast<uint8_t>(ch);
        otherRssi = rssi;
      }
    }
  }
  WiFi.scanDelete();

  if (matched) {
    g_gwWifiDiag.preflight = GatewayWifiPreflightState::MatchedChannel;
    g_gwWifiDiag.detectedChannel = meshChannel;
    g_gwWifiDiag.detectedRssi = matchedRssi;
    ESP_LOGI(WIFI_TAG, "Uplink SSID found on commissioned channel %u; rssi=%" PRId32,
             static_cast<unsigned>(meshChannel), matchedRssi);
  } else if (otherFound) {
    g_gwWifiDiag.preflight = GatewayWifiPreflightState::ChannelMismatch;
    g_gwWifiDiag.detectedChannel = otherChannel;
    g_gwWifiDiag.detectedRssi = otherRssi;
    ESP_LOGE(WIFI_TAG, "Uplink SSID found on channel %u, but mesh is locked to channel %u; router and mesh channels must match",
             static_cast<unsigned>(otherChannel), static_cast<unsigned>(meshChannel));
  } else {
    g_gwWifiDiag.preflight = GatewayWifiPreflightState::NotFound24Ghz;
    ESP_LOGE(WIFI_TAG, "Uplink SSID not found on 2.4 GHz (verify 2.4 GHz band, visible SSID, range, and spelling)");
  }
}

// Gateway radio events are diagnostic only. painlessMesh remains responsible
// for station association and reconnection through stationManual().
void gatewayWiFiEvent(WiFiEvent_t event, WiFiEventInfo_t info) {
  switch (event) {
    case ARDUINO_EVENT_WIFI_STA_CONNECTED:
      ESP_LOGD(WIFI_TAG, "Router association accepted; waiting for DHCP");
      break;
    case ARDUINO_EVENT_WIFI_STA_GOT_IP:
      g_gwWifiDiag.lastDisconnectReason = 0;
      ESP_LOGI(WIFI_TAG, "Station DHCP completed; channel=%u", static_cast<unsigned>(WiFi.channel()));
      break;
    case ARDUINO_EVENT_WIFI_STA_DISCONNECTED: {
      g_gwWifiDiag.lastDisconnectReason = info.wifi_sta_disconnected.reason;
      g_gwWifiDiag.lastDisconnectMs = millis();
      g_gwWifiDiag.disconnectCount = g_gwWifiDiag.disconnectCount + 1;
      static DiagnosticInterval<ARDUHAL_LOG_LEVEL_WARN> disconnectLog;
      if (disconnectLog.ready()) {
        ESP_LOGW(WIFI_TAG, "Station disconnected; reason=%u",
                 static_cast<unsigned>(info.wifi_sta_disconnected.reason));
      }
      break;
    }
    default:
      break;
  }
}

// ----------------------------------------------------------------------------
// TOPOLOGY & PROXIMITY HELPER
// ----------------------------------------------------------------------------
int calculateHopDistance(uint32_t targetNodeId) {
  if (targetNodeId == 0) return 99;

  String subJson = mesh.subConnectionJson();
  if (subJson.length() < 5) {
    return 99; // Never default to 1-hop when topology is unverified!
  }

  StaticJsonDocument<1024> doc;
  DeserializationError err = deserializeJson(doc, subJson);
  if (!err && doc.is<JsonArray>()) {
    JsonArray arr = doc.as<JsonArray>();
    for (JsonObject obj : arr) {
      if (obj["nodeId"].as<uint32_t>() == targetNodeId) {
        return 1; // Immediate direct 1-hop neighbor
      }
      if (obj.containsKey("subs") && obj["subs"].is<JsonArray>()) {
        for (JsonObject sub : obj["subs"].as<JsonArray>()) {
          if (sub["nodeId"].as<uint32_t>() == targetNodeId) {
            return 2; // 2 hops away in mesh tree
          }
        }
      }
    }
  }

  return 99; // Not a verified direct neighbor
}

void receivedCallback(uint32_t from, String &msg) {
  if (consumePersistenceReceipt(msg)) return;
  if (handlePlatformCommand(msg, [](const String& response) { mesh.sendBroadcast(response); })) return;
  MessageEnvelope env{};
  TelemetryData telem{};
  AlertData alert{};
  HeartbeatData hb{};
  bool isLegacy = false;

  bool ok = deserializePacket(msg, env, telem, alert, hb, isLegacy);
  if (!ok) {
    static DiagnosticInterval<ARDUHAL_LOG_LEVEL_WARN> parseLog;
    if (parseLog.ready()) ESP_LOGW(PROTO_TAG, "Malformed mesh packet rejected; bytes=%zu", msg.length());
    return;
  }

  // If operating as gateway bridge, forward packet to upstream backend
  if (nodeConfigManager.getRole() == ROLE_GATEWAY) {
    gatewayManager.handleIncomingMeshPacket(from, msg);
  }

  // Automatic Zone Tracking (Direct stationary anchor association)
  if (nodeConfigManager.getRole() == ROLE_WEARABLE) {
    bool isStationary = (strcmp(env.role, "ANCHOR") == 0 || strcmp(env.role, "GATEWAY") == 0);
    int hops = calculateHopDistance(from);
    int rssi = env.rssi != 0 ? env.rssi : -65;
    zoneTracker.handleAnchorBeacon(env.sender_id, env.zone_id, from, hops, rssi, isStationary);
  }

  // Handle Option 1: Downlink Provisioning Assignment from Gateway
  if (env.msg_type == MSG_PROV_ASSIGN) {
    static DiagnosticInterval<ARDUHAL_LOG_LEVEL_WARN> assignmentLog;
    if (assignmentLog.ready()) ESP_LOGW(PROV_TAG, "Legacy uncorrelated assignment rejected");
    return;
  }

  // Handle Standard v1/v2 protocol packets
  switch (env.msg_type) {
    case MSG_TELEMETRY:
    case MSG_HEARTBEAT: {
      static DiagnosticInterval<ARDUHAL_LOG_LEVEL_DEBUG> receiveLog;
      if (receiveLog.ready()) {
        ESP_LOGD(PROTO_TAG, "Routine packet parsed; type=%u version=%u seq=%" PRIu32 " bytes=%zu",
                 static_cast<unsigned>(env.msg_type), static_cast<unsigned>(env.version),
                 env.seq, msg.length());
      }
      break;
    }

    case MSG_ALERT: {
      static DiagnosticInterval<ARDUHAL_LOG_LEVEL_WARN, 1000> alertLog;
      if (alertLog.ready()) ESP_LOGW(ALERT_TAG, "Mesh alert parsed; severity=%u", static_cast<unsigned>(alert.severity));
      break;
    }

    case MSG_LOCAL_ACK: {
      static DiagnosticInterval<ARDUHAL_LOG_LEVEL_INFO> ackLog;
      if (ackLog.ready()) ESP_LOGI(ALERT_TAG, "Mesh local alarm clear parsed");
      break;
    }
    default:
      break;
  }
}

// ----------------------------------------------------------------------------
// SCHEDULED TASKS
// ----------------------------------------------------------------------------

// Periodic Telemetry Task (runs on wearable miner tags, and gateway nodes for desk testing)
void sendTelemetryTask() {
  if (nodeConfigManager.getRole() != ROLE_WEARABLE && nodeConfigManager.getRole() != ROLE_GATEWAY) {
    return;
  }

  SensorReadings readings = sensorRuntime.snapshot();

  TelemetryData data;
  data.temp_c = readings.temp_c;
  data.humidity_pct = readings.humidity_pct;
  data.pressure_pa = readings.pressure_pa;
  data.gas_resistance_ohm = readings.gas_resistance_ohm;
  data.bme_healthy = readings.bme_healthy;
  data.bme_warming = readings.bme_warming;
  data.bme_gas_valid = readings.bme_gas_valid;
  data.mpu_healthy = readings.mpu_healthy;
  data.sensor_fault_mask = readings.sensor_fault_mask;
  data.battery_v = readings.battery_v;
  data.battery_pct = readings.battery_pct;
  data.fall_detected = readings.fall_detected;
  data.is_simulated = readings.is_simulated;
  data.sensor_ok = readings.sensor_ok;
  data.co_ppm = readings.co_ppm;
  data.has_co = readings.mq_healthy;

  // Local decisions and edge notifications belong to the 50 Hz sensor owner.

  if (captivePortal.isActive() || !nodeConfigManager.isProvisioned() || !DeviceTrust::ready()) return;
  MessageEnvelope env{};
  env.version = PROTOCOL_VERSION;
  env.msg_type = MSG_TELEMETRY;
  env.seq = nodeConfigManager.nextSequence();
  if (env.seq == 0) return;
  strlcpy(env.sender_id, nodeConfigManager.getDeviceId(), sizeof(env.sender_id));
  strlcpy(env.role, nodeRoleToString(nodeConfigManager.getRole()), sizeof(env.role));
  const char* activeTelemZone = (nodeConfigManager.getRole() == ROLE_WEARABLE) ? zoneTracker.getCurrentZone() : nodeConfigManager.getZoneId();
  strlcpy(env.zone_id, activeTelemZone, sizeof(env.zone_id));
  env.uptime_ms = millis();

  // Populate direct anchor context (wearable mobile nodes only)
  if (nodeConfigManager.getRole() == ROLE_WEARABLE) {
    strlcpy(env.anchor_id, zoneTracker.getNearestAnchorId(), sizeof(env.anchor_id));
    strlcpy(env.anchor_zone, zoneTracker.getCurrentZone(), sizeof(env.anchor_zone));
    strlcpy(env.link_state, zoneTracker.getLinkStateString(), sizeof(env.link_state));
    env.hop_distance = (int8_t)zoneTracker.getHopDistance();
    env.rssi = (int8_t)zoneTracker.getRssi();
  }

  String packet;
  if (serializeTelemetry(env, data, packet)) {
    mesh.sendBroadcast(packet);
    static DiagnosticInterval<ARDUHAL_LOG_LEVEL_DEBUG> telemetryLog;
    if (telemetryLog.ready()) ESP_LOGD(PROTO_TAG, "Telemetry broadcast requested; seq=%" PRIu32 " bytes=%zu",
                                      env.seq, packet.length());

    if (nodeConfigManager.getRole() == ROLE_GATEWAY) {
      gatewayManager.handleIncomingMeshPacket(mesh.getNodeId(), packet);
    }
  }
}

// Keep-Alive Heartbeat Task
void sendHeartbeatTask() {
  MessageEnvelope env{};
  env.version = PROTOCOL_VERSION;
  env.msg_type = MSG_HEARTBEAT;
  env.seq = nodeConfigManager.nextSequence();
  if (env.seq == 0) return;
  strlcpy(env.sender_id, nodeConfigManager.getDeviceId(), sizeof(env.sender_id));
  strlcpy(env.role, nodeRoleToString(nodeConfigManager.getRole()), sizeof(env.role));
  const char* activeHbZone = (nodeConfigManager.getRole() == ROLE_WEARABLE) ? zoneTracker.getCurrentZone() : nodeConfigManager.getZoneId();
  strlcpy(env.zone_id, activeHbZone, sizeof(env.zone_id));
  env.uptime_ms = millis();

  HeartbeatData hb;
  hb.free_heap = ESP.getFreeHeap();
  hb.mesh_node_count = mesh.getNodeList().size();
  SensorReadings s = sensorRuntime.snapshot();
  hb.battery_v = s.battery_v;
  hb.battery_pct = s.battery_pct;
  const SensorRuntimeStatus health = sensorRuntime.status();
  strlcpy(hb.boot_nonce, DeviceTrust::bootNonce(), sizeof(hb.boot_nonce));
  hb.reset_reason = static_cast<uint32_t>(esp_reset_reason());
  hb.sample_max_gap_ms = health.maxSampleGapMs;
  hb.sample_missed = health.missedDeadlines;
  hb.sample_late = health.lateCycles;
  hb.event_overflows = health.eventOverflows;
  hb.snapshot_misses = health.snapshotMisses;
  hb.sensor_stack_free = health.stackFreeBytes;
  hb.watchdog_registered = health.watchdogRegistered;
  hb.watchdog_error = health.watchdogError;
  hb.watchdog_failures = health.watchdogFailures;
  hb.persistence_degraded = health.persistenceDegraded;
  hb.queue = deliveryDiagnostics();

  String packet;
  if (serializeHeartbeat(env, hb, packet)) {
    mesh.sendBroadcast(packet);
    static DiagnosticInterval<ARDUHAL_LOG_LEVEL_DEBUG> heartbeatLog;
    if (heartbeatLog.ready()) ESP_LOGD(PROTO_TAG, "Heartbeat broadcast requested; seq=%" PRIu32 " bytes=%zu",
                                      env.seq, packet.length());

    if (nodeConfigManager.getRole() == ROLE_GATEWAY) {
      gatewayManager.handleIncomingMeshPacket(mesh.getNodeId(), packet);
    }
  }
}

// Provisioning Request Announcement Task (Option 1: runs on unprovisioned nodes)
void sendProvRequestTask() {
  if (!DeviceTrust::ready()) return;

  MessageEnvelope env{};
  env.version = DISCOVERY_PROTOCOL_VERSION;
  env.msg_type = MSG_PROV_REQ;
  env.seq = nodeConfigManager.nextSequence();
  if (env.seq == 0) return;
  strlcpy(env.sender_id, nodeConfigManager.getDeviceId(), sizeof(env.sender_id));
  strlcpy(env.role, "UNASSIGNED", sizeof(env.role));
  strlcpy(env.zone_id, "UNASSIGNED", sizeof(env.zone_id));
  env.uptime_ms = millis();

  SensorReadings s = sensorRuntime.snapshot();

  ProvisioningRequestData req{};
  strlcpy(req.chip_mac, nodeConfigManager.getChipMac(), sizeof(req.chip_mac));
  strlcpy(req.chip_id, nodeConfigManager.getChipId(), sizeof(req.chip_id));
  req.mesh_node_id = mesh.getNodeId();
  strlcpy(req.fw_version, "1.1.0", sizeof(req.fw_version));
  req.battery_v = s.battery_v;
  req.bme_healthy = s.bme_healthy;
  req.mq_healthy = s.mq_healthy;
  req.mpu_healthy = s.mpu_healthy;

  String packet;
  if (serializeProvRequest(env, req, packet)) {
    if (nodeConfigManager.getRole() == ROLE_GATEWAY) gatewayManager.handleIncomingMeshPacket(mesh.getNodeId(), packet);
    else mesh.sendBroadcast(packet);
    ESP_LOGD(PROV_TAG, "Enrollment announcement passed to %s; bytes=%zu",
             nodeConfigManager.getRole() == ROLE_GATEWAY ? "local gateway" : "mesh", packet.length());
  }
}

// ----------------------------------------------------------------------------
// DIAGNOSTIC STARTUP BANNER & SYSTEM SUMMARY
// ----------------------------------------------------------------------------
void printDiagnosticBanner() {
  Serial.println();
  Serial.println("================================================================================");
  Serial.println("         COMPALLETTE | SUBTERRANEAN MINING SAFETY PLATFORM (FIRMWARE v1.2)      ");
  Serial.println("================================================================================");
  Serial.printf("  [SYS] Silicon Architecture     : %s\n", 
#if defined(CONFIG_IDF_TARGET_ESP32S3)
    "ESP32-S3 (Freenove S3 / Native USB CDC)"
#elif defined(CONFIG_IDF_TARGET_ESP32)
    "ESP32 Classic (Freenove WROOM / WROVER)"
#else
    "Generic ESP32"
#endif
  );
  Serial.printf("  [SYS] CPU Clock Speed          : %u MHz\n", ESP.getCpuFreqMHz());
  Serial.printf("  [SYS] Silicon Revision         : %u\n", ESP.getChipRevision());
  Serial.printf("  [SYS] Free Internal Heap       : %u bytes\n", ESP.getFreeHeap());
  Serial.printf("  [SYS] Flash Storage Size       : %u MB\n", ESP.getFlashChipSize() / (1024 * 1024));
  Serial.printf("  [SYS] Hardware Chip MAC        : %s\n", nodeConfigManager.getChipMac());
  Serial.printf("  [SYS] Hardware Chip ID         : %s\n", nodeConfigManager.getChipId());
  Serial.println("--------------------------------------------------------------------------------");
  Serial.printf("  [CFG] Commissioning State      : %s\n",
                nodeConfigManager.isProvisioned() ? "COMMISSIONED (Production Mesh Mode)" : "UNCOMMISSIONED (SoftAP Setup Mode)");
  Serial.printf("  [CFG] Active Device ID         : %s\n", nodeConfigManager.getDeviceId());
  Serial.printf("  [CFG] Assigned Role            : %s\n", nodeRoleToString(nodeConfigManager.getRole()));
  if (nodeConfigManager.getRole() == ROLE_WEARABLE) {
    Serial.printf("  [CFG] Subterranean Zone        : %s (Option 1 Dynamic Proximity Tracking)\n", zoneTracker.getCurrentZone());
  } else {
    Serial.printf("  [CFG] Subterranean Zone        : %s (Fixed Stationary Reference)\n", nodeConfigManager.getZoneId());
  }
  Serial.printf("  [CFG] Mesh Network             : %s (Channel %d)\n", nodeConfigManager.getMeshPrefix(), nodeConfigManager.getMeshChannel());
  if (nodeConfigManager.getRole() == ROLE_GATEWAY) {
    Serial.printf("  [CFG] Uplink Wi-Fi (GW)        : %s\n", nodeConfigManager.getUplinkSsid());
    Serial.printf("  [CFG] Upstream Backend URL     : %s\n", nodeConfigManager.getBackendUrl());
  }
  Serial.println("--------------------------------------------------------------------------------");
  Serial.println("  [CLI] Type 'help' in Serial Monitor for interactive diagnostics & configuration.");
  Serial.println("================================================================================\n");
  Serial.flush();
}

// ----------------------------------------------------------------------------
// INTERACTIVE SERIAL CLI (Command-Line Interface)
// ----------------------------------------------------------------------------
void printHelpMenu() {
  Serial.println("\n+--------------------------------------------------------------+");
  Serial.println("|              COMPALLETTE SERIAL CLI COMMAND LIST             |");
  Serial.println("+--------------------------------------------------------------+");
  Serial.println("  help            - Display this command reference");
  Serial.println("  status          - Print full real-time telemetry & system health");
  Serial.println("  setup           - Switch to SoftAP Captive Portal mode and restart");
  Serial.println("  portal          - Show the active SoftAP SSID and temporary password");
  Serial.println("  mesh            - Switch to Production Mesh mode and restart");
  Serial.println("  scan            - Scan I2C bus; Wi-Fi spectrum scan is disabled for radio safety");
  Serial.println("  role <0|1|2>    - Change operational role (0:Wearable, 1:Anchor, 2:Gateway)");
  Serial.println("  id <name>       - Change device badge ID (e.g., id MINER-108)");
  Serial.println("  zone [name|auto]- Change or view subterranean zone (Wearables support 'zone auto')");
  Serial.println("  wifi            - Display Wi-Fi station status, IP, and RSSI");
  Serial.println("  mdns <host>     - Query Multicast DNS to resolve a .local hostname");
  Serial.println("  testpost        - Verify a heartbeat using explicitly selected HTTP recovery");
  Serial.println("  trust           - Display device trust enrollment status & LittleFS details");
  Serial.println("  ca-info-v1      - Check gateway CA files (use Enrollment Assistant for signed updates)");
  Serial.println("  trust-init <64-hex-key> [gateway-credential] - Explicit new local enrollment");
  Serial.println("  trust-wipe      - Preview removal of local enrollment and show confirmation");
  Serial.println("  buffer          - Display store-and-forward queue depths & drop counters");
  Serial.println("  buffer-archive <installation UUID> - Preserve old queue for cutover (export archive afterward)");
  Serial.println("  api [url]       - View or set the backend REST API URL in NVS");
  Serial.println("  key             - Check if a gateway credential is loaded (read-only)");
  Serial.println("  uplink [ssid] [pass] - View or set uplink Wi-Fi credentials in NVS");
  Serial.println("  reset           - Clear node configuration only; keep trust, alarms and sequences");
  Serial.println("  reboot          - Perform a software restart of the ESP32");
  Serial.println("+--------------------------------------------------------------+\n");
}

void printStatusDashboard() {
  SensorReadings s = sensorRuntime.snapshot();
  uint32_t upSec = millis() / 1000;
  uint32_t upMin = upSec / 60;
  upSec %= 60;

  Serial.println("\n+--------------------------------------------------------------+");
  Serial.println("|               COMPALLETTE LIVE STATUS DASHBOARD              |");
  Serial.println("+--------------------------------------------------------------+");
  Serial.printf("  Node ID       : %s (%s)\n", nodeConfigManager.getDeviceId(), nodeRoleToString(nodeConfigManager.getRole()));
  if (nodeConfigManager.getRole() == ROLE_WEARABLE) {
    Serial.printf("  Zone (Dynamic): %s [%s]\n",
                  zoneTracker.getCurrentZone(),
                  zoneTracker.isAutoTracking() ? "AUTO (Nearest Anchor)" : "MANUAL TEST OVERRIDE");
    if (zoneTracker.hasAnchor()) {
      Serial.printf("  Nearest Anchor: %s (Heard %u s ago | Hop: %d | RSSI: %d dBm)\n",
                    zoneTracker.getNearestAnchorId(),
                    (unsigned)(zoneTracker.getTimeSinceLastBeaconMs() / 1000),
                    zoneTracker.getHopDistance(),
                    zoneTracker.getRssi());
    } else {
      Serial.println("  Nearest Anchor: NONE (Listening for stationary tunnel anchors...)");
    }
  } else {
    Serial.printf("  Zone (Fixed)  : %s\n", nodeConfigManager.getZoneId());
  }
  Serial.printf("  Uptime        : %u min %u sec\n", upMin, upSec);
  Serial.printf("  Free Heap     : %u bytes\n", ESP.getFreeHeap());
  Serial.printf("  Active Mode   : %s\n", captivePortal.isActive() ? "SOFTAP SETUP (Captive Portal)" : "PRODUCTION MESH");

  if (captivePortal.isActive()) {
    Serial.printf("  SoftAP SSID   : %s (IP: 192.168.4.1)\n", captivePortal.getSsid());
  } else {
    SimpleList<uint32_t> peers = mesh.getNodeList();
    Serial.printf("  Mesh Node ID  : %u | Connected Peers: %d\n", mesh.getNodeId(), (int)peers.size());
    Serial.printf("  Mesh Radio    : TCP port %u | Commissioned channel %u\n",
                  MESH_PORT, nodeConfigManager.getMeshChannel());
    if (nodeConfigManager.getRole() == ROLE_GATEWAY) {
      Serial.printf("  Router Link   : Wi-Fi status %d | Current channel %u\n",
                    (int)WiFi.status(), WiFi.channel());
    }
  }

  Serial.println("  -- Sensor Readings --");
  Serial.printf("  CO Gas        : %.1f ppm [%s]\n", s.co_ppm, 
                s.co_ppm >= nodeConfigManager.get().co_critical_ppm ? "CRITICAL ALARM" :
                (s.co_ppm >= nodeConfigManager.get().co_warning_ppm ? "WARNING" : "NORMAL"));
  Serial.printf("  Temperature   : %.1f C\n", s.temp_c);
  Serial.printf("  Humidity      : %.1f %%\n", s.humidity_pct);
  Serial.printf("  IMU Accel     : %.2f g (Fall: %s)\n", s.accel_magnitude, s.fall_detected ? "FALL CONFIRMED" : "CLEAR");
  Serial.printf("  Battery       : %.2f V (~%.0f%%)\n", s.battery_v, s.battery_pct);
  Serial.printf("  Hardware HAL  : MQ-7 [%s] | MPU6050 [%s] | ADC [%s]\n",
                s.mq_healthy ? "OK" : "SIM", s.mpu_healthy ? "OK" : "SIM", s.battery_healthy ? "OK" : "SIM");
  Serial.println("+--------------------------------------------------------------+\n");
}

void runI2CScan() {
  if (sensorRuntime.running()) {
    Serial.println("[I2C] Active scan refused: the safety task owns the bus. Use status for cached sensor health.");
    return;
  }
  Serial.println("\n[I2C] Scanning I2C bus (pins SDA=" + String(PIN_I2C_SDA) + ", SCL=" + String(PIN_I2C_SCL) + ")...");
  int nDevices = 0;
  for (uint8_t address = 1; address < 127; ++address) {
    Wire.beginTransmission(address);
    uint8_t error = Wire.endTransmission();
    if (error == 0) {
      Serial.printf("  |-- Found I2C device at 0x%02X", address);
      if (address == 0x68 || address == 0x69) {
        Serial.print(" (MPU-6050 6-Axis IMU)");
      }
      Serial.println();
      nDevices++;
    }
  }
  if (nDevices == 0) {
    Serial.println("  |-- No I2C devices detected. Check SDA/SCL pull-up resistors or wiring.");
  } else {
    Serial.printf("  |-- Total %d I2C device(s) found.\n", nDevices);
  }
}

void runWiFiScan() {
  // An active scan changes the shared Wi-Fi radio state. On an ESP32 running
  // painlessMesh it can disconnect the STA or move a mesh peer off-channel.
  Serial.println("\n[WIFI] Spectrum scan is disabled while firmware is running.");
  Serial.println("  |-- Use an external 2.4 GHz Wi-Fi analyser to inspect router channels.");
  Serial.println("  |-- The configured mesh channel is shown at production-mesh startup.");
}

void printBootDiagnostics() {
  const esp_reset_reason_t reason = esp_reset_reason();
  if (reason == ESP_RST_INT_WDT || reason == ESP_RST_TASK_WDT ||
      reason == ESP_RST_WDT || reason == ESP_RST_BROWNOUT) {
    ESP_LOGW(BOOT_TAG, "Restart followed a watchdog or brownout reset; reason=%d", static_cast<int>(reason));
  } else {
    ESP_LOGI(BOOT_TAG, "Firmware starting; reset_reason=%d", static_cast<int>(reason));
  }
}

static void restartAfterMaintenance() {
  Serial.println("[CLI] Restarting to reload enrollment and delivery state.");
  Serial.flush();
  delay(100);
  ESP.restart();
}

static void handleTrustInit(char* args) {
  const bool gateway = nodeConfigManager.getRole() == ROLE_GATEWAY;
  char *key, *credential;
  auto result = Enrollment::arguments(args, gateway, key, credential);
  if (result != Enrollment::Result::Ready) {
    Serial.printf("[TRUST] %s\n", Enrollment::diagnostic(result));
    Serial.printf("  Hardware %s | %s | node %s\n", nodeConfigManager.getChipId(),
                  nodeRoleToString(nodeConfigManager.getRole()), nodeConfigManager.getDeviceId());
    Serial.printf("  Usage: trust-init <64-hex-device-key>%s\n", gateway ? " <gateway-credential>" : "");
    if (gateway) Serial.println("  Gateway credential: 32-63 letters, digits, _ or -.");
    Serial.println("  Use the matching backend enrollment bundle. Check role and ID with status.");
    return;
  }
  result = DeviceTrust::provision(key, credential);
  Serial.printf("[TRUST] %s\n", Enrollment::diagnostic(result));
  if (result == Enrollment::Result::Ready) restartAfterMaintenance();
}

static Enrollment::Result previewTrustRemoval() {
  if (!gatewayManager.getBuffer().isEmpty() || !originPriorityBuffer.isEmpty())
    return Enrollment::Result::QueuePresent;
  return DeviceTrust::previewWipe();
}

static void handleTrustWipe(char* args) {
  static bool armed = false;
  static uint32_t previewAt = 0;
  const char* chip = nodeConfigManager.getChipId();
  args += strspn(args, " \t");
  if (!*args) {
    DeviceTrust::printStatus();
    const auto result = previewTrustRemoval();
    armed = result == Enrollment::Result::Ready;
    if (!armed) {
      Serial.printf("[TRUST] %s\n", Enrollment::diagnostic(result));
      return;
    }
    previewAt = millis();
    Serial.println("  Removes /device-trust.json and /gateway-credentials.json only. Reboot follows.");
    Serial.printf("  To confirm within 60 seconds: trust-wipe confirm %s\n", chip);
    return;
  }
  const bool confirmed = armed && uint32_t(millis() - previewAt) < 60000 && Enrollment::confirmation(args, chip);
  armed = false;
  if (!confirmed) {
    Serial.println("[TRUST] Confirmation invalid or expired. Run trust-wipe to preview.");
    return;
  }
  const auto check = previewTrustRemoval();
  if (check != Enrollment::Result::Ready) {
    Serial.printf("[TRUST] %s\n", Enrollment::diagnostic(check));
    return;
  }
  if (!gatewayManager.stopForMaintenance()) {
    Serial.println("[TRUST] Could not stop gateway. Credentials preserved.");
    restartAfterMaintenance();
    return;
  }
  const auto result = DeviceTrust::wipe();
  Serial.printf("[TRUST] %s\n", Enrollment::diagnostic(result));
  restartAfterMaintenance();
}

void handleSerialCLI() {
  UsbCertificates::expire();
  static char cliBuf[1024];
  static size_t cliIndex = 0;
  static bool discardLine = false;

  while (Serial.available() > 0) {
    char c = Serial.read();
    if (c == '\r' || c == '\n') {
      if (discardLine) {
        Serial.println("[CLI ERROR] Invalid or oversized command discarded.");
        memset(cliBuf, 0, sizeof(cliBuf));
        cliIndex = 0;
        discardLine = false;
        continue;
      }
      if (cliIndex == 0) continue;
      cliBuf[cliIndex] = '\0';
      cliIndex = 0;  // Early returns must not append the next command to this one.

      // Trim leading spaces
      char* cmd = cliBuf;
      cmd += strspn(cmd, " \t");

      if (!strncmp(cmd, "ca-", 3)) {
        UsbCertificates::handle(cmd);
      } else if (strcmp(cmd, "setup-info-v1") == 0) {
        printUsbSetupStatus();
      } else if (strncmp(cmd, "setup-config-v1 ", 16) == 0) {
        const bool restart = configureUsbSetup(cmd + 16);
        memset(cliBuf, 0, sizeof(cliBuf));
        if (restart) {
          Serial.flush();
          delay(100);
          ESP.restart();
        }
      } else if (strcmp(cmd, "help") == 0 || strcmp(cmd, "?") == 0) {
        printHelpMenu();
      } else if (strcmp(cmd, "status") == 0) {
        printStatusDashboard();
      } else if (strcmp(cmd, "setup") == 0) {
        Serial.println("\n[CLI] Entering SoftAP Setup Mode (Captive Portal)...");
        nodeConfigManager.enterSetupMode(true);
        delay(200);
        ESP.restart();
      } else if (strcmp(cmd, "portal") == 0 || strcmp(cmd, "credentials") == 0) {
        if (captivePortal.isActive()) {
          captivePortal.printCredentials();
        } else {
          Serial.println("[CLI] Captive portal is not active. Run 'setup' and wait for the node to restart.");
        }
      } else if (strcmp(cmd, "mesh") == 0) {
        Serial.println("\n[CLI] Transitioning node to Production Mesh Mode...");
        NodeConfig cfg = nodeConfigManager.get();
        cfg.mesh_configured = true;
        cfg.is_provisioned = cfg.role == ROLE_GATEWAY;
        if (!nodeConfigManager.save(cfg, true)) {
          Serial.println("[CLI] Failed to save mesh configuration; staying in current mode.");
          return;
        }
        delay(200);
        ESP.restart();
      } else if (strcmp(cmd, "scan") == 0) {
        runI2CScan();
        runWiFiScan();
      } else if (strncmp(cmd, "role ", 5) == 0) {
        if (!captivePortal.isActive()) {
          Serial.println("[CLI] Use setup before changing role to stop active delivery.");
          return;
        }
        int r = strlen(cmd + 5) == 1 ? cmd[5] - '0' : -1;
        if (r >= 0 && r <= 2) {
          NodeConfig cfg = nodeConfigManager.get();
          cfg.role = (NodeRole)r;
          if (!nodeConfigManager.save(cfg, true)) return;
          Serial.printf("[CLI] Node role updated to: %s\n", nodeRoleToString(cfg.role));
        } else {
          Serial.println("[CLI ERROR] Invalid role. Use: 0 (Wearable), 1 (Anchor), 2 (Gateway)");
        }
      } else if (strncmp(cmd, "id ", 3) == 0) {
        char* newId = cmd + 3;
        while (*newId == ' ') newId++;
        if (!captivePortal.isActive() || !*newId || strlen(newId) >= sizeof(NodeConfig::device_id) ||
            strspn(newId, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-") != strlen(newId)) {
          Serial.println("[CLI] Use setup before changing ID. ID requires 1-23 letters, digits, _ or -.");
          return;
        }
        {
          NodeConfig cfg = nodeConfigManager.get();
          strlcpy(cfg.device_id, newId, sizeof(cfg.device_id));
          if (!nodeConfigManager.save(cfg, true)) return;
          Serial.printf("[CLI] Device ID updated to: %s\n", cfg.device_id);
        }
      } else if (strncmp(cmd, "zone", 4) == 0) {
        char* newZone = cmd + 4;
        while (*newZone == ' ') newZone++;
        if (strlen(newZone) == 0) {
          const char* curZ = (nodeConfigManager.getRole() == ROLE_WEARABLE) ? zoneTracker.getCurrentZone() : nodeConfigManager.getZoneId();
          Serial.printf("  Zone          : %s\n", curZ);
          if (nodeConfigManager.getRole() == ROLE_WEARABLE) {
            Serial.printf("  Tracking Mode : %s\n", zoneTracker.isAutoTracking() ? "AUTO (Option 1 Anchor Proximity)" : "MANUAL TEST OVERRIDE");
            if (zoneTracker.hasAnchor()) {
              Serial.printf("  Nearest Anchor: %s (Heard %u s ago | Hop: %d | RSSI: %d dBm)\n",
                            zoneTracker.getNearestAnchorId(),
                            (unsigned)(zoneTracker.getTimeSinceLastBeaconMs() / 1000),
                            zoneTracker.getHopDistance(),
                            zoneTracker.getRssi());
            } else {
              Serial.println("  Nearest Anchor: NONE (Listening for stationary tunnel anchors...)");
            }
            Serial.println("  Usage: 'zone <name>' for manual test override, 'zone auto' to resume auto-tracking");
          }
        } else if (strcmp(newZone, "auto") == 0) {
          if (nodeConfigManager.getRole() == ROLE_WEARABLE) {
            zoneTracker.resumeAutoTracking();
          } else {
            Serial.println("[CLI] 'zone auto' is only applicable to Wearable tags. Stationary anchors require a fixed zone.");
          }
        } else {
          if (nodeConfigManager.getRole() == ROLE_WEARABLE) {
            zoneTracker.setManualOverride(newZone);
            Serial.printf("[CLI] Wearable test zone override set to: %s (Type 'zone auto' to resume proximity tracking)\n", newZone);
          } else {
            NodeConfig cfg = nodeConfigManager.get();
            strncpy(cfg.zone_id, newZone, sizeof(cfg.zone_id) - 1);
            if (!nodeConfigManager.save(cfg, true)) return;
            Serial.printf("[CLI] Stationary node zone updated to: %s\n", cfg.zone_id);
          }
        }
      } else if (strcmp(cmd, "wifi") == 0) {
        Serial.println("\n+--------------------------------------------------------------+");
        Serial.println("|                  WI-FI & UPLINK STATUS                       |");
        Serial.println("+--------------------------------------------------------------+");
        Serial.printf("  Wi-Fi Status  : %s\n", (WiFi.status() == WL_CONNECTED) ? "CONNECTED" : "DISCONNECTED");
        if (WiFi.status() == WL_CONNECTED) {
          Serial.printf("  Connected SSID: %s\n", WiFi.SSID().c_str());
          Serial.printf("  IP Address    : %s\n", WiFi.localIP().toString().c_str());
          Serial.printf("  Subnet Mask   : %s\n", WiFi.subnetMask().toString().c_str());
          Serial.printf("  Router Gateway: %s\n", WiFi.gatewayIP().toString().c_str());
          Serial.printf("  Channel / RSSI: CH %u | %d dBm\n", static_cast<unsigned>(WiFi.channel()), WiFi.RSSI());
        } else if (nodeConfigManager.getRole() == ROLE_GATEWAY && !captivePortal.isActive() && millis() < 35000) {
          Serial.println("  Startup Note  : painlessMesh delays the first manual STA scan by ~30s after boot.");
        }
        Serial.printf("  Configured GW : %s\n", *nodeConfigManager.getUplinkSsid() ? nodeConfigManager.getUplinkSsid() : "(empty)");
        Serial.printf("  Mesh Channel  : CH %u\n", static_cast<unsigned>(nodeConfigManager.getMeshChannel()));
        if (nodeConfigManager.getRole() == ROLE_GATEWAY) {
          switch (g_gwWifiDiag.preflight) {
            case GatewayWifiPreflightState::MatchedChannel:
              Serial.printf("  Boot 2.4G Scan: MATCHED on CH %u (%" PRId32 " dBm)\n",
                            static_cast<unsigned>(g_gwWifiDiag.detectedChannel), g_gwWifiDiag.detectedRssi);
              break;
            case GatewayWifiPreflightState::ChannelMismatch:
              Serial.printf("  Boot 2.4G Scan: MISMATCH - AP is on CH %u (%" PRId32 " dBm), mesh locked to CH %u\n",
                            static_cast<unsigned>(g_gwWifiDiag.detectedChannel), g_gwWifiDiag.detectedRssi,
                            static_cast<unsigned>(g_gwWifiDiag.commissionedChannel));
              break;
            case GatewayWifiPreflightState::NotFound24Ghz:
              Serial.println("  Boot 2.4G Scan: NOT FOUND on 2.4 GHz (5 GHz-only, hidden SSID, out of range, or typo)");
              break;
            case GatewayWifiPreflightState::EmptySsid:
              Serial.println("  Boot 2.4G Scan: SKIPPED (uplink SSID is empty)");
              break;
            case GatewayWifiPreflightState::ScanFailed:
              Serial.println("  Boot 2.4G Scan: FAILED");
              break;
            default:
              Serial.println("  Boot 2.4G Scan: NOT RUN");
              break;
          }
          const uint8_t reason = g_gwWifiDiag.lastDisconnectReason;
          const uint32_t disconnects = g_gwWifiDiag.disconnectCount;
          if (reason != 0) {
            Serial.printf("  Last Disconn. : reason=%u (%s) | count=%" PRIu32 "\n",
                          static_cast<unsigned>(reason), wifiDisconnectReasonHint(reason), disconnects);
          } else if (disconnects > 0) {
            Serial.printf("  Disconnects   : %" PRIu32 " since boot\n", disconnects);
          }
        }
        Serial.printf("  Backend URL   : %s\n", nodeConfigManager.getBackendUrl());
        Serial.printf("  Device Trust  : %s | Gateway Key: %s\n",
                      DeviceTrust::ready() ? "READY" : "INACTIVE",
                      *nodeConfigManager.getBackendApiKey() ? "LOADED" : "ABSENT");
        Serial.printf("  Gateway State : %s\n", gatewayManager.getStateString());
        Serial.println("+--------------------------------------------------------------+\n");
      } else if (strncmp(cmd, "mdns ", 5) == 0) {
        char* host = cmd + 5;
        while (*host == ' ') host++;
        if (strlen(host) > 0) {
          IPAddress ip = gatewayManager.resolveMdns(host, true);
          if ((uint32_t)ip != 0) {
            Serial.printf("[CLI] mDNS Resolution: '%s' -> %s\n", host, ip.toString().c_str());
          } else {
            Serial.printf("[CLI ERROR] Could not resolve '%s' via Multicast DNS.\n", host);
          }
        } else {
          Serial.println("[CLI] Usage: mdns <hostname> (e.g., mdns innovation-hub03.local)");
        }
      } else if (strcmp(cmd, "testpost") == 0) {
        Serial.println("\n[CLI] Generating and dispatching live test heartbeat...");
        MessageEnvelope env{};
        env.version = PROTOCOL_VERSION;
        env.msg_type = MSG_HEARTBEAT;
        env.seq = nodeConfigManager.nextSequence();
        if (env.seq == 0) return;
        strlcpy(env.sender_id, nodeConfigManager.getDeviceId(), sizeof(env.sender_id));
        strlcpy(env.role, nodeRoleToString(nodeConfigManager.getRole()), sizeof(env.role));
        strlcpy(env.zone_id, (nodeConfigManager.getRole() == ROLE_WEARABLE) ? zoneTracker.getCurrentZone() : nodeConfigManager.getZoneId(), sizeof(env.zone_id));
        env.uptime_ms = millis();

        HeartbeatData hb{};
        hb.free_heap = ESP.getFreeHeap();
        hb.mesh_node_count = mesh.getNodeList().size();
        SensorReadings s = sensorRuntime.snapshot();
        hb.battery_v = s.battery_v;
        hb.battery_pct = s.battery_pct;

        String packet;
        if (serializeHeartbeat(env, hb, packet)) {
          bool ok = gatewayManager.sendDirectTestPacket(packet, MSG_HEARTBEAT);
          if (ok) {
            Serial.println("[CLI] Test heartbeat successfully pushed to backend! Check dashboard.");
          } else {
            Serial.println("[CLI ERROR] Test heartbeat was not accepted. Inspect the response above; Verify the protected local credential bundle and gateway activation.");
          }
        }
      } else if (Enrollment::command(cmd, "api")) {
        char* newApi = cmd + 3;
        while (*newApi == ' ') newApi++;
        if (strlen(newApi) > 0) {
          NodeConfig cfg = nodeConfigManager.get();
          strncpy(cfg.backend_url, newApi, sizeof(cfg.backend_url) - 1);
          if (!nodeConfigManager.save(cfg, true)) return;
          Serial.printf("[CLI] Backend REST URL updated to: %s\n", cfg.backend_url);
        } else {
          Serial.printf("[CLI] Current Backend URL: %s\n", nodeConfigManager.getBackendUrl());
          Serial.println("  Usage: api <url> (e.g., api http://innovation-hub03.local:8000)");
        }
      } else if (Enrollment::command(cmd, "key") || Enrollment::command(cmd, "apikey")) {
        Serial.printf("[TRUST] Gateway credential: %s. Use the protected enrollment bundle for changes.\n",
                      *nodeConfigManager.getBackendApiKey() ? "loaded" : "absent");
      } else if (strncmp(cmd, "uplink", 6) == 0) {
        char* args = cmd + 6;
        while (*args == ' ') args++;
        if (strlen(args) > 0) {
          char ssidBuf[sizeof(NodeConfig::uplink_ssid)] = {0};
          char passBuf[sizeof(NodeConfig::uplink_password)] = {0};
          const char* ssidSrc = nullptr;
          size_t ssidLen = 0;
          const char* passSrc = "";

          if (*args == '"') {
            ssidSrc = args + 1;
            char* endQuote = strchr(args + 1, '"');
            if (!endQuote) {
              Serial.println("[CLI ERROR] Unterminated quote in SSID. Usage: uplink \"My SSID\" [password]");
              return;
            }
            ssidLen = static_cast<size_t>(endQuote - ssidSrc);
            char* p = endQuote + 1;
            while (*p == ' ') p++;
            passSrc = p;
          } else {
            ssidSrc = args;
            char* space = strchr(args, ' ');
            if (space) {
              ssidLen = static_cast<size_t>(space - ssidSrc);
              char* p = space + 1;
              while (*p == ' ') p++;
              passSrc = p;
            } else {
              ssidLen = strlen(ssidSrc);
            }
          }

          if (ssidLen == 0 || ssidLen >= sizeof(ssidBuf)) {
            Serial.println("[CLI ERROR] Uplink SSID must be 1 to 32 characters.");
            return;
          }
          if (strlen(passSrc) >= sizeof(passBuf)) {
            Serial.println("[CLI ERROR] Uplink password must be 63 characters or fewer.");
            return;
          }
          memcpy(ssidBuf, ssidSrc, ssidLen);
          ssidBuf[ssidLen] = '\0';
          strlcpy(passBuf, passSrc, sizeof(passBuf));

          NodeConfig cfg = nodeConfigManager.get();
          strlcpy(cfg.uplink_ssid, ssidBuf, sizeof(cfg.uplink_ssid));
          strlcpy(cfg.uplink_password, passBuf, sizeof(cfg.uplink_password));
          if (!nodeConfigManager.save(cfg, true)) return;
          Serial.printf("[CLI] Uplink Wi-Fi credentials updated: SSID='%s'\n", cfg.uplink_ssid);
          Serial.println("[CLI] Run 'reboot' to apply the new uplink Wi-Fi credentials.");
        } else {
          Serial.printf("[CLI] Uplink Wi-Fi: SSID='%s'\n", nodeConfigManager.getUplinkSsid());
          Serial.println("  Usage: uplink <ssid> [password]  (use quotes for SSIDs with spaces)");
        }
      } else if (strncmp(cmd, "buffer-archive ", 15) == 0) {
        if (nodeConfigManager.getRole() != ROLE_GATEWAY
            || !gatewayManager.getBuffer().archiveForCutover(String(cmd + 15))) {
          Serial.println("[CLI] Archive refused. Use the current installation UUID, valid local trust, and an empty archive destination.");
        }
      } else if (strcmp(cmd, "trust") == 0 || strcmp(cmd, "trust-status") == 0) {
        DeviceTrust::printStatus();
      } else if (Enrollment::command(cmd, "trust-init")) {
        handleTrustInit(cmd + 10);
      } else if (Enrollment::command(cmd, "trust-wipe")) {
        handleTrustWipe(cmd + 10);
      } else if (strcmp(cmd, "buffer") == 0) {
        if (nodeConfigManager.getRole() == ROLE_GATEWAY || g_originEnabled) {
          OfflineBuffer& buf = nodeConfigManager.getRole() == ROLE_GATEWAY
            ? gatewayManager.getBuffer() : originPriorityBuffer;
          const QueueDiagnostics queue = deliveryDiagnostics();
          Serial.println("\n+--------------------------------------------------------------+");
          Serial.println("|                 PRIORITY DELIVERY BUFFER                    |");
          Serial.println("+--------------------------------------------------------------+");
          Serial.printf("  Flash Storage  : %s\n", buf.isFlashAvailable() ? "AVAILABLE (LittleFS Mounted)" : "UNAVAILABLE (PRIORITY RETENTION BLOCKED)");
          Serial.printf("  Storage State  : %s; capacity_screen=%s (physical capacity NOT established)\n",
                        queue.storage_degraded ? "DEGRADED" : "No failure reported", buf.capacityReady() ? "PASS" : "FAIL");
          Serial.printf("  Filesystem     : used=%u total=%u; reserve=131072 bytes\n",
                        unsigned(buf.filesystemUsed()), unsigned(buf.filesystemTotal()));
          Serial.printf("  Priority Bytes : %u; corrupt=%u foreign=%u\n", unsigned(buf.priorityBytes()),
                        unsigned(buf.corruptCount()), unsigned(buf.foreignCount()));
          Serial.printf("  Queued Packets : %u (Priority: %u | Standard: %u)\n",
                        buf.count(), buf.getPriorityCount(), buf.getStandardCount());
          const uint32_t nowMs = millis();
          Serial.printf("  Deferred (now) : Priority: %u | Standard: %u\n",
                        unsigned(buf.deferredPriorityCount(nowMs)), unsigned(buf.deferredStandardCount(nowMs)));
          Serial.printf("  Total Flushed  : %u\n", buf.getTotalFlushed());
          Serial.printf("  Losses (boot)  : %u; prior boot history unavailable\n", buf.getTotalDropped());
          Serial.printf("  Routine (boot) : coalesced=%u stale_discarded=%u rejected=%u (capacity=%u memory=%u invalid=%u)\n",
                        queue.routine_coalesced, queue.routine_discarded, queue.routine_rejected,
                        queue.routine_capacity_rejected, queue.routine_memory_rejected, queue.routine_invalid);
          Serial.printf("  Counter scope  : SINCE_BOOT; boot=%s\n", DeviceTrust::bootNonce());
          Serial.println("+--------------------------------------------------------------+\n");
        } else {
          Serial.println("[CLI] Delivery retention is inactive; inspect provisioning and trust state.");
        }
      } else if (strcmp(cmd, "reset") == 0) {
        if (!nodeConfigManager.clear()) return;
        delay(300);
        ESP.restart();
      } else if (strcmp(cmd, "reboot") == 0 || strcmp(cmd, "restart") == 0) {
        Serial.println("\n[CLI] Restarting ESP32...");
        delay(100);
        ESP.restart();
      } else {
        Serial.println("[CLI] Unknown command. Type 'help' for available commands.");
      }

      memset(cliBuf, 0, sizeof(cliBuf));
    } else if (!discardLine && c != '\0' && cliIndex < sizeof(cliBuf) - 1) {
      cliBuf[cliIndex++] = c;
    } else {
      discardLine = true;
    }
  }
}

// ----------------------------------------------------------------------------
// SETUP & INITIALIZATION
// ----------------------------------------------------------------------------
void setup() {
  Serial.begin(115200);

  // On ESP32-S3, Serial runs via native USB CDC which needs time to enumerate.
  // Wait up to 3 seconds for the USB host to connect, or proceed headless.
  uint32_t serialWaitStart = millis();
  while (!Serial && (millis() - serialWaitStart < 3000)) {
    delay(10);
  }
  delay(200);
  printBootDiagnostics();

  // 1. Initialize Dynamic NVS Configuration Subsystem
  nodeConfigManager.begin();
  zoneTracker.begin((nodeConfigManager.getRole() == ROLE_WEARABLE) ? "UNASSIGNED" : nodeConfigManager.getZoneId());
  printDiagnosticBanner();

  // If onboard BOOT button (GPIO 0) is held during startup, force into SoftAP setup mode.
  // Skip if already unprovisioned to prevent reboot loops (user may still be holding button).
  pinMode(PIN_BOOT_BUTTON, INPUT_PULLUP);
  delay(50); // Debounce settle
  if (digitalRead(PIN_BOOT_BUTTON) == LOW && nodeConfigManager.isProvisioned()) {
    Serial.println("\n[SETUP] Onboard BOOT button (GPIO 0) held during startup!");
    Serial.println("[SETUP] Forcing direct entry into SoftAP Setup Mode (Captive Portal)...");
    nodeConfigManager.enterSetupMode(true);
  }

  // 2. Initialize Hardware Abstraction Layer (MQ-7, MPU6050, Battery ADC)
  sensorHAL.begin();
  const bool alarmStateReady = localAlarmStore.begin();
  g_alarmInitFailure = !alarmStateReady;
  g_latchedMask = localAlarmStore.mask();
  g_sosSequence = localAlarmStore.sosSequence();
  g_fallSequence = localAlarmStore.fallSequence();
  sensorHAL.restoreLocalAlarms(g_latchedMask);
  if (!alarmStateReady) {
    ESP_LOGE(ALERT_TAG, "Local alarm NVS unavailable/corrupt; record preserved, monitoring degraded");
    sensorRuntime.setPersistenceDegraded(true);
  }
  if (!sensorRuntime.begin(nodeConfigManager.get().co_warning_ppm, nodeConfigManager.get().co_critical_ppm,
                           nodeConfigManager.getRole() == ROLE_WEARABLE,
                           nodeConfigManager.get().co_warning_reset_ppm, nodeConfigManager.get().co_critical_reset_ppm)) {
    ESP_LOGE(BOOT_TAG, "Sensor task unavailable; local monitoring cannot start");
    sensorHAL.setAlarmIndication(true, SEVERITY_CRITICAL);
    while (true) delay(1000); // Explicit startup failure, not a false healthy node.
  }
  if (!DeviceTrust::begin()) {
    ESP_LOGE(TRUST_TAG, "Local enrollment trust unavailable; remote commands and operational traffic disabled");
  } else {
    ESP_LOGI(TRUST_TAG, "Local enrollment trust verified");
  }
  if (nodeConfigManager.isProvisioned() && DeviceTrust::ready() && nodeConfigManager.getRole() != ROLE_GATEWAY) {
    g_originEnabled = true;
    if (!originPriorityBuffer.begin(BUFFER_MAX_RAM_ITEMS, 12)) {
      ESP_LOGE(ALERT_TAG, "Origin priority retention degraded; required capacity=12, reserve=128KiB; no formatting performed");
    }
  }
  updatePersistenceHealth();

  // 3. Operational Mode Dispatch
  if (!nodeConfigManager.meshConfigured()) {
    // MODE: SOFTAP CAPTIVE PORTAL COMMISSIONING
    // Radio is dedicated solely to SoftAP. Mesh is halted to prevent Wi-Fi channel/AP collision!
    ESP_LOGI(BOOT_TAG, "Entering captive portal mode");
    captivePortal.begin();
  } else {
    // MODE: PRODUCTION WIRELESS MESH
    ESP_LOGI(BOOT_TAG, "Entering production mesh mode; role=%s", nodeRoleToString(nodeConfigManager.getRole()));

    // painlessMesh 1.5.7 signature is (ssid, password, scheduler, port,
    // connectMode, channel). Keep the TCP port and radio channel explicit.
    uint8_t meshChannel = nodeConfigManager.getMeshChannel();
    if (meshChannel < 1 || meshChannel > 13) {
      ESP_LOGW(MESH_TAG, "Invalid commissioned channel %u; using default %u",
               static_cast<unsigned>(meshChannel), static_cast<unsigned>(MESH_CHANNEL));
      meshChannel = MESH_CHANNEL;
    }
    if (nodeConfigManager.getRole() == ROLE_GATEWAY) {
      // One bounded 2.4 GHz preflight scan before painlessMesh owns the radio
      // surfaces channel mismatches or 5 GHz-only routers explicitly.
      runGatewayWifiPreflight(nodeConfigManager.getUplinkSsid(), meshChannel);
    }
    mesh.setDebugMsgTypes(ERROR | STARTUP);
    mesh.init(nodeConfigManager.getMeshPrefix(),
              nodeConfigManager.getMeshPassword(),
              &userScheduler,
              MESH_PORT,
              WIFI_AP_STA,
              meshChannel);

    // All production nodes expect the Gateway root. This helps a partitioned
    // node continue searching for the path to the configured bridge.
    mesh.setContainsRoot(true);

    mesh.onReceive(&receivedCallback);
    mesh.onNewConnection(&newConnectionCallback);
    mesh.onChangedConnections(&changedConnectionCallback);

    // Register scheduled tasks
    userScheduler.addTask(taskSendProvRequest);
    taskSendProvRequest.enable();
    userScheduler.addTask(taskSendHeartbeat);
    if (nodeConfigManager.getRole() == ROLE_STATIONARY_ANCHOR) {
      taskSendHeartbeat.setInterval(ANCHOR_BEACON_INTERVAL_MS);
    }
    if (nodeConfigManager.isProvisioned()) taskSendHeartbeat.enable();

    // Enable telemetry for WEARABLE tags, or GATEWAY nodes (Desk Testing Mode)
    if (nodeConfigManager.isProvisioned() && (nodeConfigManager.getRole() == ROLE_WEARABLE || nodeConfigManager.getRole() == ROLE_GATEWAY)) {
      userScheduler.addTask(taskSendTelemetry);
      taskSendTelemetry.enable();
    }

    if (nodeConfigManager.getRole() == ROLE_GATEWAY) {
      // Configure the router association through painlessMesh. The library
      // owns station scanning and reconnects, avoiding competing WiFi.begin()
      // calls against the mesh STA interface.
      mesh.setRoot(true);
      WiFi.onEvent(gatewayWiFiEvent);
      mesh.stationManual(nodeConfigManager.getUplinkSsid(),
                         nodeConfigManager.getUplinkPassword());

      gatewayManager.setDownlinkCallback([](const String& downlinkMsg) {
        StaticJsonDocument<2048> command;
        if (!deserializeJson(command, downlinkMsg) && String(command["hardware_id"] | "") == nodeConfigManager.getChipId()) {
          handlePlatformCommand(downlinkMsg, [](const String& response) { gatewayManager.handleIncomingMeshPacket(0, response); });
          return;
        }
        mesh.sendBroadcast(downlinkMsg);
        static DiagnosticInterval<ARDUHAL_LOG_LEVEL_DEBUG> downlinkLog;
        if (downlinkLog.ready()) ESP_LOGD(MESH_TAG, "Downlink broadcast requested; bytes=%zu", downlinkMsg.length());
      });

      gatewayManager.begin(
        nodeConfigManager.getUplinkSsid(),
        nodeConfigManager.getUplinkPassword(),
        nodeConfigManager.getBackendUrl(),
        nodeConfigManager.getBackendApiKey(),
        nodeConfigManager.getDeviceId(),
        meshChannel
      );
    }

    ESP_LOGI(MESH_TAG, "Mesh startup configured; port=%u channel=%u",
             static_cast<unsigned>(MESH_PORT), static_cast<unsigned>(meshChannel));
  }
}

// ----------------------------------------------------------------------------
// MAIN LOOP
// ----------------------------------------------------------------------------
void loop() {
  LocalSafetyEvent safetyEvent;
  while (sensorRuntime.nextEvent(safetyEvent)) {
    switch (safetyEvent.kind) {
      case LocalSafetyKind::Sos:
      case LocalSafetyKind::Fall: {
        const bool sos = safetyEvent.kind == LocalSafetyKind::Sos;
        const uint32_t sequence = nodeConfigManager.nextSequence();
        g_sequenceFailure |= sequence == 0;
        g_latchedMask |= sos ? Safety::Sos : Safety::Fall;
        if (sos) g_sosSequence = sequence; else g_fallSequence = sequence;
        persistLocalAlarmState(); // All flash work remains outside the sensor owner.
        sendReservedAlert(SEVERITY_CRITICAL, sos ? "PANIC_SOS" : "MAN_DOWN",
                          sos ? "Physical SOS press" : "IMU impact and inactivity confirmed",
                          safetyEvent.value, sequence, safetyEvent.observedMs, safetyEvent.capture);
        break;
      }
      case LocalSafetyKind::Acknowledge: {
        const uint32_t sos = (safetyEvent.cleared & Safety::Sos) ? g_sosSequence : 0;
        const uint32_t fall = (safetyEvent.cleared & Safety::Fall) ? g_fallSequence : 0;
        g_latchedMask &= ~safetyEvent.cleared;
        persistLocalAlarmState();
        sendLocalAckEvent(safetyEvent.cleared, 2000, sos, fall, safetyEvent.capture);
        break;
      }
      case LocalSafetyKind::GasWarning:
        sendReservedAlert(SEVERITY_WARNING, "GAS_CO_HIGH", "CO warning threshold exceeded", safetyEvent.value,
                          nodeConfigManager.nextSequence(), safetyEvent.observedMs, safetyEvent.capture); break;
      case LocalSafetyKind::GasCritical:
        sendReservedAlert(SEVERITY_CRITICAL, "GAS_CO_CRITICAL", "CO critical threshold exceeded", safetyEvent.value,
                          nodeConfigManager.nextSequence(), safetyEvent.observedMs, safetyEvent.capture); break;
      case LocalSafetyKind::SensorFault:
        sendReservedAlert(SEVERITY_WARNING, "SENSOR_FAULT", "Expected sensor failed: mask 1=motion 2=environment 4=battery", safetyEvent.value,
                          nodeConfigManager.nextSequence(), safetyEvent.observedMs, safetyEvent.capture); break;
    }
  }

  static DiagnosticInterval<ARDUHAL_LOG_LEVEL_WARN> timingLog;
  const SensorRuntimeStatus timing = sensorRuntime.status();
  static DiagnosticInterval<ARDUHAL_LOG_LEVEL_ERROR> watchdogLog;
  if ((!timing.watchdogRegistered || timing.watchdogError) && watchdogLog.ready()) {
    ESP_LOGE(ALERT_TAG, "Sensor task watchdog degraded; registered=%d error=%" PRId32 " failures=%" PRIu32,
             timing.watchdogRegistered, timing.watchdogError, timing.watchdogFailures);
  }
  static uint32_t alarmStoreRetryAt = 0;
  if (g_alarmStateDirty && uint32_t(millis() - alarmStoreRetryAt) >= 1000) {
    alarmStoreRetryAt = millis();
    persistLocalAlarmState();
  }
  static DiagnosticInterval<ARDUHAL_LOG_LEVEL_ERROR> alarmStoreLog;
  if (timing.persistenceDegraded && alarmStoreLog.ready()) {
    ESP_LOGE(ALERT_TAG, "Local safety retention degraded; inspect alarm/sequence and delivery storage");
  }
  if ((timing.missedDeadlines || timing.eventOverflows || timing.snapshotMisses) && timingLog.ready()) {
    ESP_LOGW(ALERT_TAG, "Sensor scheduling degraded; max_gap_ms=%" PRIu32 " missed=%" PRIu32 " event_overflow=%" PRIu32 " snapshot_miss=%" PRIu32,
             timing.maxSampleGapMs, timing.missedDeadlines, timing.eventOverflows, timing.snapshotMisses);
  }

  // Drives dynamic subterranean zone tracking (Option 1: Anchor Proximity)
  zoneTracker.update();

  // Immediate movement event check (emits boundary crossing updates promptly)
  if (nodeConfigManager.getRole() == ROLE_WEARABLE && zoneTracker.consumeMovementEvent()) {
    static DiagnosticInterval<ARDUHAL_LOG_LEVEL_DEBUG> movementLog;
    if (movementLog.ready()) ESP_LOGD(ZONE_TAG, "Location evidence changed; immediate telemetry requested");
    sendTelemetryTask();
  }

  // Option 3: Handle captive portal client requests if setup AP is active
  if (captivePortal.isActive()) {
    captivePortal.update();
  } else {
    // Drives mesh packet routing & scheduler
    mesh.update();
    radioDiagnosticsUpdate(mesh.getNodeId(), nodeConfigManager.getDeviceId());

    if (nodeConfigManager.getRole() == ROLE_GATEWAY) {
      gatewayManager.update();
    } else updateOriginDelivery();
  }
  updatePersistenceHealth();

  // Non-blocking Serial CLI Command Parser
  handleSerialCLI();

  // SoftAP Configuration Trigger: Hold onboard BOOT button (GPIO 0) >= 3s
  if (digitalRead(PIN_BOOT_BUTTON) == LOW) {
    if (g_bootButtonHoldStartTime == 0) {
      g_bootButtonHoldStartTime = millis();
    } else if (millis() - g_bootButtonHoldStartTime >= 3000 && !g_bootSetupArmed) {
      g_bootSetupArmed = true;
      Serial.println("\n==============================================================");
      Serial.println("[SETUP] Onboard BOOT button (GPIO 0) held for 3 seconds!");
      Serial.println("[SETUP] Release button now... rebooting into SoftAP Setup Mode.");
      Serial.println("==============================================================");
      Serial.flush();
      // Running safety task owns indicators; commissioning must not silence it.
      nodeConfigManager.enterSetupMode(true);

      // Wait for user to physically release the BOOT button before restarting
      Serial.println("[SETUP] Waiting for BOOT button release...");
      Serial.flush();
      while (digitalRead(PIN_BOOT_BUTTON) == LOW) {
        delay(50);
      }
      delay(300); // Extra debounce after release
      Serial.println("[SETUP] BOOT button released. Restarting now...");
      Serial.flush();
      delay(200);
      ESP.restart();
    }
  } else {
    g_bootButtonHoldStartTime = 0;
  }
}
