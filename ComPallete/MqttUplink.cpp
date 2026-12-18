#include "MqttUplink.h"
#include <LittleFS.h>
#include <ArduinoJson.h>
#include <time.h>
#include "DeviceTrust.h"
#include "Logging.h"
#include "NodeConfigManager.h"
#include "WireAuthentication.h"

static const char* const MQTT_TAG = "CP_MQTT";

bool MqttUplink::stop() {
  if (client && esp_mqtt_client_destroy(client) != ESP_OK) return false;
  client = nullptr;
  connected = false;
  reconnected.store(false, std::memory_order_relaxed);
  inflight.reset();
  if (incoming) vQueueDelete(incoming);
  incoming = nullptr;
  return true;
}

bool MqttUplink::buildMqttFrame(const BufferedItem& item, String& topic, String& body) const {
  if (item.type == MSG_COMMAND_RESULT) {
    StaticJsonDocument<3072> packet;
    if (deserializeJson(packet, item.rawJson) || !packet["payload"].is<JsonObject>()) return false;
    body = "";
    serializeJson(packet["payload"], body);
    topic = prefix + "/results";
    return body.length() > 0;
  }
  topic = prefix + "/events";
  body = item.rawJson;
  return body.length() > 0;
}

bool MqttUplink::begin(const String& uri, const String& gateway, const String& credential) {
  if (!DeviceTrust::ready() || !uri.startsWith("mqtts://")) {
    ESP_LOGE(MQTT_TAG, "MQTT requires local trust and a TLS endpoint");
    return false;
  }
  // CA provisioning is explicit; never disable certificate/hostname verification.
  File certificate = LittleFS.open("/mqtt-ca.pem", "r");
  if (!certificate) {
    ESP_LOGE(MQTT_TAG, "Required MQTT CA certificate unavailable; transport disabled");
    return false;
  }
  ca = certificate.readString(); certificate.close();
  identity = gateway;
  prefix = "compallette/v1/gateways/" + identity;
  incoming = xQueueCreate(8, sizeof(Incoming));
  if (!incoming) {
    ESP_LOGE(MQTT_TAG, "MQTT receive queue allocation failed");
    return false;
  }
  esp_mqtt_client_config_t config = {};
  config.broker.address.uri = uri.c_str();
  config.broker.verification.certificate = ca.c_str();
  config.credentials.username = identity.c_str();
  config.credentials.client_id = identity.c_str();
  config.credentials.authentication.password = credential.c_str();
  config.session.disable_clean_session = true;
  config.session.keepalive = 30;
  config.buffer.size = 2048;
  config.network.reconnect_timeout_ms = 3000;
  client = esp_mqtt_client_init(&config);
  if (!client) {
    ESP_LOGE(MQTT_TAG, "MQTT client initialization failed");
    return false;
  }
  esp_mqtt_client_register_event(client, MQTT_EVENT_ANY, event, this);
  const esp_err_t result = esp_mqtt_client_start(client);
  if (result != ESP_OK) ESP_LOGE(MQTT_TAG, "MQTT client start failed; error=%d", static_cast<int>(result));
  return result == ESP_OK;
}

void MqttUplink::event(void* arg, esp_event_base_t, int32_t, void* data) {
  static_cast<MqttUplink*>(arg)->receive(static_cast<esp_mqtt_event_handle_t>(data));
}

void MqttUplink::receive(esp_mqtt_event_handle_t evt) {
  if (evt->event_id == MQTT_EVENT_CONNECTED) {
    connected = true;
    reconnected.store(true, std::memory_order_relaxed);
    esp_mqtt_client_subscribe(client, (prefix + "/receipts").c_str(), 1);
    esp_mqtt_client_subscribe(client, (prefix + "/commands").c_str(), 1);
  } else if (evt->event_id == MQTT_EVENT_DISCONNECTED) {
    connected = false;
  } else if (evt->event_id == MQTT_EVENT_ERROR && ARDUHAL_LOG_LEVEL >= ARDUHAL_LOG_LEVEL_ERROR) {
    if (evt->error_handle && evt->error_handle->error_type == MQTT_ERROR_TYPE_TCP_TRANSPORT) {
      const uint32_t flags = evt->error_handle->esp_tls_cert_verify_flags;
      if (flags) tlsVerifyFlags.fetch_or(flags, std::memory_order_relaxed);
    }
  } else if (evt->event_id == MQTT_EVENT_DATA) {
    if (evt->retain || evt->total_data_len > 2048 || evt->total_data_len <= 0) return;
    if (evt->current_data_offset == 0) {
      partialTopic = String(evt->topic, evt->topic_len);
      partialBody = "";
    }
    if (static_cast<int>(partialBody.length()) != evt->current_data_offset) return;
    partialBody += String(evt->data, evt->data_len);
    if (static_cast<int>(partialBody.length()) == evt->total_data_len) {
      Incoming message = {};
      strlcpy(message.topic, partialTopic.c_str(), sizeof(message.topic));
      strlcpy(message.body, partialBody.c_str(), sizeof(message.body));
      // Overflow leaves events buffered; the sender retries rather than claiming delivery.
      if (xQueueSend(incoming, &message, 0) != pdTRUE && ARDUHAL_LOG_LEVEL >= ARDUHAL_LOG_LEVEL_WARN) {
        droppedIncoming.fetch_add(1, std::memory_order_relaxed);
      }
    }
  }
}

void MqttUplink::update(OfflineBuffer& buffer, std::function<void(const String&)> downlink) {
  if (!client || !incoming) return;
  if (reconnected.exchange(false, std::memory_order_relaxed)) {
    buffer.clearTransientDeferrals();
    inflight.resetAttempts();
  }
  if (ARDUHAL_LOG_LEVEL >= ARDUHAL_LOG_LEVEL_WARN) {
    const bool brokerConnected = isConnected();
    if (brokerConnected != reportedConnected) {
      reportedConnected = brokerConnected;
      if (brokerConnected) {
        ESP_LOGI(MQTT_TAG, "Broker connected");
      } else {
        static DiagnosticInterval<ARDUHAL_LOG_LEVEL_WARN> disconnectLog;
        if (disconnectLog.ready()) ESP_LOGW(MQTT_TAG, "Broker disconnected");
      }
    }
  }
  static DiagnosticInterval<ARDUHAL_LOG_LEVEL_ERROR> tlsLog;
  if (ARDUHAL_LOG_LEVEL >= ARDUHAL_LOG_LEVEL_ERROR &&
      tlsVerifyFlags.load(std::memory_order_relaxed) && tlsLog.ready()) {
    const uint32_t flags = tlsVerifyFlags.exchange(0, std::memory_order_relaxed);
    ESP_LOGE(MQTT_TAG, "Broker TLS certificate validation failed; flags=0x%" PRIX32, flags);
  }
  static DiagnosticInterval<ARDUHAL_LOG_LEVEL_WARN> overflowLog;
  if (ARDUHAL_LOG_LEVEL >= ARDUHAL_LOG_LEVEL_WARN &&
      droppedIncoming.load(std::memory_order_relaxed) && overflowLog.ready()) {
    const uint32_t dropped = droppedIncoming.exchange(0, std::memory_order_relaxed);
    ESP_LOGW(MQTT_TAG, "MQTT receive queue overflow; dropped=%" PRIu32, dropped);
  }
  Incoming incomingMessage;
  while (xQueueReceive(incoming, &incomingMessage, 0) == pdTRUE) {
    StaticJsonDocument<2048> message;
    if (deserializeJson(message, incomingMessage.body)) {
      static DiagnosticInterval<ARDUHAL_LOG_LEVEL_WARN> parseLog;
      if (parseLog.ready()) ESP_LOGW(MQTT_TAG, "Malformed MQTT message rejected");
      continue;
    }
    if (String(incomingMessage.topic).endsWith("/receipts")) {
      if (strcmp(message["status"] | "", "rejected") == 0) {
        const bool matched = inflight.reject(message.as<JsonVariantConst>(),
          [](JsonVariantConst proof, const InflightFrame& sent) {
            return InflightReceipts::rejectionMatches(proof["status"] | "", proof["installation_id"] | "",
              proof["frame_digest"] | "", DeviceTrust::installation(), sent.publishedDigest);
          }, [&](const InflightFrame& sent) {
            const bool retryable = message["retryable"].is<bool>() ? message["retryable"].as<bool>() : true;
            buffer.handleRejected(sent.item, millis(), retryable);
            static DiagnosticInterval<ARDUHAL_LOG_LEVEL_WARN> rejectedLog;
            if (rejectedLog.ready()) {
              ESP_LOGW(MQTT_TAG, "Backend rejected frame; reason=%s retryable=%u type=%u",
                       message["reason"] | "UNKNOWN", static_cast<unsigned>(retryable),
                       static_cast<unsigned>(sent.item.type));
            }
          });
        if (!matched) {
          static DiagnosticInterval<ARDUHAL_LOG_LEVEL_WARN> rejectMismatchLog;
          if (rejectMismatchLog.ready()) ESP_LOGW(MQTT_TAG, "Rejection notice did not match the inflight event");
        }
        continue;
      }
      const bool matched = inflight.accept(message.as<JsonVariantConst>(),
        [](JsonVariantConst proof, const InflightFrame& sent) {
          if (sent.item.type == MSG_COMMAND_RESULT) {
            StaticJsonDocument<3072> eventJson;
            if (!inspectWirePacket(sent.item.rawJson, eventJson)) return false;
            return InflightReceipts::commandResultMatches(proof["status"] | "", proof["command_id"] | "",
              proof["received_state"] | "", eventJson["payload"]["command_id"] | "",
              eventJson["payload"]["state"] | "");
          }
          return matchesBackendPersistenceReceipt(proof, sent.item.rawJson);
        }, [&](const InflightFrame& sent) {
          // Preserve the nested signed_body/MAC verbatim. Re-serializing the
          // wrapper does not re-sign or alter the origin's signed UTF-8 bytes.
          if (sent.item.isPriority && message["persistence_receipt"].is<JsonObject>() && downlink) {
            String proof; serializeJson(message["persistence_receipt"], proof); downlink(proof);
          }
          if (message["control"].is<JsonObject>() && downlink) {
            String control; serializeJson(message["control"], control); downlink(control);
          }
          // False means priority cleanup was deferred with its file preserved;
          // it never revokes the verified remote persistence proof. Already
          // coalesced routine tokens complete without deleting their replacement.
          buffer.completePersisted(sent.item);
        });
      if (matched) {
        static DiagnosticInterval<ARDUHAL_LOG_LEVEL_DEBUG> receiptLog;
        if (receiptLog.ready()) ESP_LOGD(MQTT_TAG, "Matching persistence receipt verified");
      } else {
        static DiagnosticInterval<ARDUHAL_LOG_LEVEL_WARN> mismatchLog;
        if (mismatchLog.ready()) ESP_LOGW(MQTT_TAG, "Persistence receipt did not match the inflight event");
      }
    } else if (String(incomingMessage.topic).endsWith("/commands")) {
      const char* cmdId = message["command_id"] | "";
      const char* targetNodeId = message["node_id"] | "";
      const size_t targetLen = strlen(targetNodeId);
      if (!message["signed_body"].is<const char*>() || !message["mac"].is<const char*>()
          || !message["command_id"].is<const char*>() || strlen(cmdId) != 36
          || !message["node_id"].is<const char*>() || targetLen == 0 || targetLen > 32) continue;
      StaticJsonDocument<1024> receipt;
      const uint32_t sequence = nodeConfigManager.nextSequence();
      if (!sequence) continue;
      receipt["ver"] = 1; receipt["type"] = "COMMAND_RESULT"; receipt["seq"] = sequence;
      receipt["installation_id"] = DeviceTrust::installation();
      receipt["sender"] = nodeConfigManager.getDeviceId(); receipt["role"] = "GATEWAY";
      receipt["zone"] = "UNASSIGNED"; receipt["uptime"] = millis();
      JsonObject payload = receipt["payload"].to<JsonObject>();
      payload["installation_id"] = DeviceTrust::installation();
      payload["kind"] = "GATEWAY_RECEIPT";
      payload["command_id"] = cmdId;
      payload["node_id"] = targetNodeId;
      payload["state"] = "GATEWAY_RECEIVED";
      String raw; serializeJson(receipt, raw);
      if (!buffer.push(raw, MSG_COMMAND_RESULT, true)) continue;
      if (downlink) downlink(String(incomingMessage.body));
    }
  }
  if (!connected) return;
  const uint32_t now = millis();
  inflight.yield(now, [&](const InflightFrame& sent) {
    buffer.deferTimeout(sent.item, now);
    static DiagnosticInterval<ARDUHAL_LOG_LEVEL_WARN> timeoutLog;
    if (timeoutLog.ready()) {
      ESP_LOGW(MQTT_TAG, "Deferred unacknowledged frame after timeout; type=%u",
               static_cast<unsigned>(sent.item.type));
    }
  });
  if (!inflight.current()) {
    BufferedItem item;
    if (!buffer.peekReady(item, now)) return;
    InflightFrame frame;
    frame.item = std::move(item);
    String topic, body;
    if (!buildMqttFrame(frame.item, topic, body)
        || !WireAuthentication::sha256(body.c_str(), body.length(), frame.publishedDigest)) {
      buffer.handleRejected(frame.item, now, false);
      return;
    }
    inflight.start(std::move(frame));
  }
  if (!inflight.ready(now)) return;
  String topic, body;
  if (!buildMqttFrame(inflight.current()->item, topic, body)) {
    const BufferedItem invalid = inflight.current()->item;
    inflight.reset();
    buffer.handleRejected(invalid, now, false);
    return;
  }
  const int messageId = esp_mqtt_client_enqueue(client, topic.c_str(), body.c_str(), body.length(), 1, 0, true);
  inflight.attempted(now);
  if (messageId >= 0) {
    static DiagnosticInterval<ARDUHAL_LOG_LEVEL_DEBUG> publishLog;
    if (publishLog.ready()) ESP_LOGD(MQTT_TAG, "MQTT client queued publication; bytes=%zu", body.length());
  } else {
    static DiagnosticInterval<ARDUHAL_LOG_LEVEL_WARN> publishFailureLog;
    if (publishFailureLog.ready()) ESP_LOGW(MQTT_TAG, "MQTT client rejected publication; result=%d", messageId);
  }
  // Only a matching application receipt removes an event from the persistent buffer.
}
