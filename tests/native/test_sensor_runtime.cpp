// Executes the production SensorRuntime.cpp with deterministic RTOS/HAL ports.
// This tests ownership/scheduling, not real I2C timing or preemption.
#include "../../ComPallete/SensorRuntime.h"
#include <assert.h>
#include <stdio.h>
#include "../../ComPallete/DeviceTrust.h"

static Observation::TrustedClock testClock;
Observation::Capture DeviceTrust::captureEventNow() {
  return Observation::capture(testClock, g_mock_millis);
}

uint32_t g_mock_millis = 0;
static unsigned motionSamples = 0, environmentalSteps = 0;
static bool overflowScenario = false, stallScenario = false, blockedScenario = false;
SensorHAL sensorHAL;
SensorHAL::SensorHAL() : _fallDetector(0.5f, 2.6f, 1500), _sosPressedEvent(false) {}
bool SensorHAL::updateEmergencyInputs(uint32_t now) {
  if (now == 100 || overflowScenario) { _alarms.raise(Safety::Sos); _sosPressedEvent = true; }
  return _sosPressedEvent;
}
bool SensorHAL::checkPanicButton() { const bool value = _sosPressedEvent; _sosPressedEvent = false; return value; }
uint8_t SensorHAL::checkAlarmAcknowledge(uint32_t) { return 0; }
void SensorHAL::raiseAlarm(Safety::Alarm alarm) { _alarms.raise(alarm); }
void SensorHAL::refreshAlarmIndication() {}
void SensorHAL::setAlarmIndication(bool, AlertSeverity) {}
void SensorHAL::sampleMotion(uint32_t now, SensorReadings& r, bool valid) {
  ++motionSamples;
  const float acceleration = now == 200 ? 0.2f : now == 300 ? 3.0f : 1.0f;
  if (_fallDetector.update(now, acceleration, valid)) _alarms.raise(Safety::Fall);
  r.accel_magnitude = acceleration;
  r.active_alarms = _alarms.active(); r.sensor_ok = valid;
}
bool SensorHAL::readEnvironmentStep(uint8_t phase, SensorReadings& r) {
  assert(phase < 3); ++environmentalSteps;
  if (blockedScenario) throw HostRtos::Stop{};
  r.temp_c = 22.0f;
  if (stallScenario && environmentalSteps == 2) g_mock_millis += 100;
  return true;
}

int main() {
  assert(sensorRuntime.begin(25, 50));
  // Simulate an Arduino/network owner that does not run for ten seconds.
  try { HostRtos::entry(HostRtos::argument); } catch (const HostRtos::Stop&) {}
  assert(motionSamples == 500);
  assert(HostWatchdog::feeds == motionSamples); // Feed only after each completed cycle.
  assert(sensorRuntime.status().watchdogRegistered && sensorRuntime.status().watchdogError == 0);
  assert(environmentalSteps == 6); // Three bounded phases per five-second cycle.
  auto health = sensorRuntime.status();
  assert(health.maxSampleGapMs == 20 && health.missedDeadlines == 0 && health.eventOverflows == 0);
  LocalSafetyEvent event;
  testClock = {1700000000000LL, g_mock_millis, true};
  assert(DeviceTrust::captureEventNow().quality == Observation::ClockQuality::SignedSync);
  assert(sensorRuntime.nextEvent(event) && event.kind == LocalSafetyKind::Sos);
  assert(event.observedMs == 100);
  assert(event.capture.frozen && event.capture.uptimeMs == 100);
  assert(event.capture.quality == Observation::ClockQuality::Unsynchronized);
  assert(sensorRuntime.nextEvent(event) && event.kind == LocalSafetyKind::Fall);
  assert(event.observedMs == 1800);
  assert(!sensorRuntime.nextEvent(event));
  assert(sensorRuntime.snapshot().temp_c == 22.0f);

  overflowScenario = true;
  g_mock_millis = 0; HostRtos::stopAt = 1000;
  try { HostRtos::entry(HostRtos::argument); } catch (const HostRtos::Stop&) {}
  assert(sensorRuntime.status().eventOverflows > 0);
  while (sensorRuntime.nextEvent(event)) {}

  overflowScenario = false; stallScenario = true;
  g_mock_millis = 0; environmentalSteps = 0;
  try { HostRtos::entry(HostRtos::argument); } catch (const HostRtos::Stop&) {}
  assert(sensorRuntime.status().maxSampleGapMs > 40);
  assert(sensorRuntime.status().missedDeadlines > 0);
  blockedScenario = true;
  const unsigned feeds = HostWatchdog::feeds;
  g_mock_millis = 0;
  try { HostRtos::entry(HostRtos::argument); } catch (const HostRtos::Stop&) {}
  assert(HostWatchdog::feeds == feeds); // Blocked acquisition cannot feed the watchdog.
  puts("Production sensor runtime scheduling, backlog, overflow and stall tests passed");
}
