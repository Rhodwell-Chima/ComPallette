// Runs the real HAL motion and button paths against register/GPIO fixtures.
#include "../../ComPallete/SensorHAL.h"
#include <assert.h>
#include <stdio.h>

uint32_t g_mock_millis = 0;

static void acceleration(float gravity) {
  const int16_t raw = static_cast<int16_t>(gravity * 8192);
  Wire.motion = {0, 0, 0, 0, static_cast<uint8_t>(raw >> 8), static_cast<uint8_t>(raw), 0, 0};
}

int main() {
  hostPins[PIN_SOS_BUTTON] = HIGH;
  hostPins[PIN_ACK_BUTTON] = HIGH;
  assert(sensorHAL.begin());
  assert(Wire.timeoutMs == 5);
  SensorReadings readings{};
  for (uint32_t now = 0; now <= 2000; now += 20) {
    g_mock_millis = now;
    acceleration(now == 100 ? 0.2f : now == 200 ? 3.0f : 1.0f);
    sensorHAL.sampleMotion(now, readings);
  }
  assert(readings.fall_detected && readings.mpu_healthy);
  assert(hostPins[PIN_BUZZER] == HIGH);

  hostPins[PIN_ACK_BUTTON] = LOW;
  assert(sensorHAL.checkAlarmAcknowledge(2100) == 0);
  assert(sensorHAL.checkAlarmAcknowledge(4100) == Safety::Fall);
  assert(hostPins[PIN_BUZZER] == LOW);
  sensorHAL.sampleMotion(4120, readings);
  assert(!readings.fall_detected);

  acceleration(0.2f); sensorHAL.sampleMotion(4200, readings);
  acceleration(3.0f); sensorHAL.sampleMotion(4300, readings);
  Wire.shortRead = true; sensorHAL.sampleMotion(4320, readings);
  assert(!readings.mpu_healthy && !isfinite(readings.accel_magnitude));
  Wire.shortRead = false; acceleration(1.0f); sensorHAL.sampleMotion(6000, readings);
  assert(!readings.fall_detected); // Missing data cannot complete a fall.

  hostPins[PIN_SOS_BUTTON] = LOW;
  assert(!sensorHAL.updateEmergencyInputs(6100));
  assert(sensorHAL.updateEmergencyInputs(6140));
  assert(sensorHAL.checkPanicButton());
  assert(!sensorHAL.checkPanicButton());
  assert(hostPins[PIN_BUZZER] == HIGH);
  SensorReadings missing{};
  for (unsigned sample = 0; sample < 3; ++sample) {
    assert(sensorHAL.readEnvironmentStep(0, missing));
    assert(sensorHAL.readEnvironmentStep(1, missing));
    assert(sensorHAL.readEnvironmentStep(2, missing));
  }
  assert(!isfinite(missing.temp_c) && !isfinite(missing.battery_v));
  assert((sensorHAL.sensorFaultMask() & 6) == 6);
  sensorHAL.setMotionExpected(false);
  Wire.shortRead = true;
  for (unsigned i = 0; i < 5; ++i) sensorHAL.sampleMotion(7000 + i * 20, missing);
  assert(!(sensorHAL.sensorFaultMask() & 1)); // Optional infrastructure motion.
  sensorHAL.setMotionExpected(true);
  for (unsigned i = 0; i < 3; ++i) sensorHAL.sampleMotion(7200 + i * 20, missing);
  assert(sensorHAL.sensorFaultMask() & 1);
  Wire.shortRead = false;
  for (unsigned i = 0; i < 4; ++i) sensorHAL.sampleMotion(7400 + i * 20, missing);
  assert(sensorHAL.sensorFaultMask() & 1);
  sensorHAL.sampleMotion(7480, missing);
  assert(!(sensorHAL.sensorFaultMask() & 1));
  sensorHAL.restoreLocalAlarms(Safety::Sos | Safety::Fall);
  assert(hostPins[PIN_BUZZER] == HIGH);
  for (unsigned i = 0; i < 20; ++i) sensorHAL.sampleMotion(8000 + i * 20, missing);
  assert(missing.fall_detected && (missing.active_alarms & Safety::Sos));
  puts("Production HAL register, fall, missing-sample, SOS and acknowledgement tests passed");
}
