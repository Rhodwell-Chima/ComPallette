#include "UsbSetup.h"
#include "DeviceTrust.h"
#include "NodeConfigManager.h"
#include <ArduinoJson.h>
#include <WiFi.h>

namespace {
void reply(const char* status) {
  Serial.printf("SETUP1 {\"status\":\"%s\"}\n", status);
}

template <size_t Capacity>
bool copyField(JsonVariantConst field, char (&target)[Capacity], size_t minimum = 1) {
  if (!field.is<const char*>()) return false;
  const JsonString value = field.as<JsonString>();
  if (value.size() < minimum || value.size() >= Capacity || strlen(value.c_str()) != value.size()) return false;
  for (size_t i = 0; i < value.size(); ++i) {
    if (static_cast<unsigned char>(value.c_str()[i]) < 32) return false;
  }
  strlcpy(target, value.c_str(), Capacity);
  return true;
}

bool sameNetwork(const NodeConfig& current, const NodeConfig& requested) {
  if (current.role != requested.role || current.mesh_channel != requested.mesh_channel
      || strcmp(current.mesh_prefix, requested.mesh_prefix)
      || strcmp(current.mesh_password, requested.mesh_password)) return false;
  return current.role != ROLE_GATEWAY || (!strcmp(current.device_id, requested.device_id)
    && !strcmp(current.zone_id, requested.zone_id) && !strcmp(current.uplink_ssid, requested.uplink_ssid)
    && !strcmp(current.backend_url, requested.backend_url));
}
}

void printUsbSetupStatus() {
  Serial.printf("SETUP1 {\"status\":\"ok\",\"ca_version\":1,\"hardware\":\"%s\",\"mesh\":%s,\"enrolled\":%s,"
    "\"installation\":\"%s\",\"nonce\":\"%s\"}\n", nodeConfigManager.getChipId(),
    nodeConfigManager.meshConfigured() ? "true" : "false", DeviceTrust::ready() ? "true" : "false",
    DeviceTrust::ready() ? DeviceTrust::installation() : "", DeviceTrust::ready() ? DeviceTrust::bootNonce() : "");
}

bool configureUsbSetup(const char* payload) {
  StaticJsonDocument<1536> request;
  if (deserializeJson(request, payload) || request["version"].as<int>() != 1) {
    reply("invalid_request");
    return false;
  }
  if (!DeviceTrust::ready() || request["hardware"] != nodeConfigManager.getChipId()
      || request["installation"] != DeviceTrust::installation()) {
    reply("identity_mismatch");
    return false;
  }

  const NodeConfig current = nodeConfigManager.get();
  NodeConfig config = current;
  const int role = request["role"] | -1;
  const int channel = request["channel"] | -1;
  if (role < ROLE_WEARABLE || role > ROLE_GATEWAY || channel < 1 || channel > 13
      || !copyField(request["mesh_ssid"], config.mesh_prefix)
      || !copyField(request["mesh_password"], config.mesh_password, 8)) {
    reply("invalid_network");
    return false;
  }
  config.role = static_cast<NodeRole>(role);
  config.mesh_channel = channel;
  if (config.role == ROLE_GATEWAY && (!copyField(request["device_id"], config.device_id)
      || strlen(config.device_id) != strspn(config.device_id, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")
      || !copyField(request["zone"], config.zone_id) || !copyField(request["ssid"], config.uplink_ssid)
      || !copyField(request["password"], config.uplink_password, 8)
      || !copyField(request["broker"], config.backend_url) || strncmp(config.backend_url, "mqtts://", 8))) {
    reply("invalid_gateway");
    return false;
  }

  if (current.mesh_configured || current.is_provisioned) {
    if (!sameNetwork(current, config)) {
      reply("already_configured");
      return false;
    }
    if (current.role != ROLE_GATEWAY || !strcmp(current.uplink_password, config.uplink_password)) {
      reply("unchanged");
      return false;
    }
    if (!(request["retry_wifi"] | false) || WiFi.status() == WL_CONNECTED) {
      reply("already_configured");
      return false;
    }
  }
  config.mesh_configured = true;
  config.is_provisioned = config.role == ROLE_GATEWAY;
  if (!nodeConfigManager.save(config)) {
    reply("save_failed");
    return false;
  }
  reply("saved");
  return true;
}
