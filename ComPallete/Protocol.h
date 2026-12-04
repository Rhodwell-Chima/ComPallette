#ifndef PROTOCOL_H
#define PROTOCOL_H

#include <Arduino.h>
#include <ArduinoJson.h>
#include <math.h>
#include "Config.h"
#include "CaptureMetadata.h"

// ============================================================================
// COMPALLETTE - SIGNED OPERATIONAL v3 / SEPARATE DISCOVERY & CONTROL
// ============================================================================
// Wire version 2 supports:
// - Canonical environmental metrics (temperature, humidity, pressure, gas resistance)
// - BME688 without CO fabrication (raw gas resistance in ohms)
// - Direct anchor context (anchor ID, zone, link state, hop distance, RSSI)
// - Local physical alarm acknowledgement events
// - Legacy operational decoding only in explicitly selected development builds

#define PROTOCOL_VERSION 3
#define DISCOVERY_PROTOCOL_VERSION 2
constexpr size_t MAX_OPERATIONAL_FRAME_BYTES = 2048;

// ----------------------------------------------------------------------------
// Enumerations
// ----------------------------------------------------------------------------
enum MessageType {
  MSG_UNKNOWN = 0,
  MSG_HEARTBEAT,
  MSG_TELEMETRY,
  MSG_ALERT,
  MSG_LOCAL_ACK,
  MSG_ACK,
  MSG_PROV_REQ,
  MSG_PROV_ASSIGN,
  MSG_PROV_CONFIRM,
  MSG_COMMAND_RESULT
};

enum AlertSeverity {
  SEVERITY_NONE = 0,
  SEVERITY_INFO,
  SEVERITY_WARNING,
  SEVERITY_CRITICAL
};

// ----------------------------------------------------------------------------
// Protocol Data Structures
// ----------------------------------------------------------------------------

// Standardized message envelope wrapping every packet
struct MessageEnvelope {
  uint8_t       version = PROTOCOL_VERSION;
  MessageType   msg_type = MSG_UNKNOWN; // Type of message
  uint32_t      seq = 0;              // Incremental sequence counter
  char          sender_id[24] = {0};  // Device / Personnel identifier
  char          role[20] = {0};       // "WEARABLE", "ANCHOR", "GATEWAY"
  char          zone_id[24] = {0};    // Spatial anchor/zone (e.g., "ZONE-A")
  uint32_t      uptime_ms = 0;        // Sender uptime in ms
  // Wire v2 Anchor Proximity Context
  char          anchor_id[24] = {0};  // Nearest stationary anchor ID (e.g. "ANCHOR-Z01")
  char          anchor_zone[24] = {0};// Anchor physical zone
  char          link_state[16] = {0}; // "CURRENT", "TRANSITIONING", "AMBIGUOUS", "LAST_KNOWN", "UNKNOWN"
  int8_t        hop_distance = 0;     // 1 = direct anchor, >1 = relay
  int8_t        rssi = 0;             // Signal strength in dBm
  char          installation_id[37] = {};
  char          hardware_id[33] = {};
  Observation::Capture capture;
};

// Telemetry Payload (periodic environmental and device status)
struct TelemetryData {
  bool mpu_healthy = false;
  uint8_t sensor_fault_mask = 0;
  float   temp_c = NAN;              // Ambient temperature (Celsius)
  float   humidity_pct = NAN;        // Relative humidity (%)
  float   pressure_pa = NAN;         // Barometric pressure (Pascals)
  float   gas_resistance_ohm = NAN;  // Raw BME688 gas resistance (Ohms)
  bool    bme_healthy = false;        // BME688 health state
  bool    bme_warming = false;        // Gas heater conditioning / warmup flag
  bool    bme_gas_valid = false;      // Gas reading validity
  float   battery_v = NAN;           // Battery voltage
  float   battery_pct = NAN;         // Battery percentage (0-100%)
  bool    fall_detected = false;      // True if fall/man-down condition detected
  bool    is_simulated = false;       // True if data is synthetic
  bool    sensor_ok = false;          // True if sensors healthy
  float   co_ppm = NAN;              // Carbon Monoxide in ppm (legacy hardware only)
  bool    has_co = false;             // False for BME688, true for legacy MQ-7
};

// Alert Payload (event-driven safety events)
struct AlertData {
  AlertSeverity severity = SEVERITY_WARNING; // INFO, WARNING, CRITICAL
  char          alert_code[24] = {0}; // e.g. "MAN_DOWN", "PANIC_SOS", "GAS_CRITICAL"
  char          details[64] = {0};    // Human-readable summary
  float         trigger_value = 0.0f; // Reading that triggered alert
};

// Local Physical Alarm Acknowledgement Event
struct LocalAckData {
  uint8_t       cleared_alarms = 0;   // Mask of alarms cleared by hold
  uint32_t      held_ms = 0;          // Duration button was held (>= 2000 ms)
  char          device_id[24] = {0};  // Device identifier
  uint32_t      cleared_event_sequences[2] = {};
  uint8_t       cleared_event_count = 0;
};

// Heartbeat Payload (device health & mesh statistics)
struct QueueDiagnostics {
  bool available = false, filesystem_known = false;
  bool storage_full = false, storage_degraded = false;
  uint32_t priority_count = 0, priority_bytes = 0, priority_capacity = 0;
  uint32_t fs_total_bytes = 0, fs_used_bytes = 0;
  uint32_t temporary_count = 0, corrupt_count = 0, foreign_count = 0;
  uint32_t routine_coalesced = 0, routine_discarded = 0, routine_rejected = 0;
  uint32_t control_rejected = 0, priority_rejected = 0;
  uint32_t routine_memory_rejected = 0, routine_capacity_rejected = 0, routine_invalid = 0;
};
struct HeartbeatData {
  QueueDiagnostics queue;
  char      boot_nonce[33] = {};
  uint32_t  reset_reason = 0;
  uint32_t  sample_max_gap_ms = 0, sample_missed = 0, sample_late = 0;
  uint32_t  event_overflows = 0, snapshot_misses = 0, sensor_stack_free = 0;
  bool      watchdog_registered = false, persistence_degraded = false;
  int32_t   watchdog_error = 0;
  uint32_t  watchdog_failures = 0;
  uint32_t  free_heap = 0;            // Free heap memory in bytes
  int       mesh_node_count = 0;      // Number of peers visible to this node
  float     battery_v = NAN;         // Battery voltage
  float     battery_pct = NAN;       // Battery percentage
};

// ----------------------------------------------------------------------------
// Provisioning Wire Structures
// ----------------------------------------------------------------------------

struct ProvisioningRequestData {
  char      chip_mac[20] = {0};       // Factory IEEE MAC address
  char      chip_id[16] = {0};        // Hardware hex chip identifier
  uint32_t  mesh_node_id = 0;         // painlessMesh local chip ID
  char      fw_version[12] = {0};     // Firmware version
  float     battery_v = NAN;         // Measured battery voltage
  bool      bme_healthy = false;      // Environmental sensor status
  bool      mq_healthy = false;       // Legacy MQ gas sensor status
  bool      mpu_healthy = false;      // MPU6050 IMU status
};

struct ProvisioningAssignData {
  char      target_chip[16];          // Target hardware chip ID
  char      assigned_id[24];          // Assigned badge ID
  char      role[20];                 // "WEARABLE", "ANCHOR", "GATEWAY"
  char      zone_id[32];              // Assigned zone
  float     co_warn;                  // Warning limit
  float     co_crit;                  // Evacuation limit
  bool      reboot_now;               // True to trigger restart
};

struct ProvisioningConfirmData {
  char      chip_id[16];              // Confirmed hardware chip ID
  char      status[24];               // "SUCCESS_COMMISSIONED"
};

// ----------------------------------------------------------------------------
// Helper Functions: Enum-to-String Conversions
// ----------------------------------------------------------------------------
const char* messageTypeToString(MessageType type);
MessageType stringToMessageType(const char* str);

const char* alertSeverityToString(AlertSeverity sev);
AlertSeverity stringToAlertSeverity(const char* str);

// ----------------------------------------------------------------------------
// Serialization Functions
// ----------------------------------------------------------------------------
bool serializeTelemetry(const MessageEnvelope& env, const TelemetryData& data, String& outJson);
// Bounded untrusted routing inspection; backend normalization authenticates events.
bool inspectWirePacket(const String& wire, JsonDocument& body);
// Caller supplies a receipt from the authorized backend transport. Originating
// devices additionally authenticate their own signed receipts with their key.
bool matchesBackendPersistenceReceipt(JsonVariantConst receipt, const String& eventWire);
bool serializeAlert(const MessageEnvelope& env, const AlertData& alert, String& outJson);
bool serializeLocalAck(const MessageEnvelope& env, const LocalAckData& ack, String& outJson);
bool serializeHeartbeat(const MessageEnvelope& env, const HeartbeatData& hb, String& outJson);
bool serializeProvRequest(const MessageEnvelope& env, const ProvisioningRequestData& req, String& outJson);
bool serializeProvAssign(const MessageEnvelope& env, const ProvisioningAssignData& assign, String& outJson);
bool serializeProvConfirm(const MessageEnvelope& env, const ProvisioningConfirmData& conf, String& outJson);

// ----------------------------------------------------------------------------
// Deserialization & Validation Functions
// ----------------------------------------------------------------------------
bool deserializePacket(
  const String& jsonStr,
  MessageEnvelope& outEnv,
  TelemetryData& outTelemetry,
  AlertData& outAlert,
  HeartbeatData& outHb,
  bool& outIsLegacy
);

bool deserializeLocalAck(const String& jsonStr, MessageEnvelope& outEnv, LocalAckData& outAck);
bool deserializeProvAssign(const String& jsonStr, ProvisioningAssignData& outAssign);
bool deserializeProvRequest(const String& jsonStr, ProvisioningRequestData& outReq);
bool deserializeProvConfirm(const String& jsonStr, ProvisioningConfirmData& outConfirm);

bool validateEnvelope(const MessageEnvelope& env);

#endif // PROTOCOL_H
