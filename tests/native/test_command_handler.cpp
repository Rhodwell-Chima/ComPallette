// Execute the production handler and safety state machines with real ArduinoJson.
// Trust verification, NVS, configuration persistence and ESP restart are host ports;
// this does not exercise DeviceTrust crypto/time transport, RTOS or physical I/O.
#include "../../ComPallete/CommandHandler.h"
#include "../../ComPallete/SafetyLogic.h"
#include <cassert>
#include <cstdio>

uint32_t g_mock_millis = 0;
static Observation::TrustedClock clockFixture;
static unsigned assignments = 0, signedResults = 0;
static constexpr int64_t epoch = 1700000000;
static constexpr const char* commandId = "00000000-0000-4000-8000-000000000001";
static constexpr const char* priorId = "00000000-0000-4000-8000-000000000002";

NodeConfigManager::NodeConfigManager()
    : _config{}, _sequenceNext(1), _sequenceReservedThrough(100), _sequenceReady(true) {
  _config.is_provisioned = true;
  strcpy(_config.device_id, "MINER-OLD");
  strcpy(_config.chip_id, "ABCDEF");
  strcpy(_config.zone_id, "UNASSIGNED");
  _config.role = ROLE_WEARABLE;
  _config.co_warning_ppm = 31;
  _config.co_critical_ppm = 62;
  _config.co_warning_reset_ppm = 21;
  _config.co_critical_reset_ppm = 52;
}
NodeConfigManager nodeConfigManager;
bool NodeConfigManager::setAssignment(const char* device, NodeRole role, const char* zone,
                                      float warning, float critical) {
  ++assignments;
  strcpy(_config.device_id, device);
  strcpy(_config.zone_id, zone);
  _config.role = role;
  _config.co_warning_ppm = warning;
  _config.co_critical_ppm = critical;
  return true;
}
uint32_t NodeConfigManager::nextSequence() { return _sequenceNext++; }

const char* DeviceTrust::installation() { return "00000000-0000-4000-8000-000000000003"; }
bool DeviceTrust::decode(JsonVariantConst frame, JsonDocument& command) {
  // Inject an already authenticated command at the trust boundary, not a policy result.
  return !deserializeJson(command, frame["signed_body"].as<String>());
}
bool DeviceTrust::applyTime(JsonVariantConst) { assert(false); return false; }
Observation::Capture DeviceTrust::captureEventNow() {
  return Observation::capture(clockFixture, g_mock_millis);
}
bool DeviceTrust::clockValid() {
  return captureEventNow().quality == Observation::ClockQuality::SignedSync;
}
int64_t DeviceTrust::nowSeconds() { return captureEventNow().capturedAtMs / 1000; }
bool DeviceTrust::sign(JsonDocument& body, JsonObject frame) {
  ++signedResults;
  String encoded;
  serializeJson(body, encoded);
  frame["signed_body"] = encoded;
  return true;
}

static String envelope(const char* kind, int64_t expires) {
  StaticJsonDocument<1536> body;
  body["kind"] = kind;
  body["command_id"] = commandId;
  body["hardware_id"] = "ABCDEF";
  body["node_id"] = String(kind) == "PROVISION" ? "ANCHOR-NEW" : "MINER-OLD";
  body["issued_at_ms"] = uint64_t(epoch) * 1000;
  body["expires_at"] = expires;
  body["payload"]["role"] = "ANCHOR";
  body["payload"]["zone"] = "ZONE-NEW";
  // A command must never gain control over local safety thresholds.
  body["payload"]["co_warning_ppm"] = 999;
  body["payload"]["co_critical_ppm"] = 999;
  String encoded;
  serializeJson(body, encoded);
  StaticJsonDocument<2048> frame;
  frame["signed_body"] = encoded;
  String message;
  serializeJson(frame, message);
  return message;
}

static void reset() {
  nodeConfigManager = NodeConfigManager();
  assignments = signedResults = hostRestarts = CommandNvs::writes = 0;
  CommandNvs::records.clear();
  clockFixture = {epoch * 1000, 0, true};
  g_mock_millis = 0;
}

static void invoke(const char* kind, int64_t expires, const char* expected) {
  unsigned replies = 0;
  assert(handlePlatformCommand(envelope(kind, expires), [&](const String& output) {
    ++replies;
    StaticJsonDocument<2048> result;
    StaticJsonDocument<768> signedBody;
    assert(!deserializeJson(result, output));
    assert(!deserializeJson(signedBody, result["payload"]["signed_body"].as<String>()));
    assert(result["type"] == "COMMAND_RESULT");
    assert(result["seq"].as<unsigned>() > 0);
    assert(result["payload"]["command_id"] == commandId);
    assert(result["payload"]["state"] == expected);
    assert(signedBody["command_id"] == commandId);
    assert(signedBody["state"] == expected);
  }));
  assert(replies == 1 && signedResults == 1);
}

static void refusalWithLocalSafety(const char* kind, unsigned scenario, bool journalExists) {
  reset();
  int64_t expires = epoch + 300;
  if (scenario == 0) clockFixture.epochMs = 0; // Enrolled, never synchronized.
  if (scenario == 1) g_mock_millis = Observation::TrustedClockLifetimeMs; // Exact expiry.
  if (scenario == 2) g_mock_millis = Observation::TrustedClockLifetimeMs + 1;
  if (scenario == 3) expires = epoch; // Command expires exactly now, clock still valid.
  if (scenario == 4) expires = epoch - 1;
  assert(DeviceTrust::clockValid() == (scenario >= 3));
  if (journalExists) {
    StaticJsonDocument<384> completed;
    completed["id"] = priorId;
    completed["issued"] = uint64_t(epoch - 1) * 1000;
    completed["installation_id"] = DeviceTrust::installation();
    String saved;
    serializeJson(completed, saved);
    CommandNvs::records["compcommands/completed"] = saved;
  }
  const auto journalBefore = CommandNvs::records;
  const NodeConfig before = nodeConfigManager.get();
  Safety::GasHysteresis gas;
  assert(gas.configure(before.co_warning_ppm, before.co_critical_ppm,
                       before.co_warning_reset_ppm, before.co_critical_reset_ppm));
  Safety::Alarms alarms;
  Safety::DebouncedButton sos;
  assert(!sos.update(10, true));
  assert(sos.update(50, true));
  alarms.raise(Safety::Sos);
  alarms.setGas(gas.update(63, true));
  const auto activeBefore = alarms.active();
  assert(alarms.acknowledge(50, true) == 0);

  invoke(kind, expires, "REJECTED");

  assert(assignments == 0 && hostRestarts == 0 && CommandNvs::writes == 0);
  assert(CommandNvs::records == journalBefore);
  assert(memcmp(&before, &nodeConfigManager.get(), sizeof(before)) == 0);
  assert(alarms.active() == activeBefore && alarms.severity() == 3);
  // New local events and a physical ACK remain usable after refusal. The ACK
  // clears only the old SOS; a newly raised fall and continuous gas survive.
  Safety::FallDetector fall(0.5f, 2.6f, 1500);
  assert(!fall.update(100, 0.2f));
  assert(!fall.update(200, 3.0f));
  assert(fall.update(1700, 1.0f));
  alarms.raise(Safety::Fall);
  assert(alarms.acknowledge(2050, true) == Safety::Sos);
  assert(alarms.active() == (Safety::Fall | Safety::GasWarning | Safety::GasCritical));
  assert(alarms.severity() == 3);
  alarms.acknowledge(2060, false);
  alarms.acknowledge(2070, true);
  assert(alarms.acknowledge(4070, true) == Safety::Fall);
  assert(alarms.severity() == 3); // ACK cannot silence continuing critical gas.
  alarms.setGas(gas.update(20, true));
  assert(alarms.active() == 0);
  printf("PASS %s scenario=%u journal=%s: rejected, unchanged, local safety usable\n",
         kind, scenario, journalExists ? "existing" : "empty");
}

int main() {
  for (const char* kind : {"PROVISION", "DIAGNOSTIC"}) {
    for (unsigned scenario = 0; scenario < 5; ++scenario)
      for (bool journalExists : {false, true})
        refusalWithLocalSafety(kind, scenario, journalExists);
    // Positive control: same command is executable immediately before clock expiry.
    reset();
    g_mock_millis = Observation::TrustedClockLifetimeMs - 1;
    assert(DeviceTrust::clockValid());
    invoke(kind, epoch + 300, "DEVICE_CONFIRMED");
    const bool provision = String(kind) == "PROVISION";
    assert(assignments == unsigned(provision) && hostRestarts == unsigned(provision));
    assert(CommandNvs::writes == 1);
    assert(nodeConfigManager.get().co_warning_ppm == 31);
    assert(nodeConfigManager.get().co_critical_ppm == 62);
    StaticJsonDocument<384> completed;
    assert(!deserializeJson(completed, CommandNvs::records.at("compcommands/completed")));
    assert(completed["id"] == commandId);
  }
  puts("Production CommandHandler: 20 clock/expiry refusals with local safety; 2 valid controls passed");
}
