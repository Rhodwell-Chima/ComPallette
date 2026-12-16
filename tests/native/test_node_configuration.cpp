// Exercise real configuration, assignment and sequence code across simulated boots.
#include "../../ComPallete/NodeConfigManager.h"
#include <cassert>
#include <cstdio>

uint32_t g_mock_millis = 0;

int main() {
  using CommandNvs::records;
  const std::string obsolete(43, 'a'), credential(43, 'b');
  records["compallette/api_key"] = obsolete;
  records["cpalarms/state"] = "alarm";
  NodeConfigManager node;
  assert(node.begin() && !*node.getBackendApiKey());
  assert(!strcmp(node.getChipId(), "ABCDEF") && node.nextSequence() == 1);
  assert(node.setAssignment("EARLIER", ROLE_WEARABLE, "UNASSIGNED", 25, 50));
  node.enterSetupMode();
  assert(!node.isProvisioned() && !records.count("compallette/assignment"));
  auto config = node.get();
  config.role = ROLE_GATEWAY;
  strcpy(config.device_id, "GW-TEST");
  const std::string maxSsid = "ComPallette-Gateway-24GHz-SSID32";
  assert(maxSsid.size() == 32);
  strlcpy(config.uplink_ssid, maxSsid.c_str(), sizeof(config.uplink_ssid));
  config.is_provisioned = true;
  assert(node.loadGatewayCredential(credential.c_str()) && node.save(config));
  auto& record = records.at("compallette/config_v2");
  assert(record.find("api_key") == std::string::npos && record.find(credential) == std::string::npos);

  // Older snapshots could also contain the API key. Neither copy is authoritative.
  record.insert(1, "\"api_key\":\"" + obsolete + "\",");
  NodeConfigManager rebooted;
  assert(rebooted.begin() && rebooted.isProvisioned() && rebooted.getRole() == ROLE_GATEWAY);
  assert(!strcmp(rebooted.getDeviceId(), "GW-TEST") && !*rebooted.getBackendApiKey());
  assert(!strcmp(rebooted.getUplinkSsid(), maxSsid.c_str()));
  assert(rebooted.loadGatewayCredential(credential.c_str()));
  assert(rebooted.nextSequence() == 257);
  CommandNvs::clearFails = true;
  const auto before = records;
  assert(!rebooted.clear() && records == before && rebooted.isProvisioned());
  CommandNvs::clearFails = false;
  assert(rebooted.clear() && !*rebooted.getBackendApiKey());
  assert(!records.count("compallette/config_v2") && !records.count("compallette/api_key"));
  assert(records.at("cpalarms/state") == "alarm" && records.at("compseq/seq_hi") == "512");

  NodeConfigManager reset;
  assert(reset.begin() && !reset.isProvisioned() && !reset.meshConfigured());
  assert(reset.nextSequence() == 513 && !*reset.getBackendApiKey());
  puts("NVS credential isolation, configuration reset and sequence continuity PASS");
}
