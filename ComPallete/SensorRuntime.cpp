#include "SensorRuntime.h"
#include "DeviceTrust.h"

SensorRuntime sensorRuntime;

static SensorReadings unknownReadings() {
  SensorReadings result{};
  result.co_ppm = result.temp_c = result.humidity_pct = result.pressure_pa = NAN;
  result.gas_resistance_ohm = result.battery_v = result.battery_pct = NAN;
  result.accel_x = result.accel_y = result.accel_z = result.accel_magnitude = NAN;
  result.imu_temp_c = NAN;
  result.battery_gauge_type = 255;
  return result;
}

bool SensorRuntime::begin(float gasWarning, float gasCritical, bool motionExpected,
                          float warningReset, float criticalReset) {
  if (running()) return true;
  if (!gas_.configure(gasWarning, gasCritical, warningReset, criticalReset)) return false;
  sensorHAL.setMotionExpected(motionExpected);
  if (!watchdog_.configure()) ++localStatus_.watchdogFailures;
  published_ = unknownReadings();
  mutex_ = xSemaphoreCreateMutex();
  events_ = xQueueCreate(16, sizeof(LocalSafetyEvent));
  if (!mutex_ || !events_) {
    if (mutex_) { vSemaphoreDelete(mutex_); mutex_ = nullptr; }
    if (events_) { vQueueDelete(events_); events_ = nullptr; }
    return false;
  }
  if (xTaskCreate(entry, "CP_SENSORS", 8192, this, 2, &task_) != pdPASS) {
    task_ = nullptr;
    vSemaphoreDelete(mutex_); mutex_ = nullptr;
    vQueueDelete(events_); events_ = nullptr;
    return false;
  }
  return true;
}

SensorReadings SensorRuntime::snapshot() {
  SensorReadings result = unknownReadings();
  if (mutex_ && xSemaphoreTake(mutex_, pdMS_TO_TICKS(2)) == pdTRUE) {
    result = published_;
    xSemaphoreGive(mutex_);
  }
  return result;
}

SensorRuntimeStatus SensorRuntime::status() {
  SensorRuntimeStatus result{};
  if (mutex_ && xSemaphoreTake(mutex_, pdMS_TO_TICKS(2)) == pdTRUE) {
    result = publishedStatus_;
    xSemaphoreGive(mutex_);
  }
  return result;
}

bool SensorRuntime::nextEvent(LocalSafetyEvent& event) {
  return events_ && xQueueReceive(events_, &event, 0) == pdTRUE;
}

void SensorRuntime::notify(LocalSafetyKind kind, uint8_t cleared, float value, uint32_t now) {
  const LocalSafetyEvent event{kind, cleared, value, now, DeviceTrust::captureEventNow()};
  if (xQueueSend(events_, &event, 0) != pdTRUE) ++localStatus_.eventOverflows;
}

void SensorRuntime::entry(void* argument) { static_cast<SensorRuntime*>(argument)->run(); }

void SensorRuntime::run() {
  if (!watchdog_.attachCurrentTask()) ++localStatus_.watchdogFailures;
  TickType_t wake = xTaskGetTickCount();
  Safety::SamplingSchedule schedule;
  SensorReadings readings = unknownReadings();
  uint32_t environmentAt = millis();
  uint8_t phase = 0;
  uint8_t previousFaults = 0;
  while (true) {
    const uint32_t now = millis();
    const bool gap = schedule.observe(now);
    sensorHAL.updateEmergencyInputs(now);
    if (sensorHAL.checkPanicButton()) notify(LocalSafetyKind::Sos, 0, 1, now);
    const uint8_t cleared = sensorHAL.checkAlarmAcknowledge(now);
    if (cleared) notify(LocalSafetyKind::Acknowledge, cleared, 0, now);
    const uint8_t before = sensorHAL.getActiveAlarms();
    sensorHAL.sampleMotion(now, readings, !gap);
    if (!(before & Safety::Fall) && (readings.active_alarms & Safety::Fall)) {
      notify(LocalSafetyKind::Fall, 0, readings.accel_magnitude, now);
    }
    if (phase < 3) {
      const bool completed = sensorHAL.readEnvironmentStep(phase, readings);
      if (completed) ++phase;
      if (completed) {
        const uint8_t beforeGas = sensorHAL.getActiveAlarms();
        const uint8_t gas = gas_.update(readings.co_ppm, readings.mq_healthy);
        sensorHAL.setGasAlarms(gas);
        if ((gas & Safety::GasCritical) && !(beforeGas & Safety::GasCritical)) {
          notify(LocalSafetyKind::GasCritical, 0, readings.co_ppm, now);
        } else if ((gas & Safety::GasWarning) && !(beforeGas & Safety::GasWarning) && !(gas & Safety::GasCritical)) {
          notify(LocalSafetyKind::GasWarning, 0, readings.co_ppm, now);
        }
      }
    } else if (uint32_t(now - environmentAt) >= TELEMETRY_INTERVAL_MS) {
      phase = 0;
      environmentAt = now;
    }
    const uint8_t faults = sensorHAL.sensorFaultMask();
    readings.sensor_fault_mask = faults;
    if (faults & ~previousFaults) notify(LocalSafetyKind::SensorFault, faults, faults, now);
    previousFaults = faults;
    // Hardware indication is refreshed even when the application task is busy.
    sensorHAL.refreshAlarmIndication();
    localStatus_.persistenceDegraded = persistenceDegraded_.load();
    localStatus_.watchdogRegistered = watchdog_.registered();
    localStatus_.watchdogError = watchdog_.error();
    if (localStatus_.persistenceDegraded || localStatus_.eventOverflows || !watchdog_.registered() || watchdog_.error()) {
      readings.sensor_ok = false;
      if (sensorHAL.getAlarmSeverity() < 2) sensorHAL.setAlarmIndication(true, SEVERITY_WARNING);
    }
    localStatus_.maxSampleGapMs = schedule.maxGap();
    localStatus_.lateCycles = schedule.lateCycles();
    localStatus_.missedDeadlines = schedule.missedDeadlines();
    localStatus_.stackFreeBytes = uxTaskGetStackHighWaterMark(nullptr);
    if (gap || localStatus_.eventOverflows) readings.sensor_ok = false;
    if (xSemaphoreTake(mutex_, 0) == pdTRUE) {
      published_ = readings;
      publishedStatus_ = localStatus_;
      xSemaphoreGive(mutex_);
    } else {
      ++localStatus_.snapshotMisses;
    }
    // Every required acquisition/input/decision/publication step above returned.
    // A blocked step cannot reach this feed. A sensor fault is still a completed
    // cycle; it must not cause a watchdog reset loop that disables local SOS.
    if (!watchdog_.cycleComplete()) ++localStatus_.watchdogFailures;
    vTaskDelayUntil(&wake, pdMS_TO_TICKS(Safety::SamplingSchedule::PeriodMs));
  }
}
