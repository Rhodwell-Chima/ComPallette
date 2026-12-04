#pragma once
#include "SensorHAL.h"
#include "SamplingSchedule.h"
#include "SensorWatchdog.h"
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/semphr.h>
#include <freertos/task.h>
#include <atomic>

enum class LocalSafetyKind : uint8_t { Sos, Fall, Acknowledge, GasWarning, GasCritical, SensorFault };
struct LocalSafetyEvent {
  LocalSafetyKind kind;
  uint8_t cleared;
  float value;
  uint32_t observedMs;
  Observation::Capture capture;
};
struct SensorRuntimeStatus {
  uint32_t maxSampleGapMs = 0;
  uint32_t lateCycles = 0;
  uint32_t missedDeadlines = 0;
  uint32_t eventOverflows = 0;
  uint32_t snapshotMisses = 0;
  uint32_t stackFreeBytes = 0;
  bool persistenceDegraded = false;
  bool watchdogRegistered = false;
  int32_t watchdogError = 0;
  uint32_t watchdogFailures = 0;
};

// Only this task accesses the initialized HAL and runtime I2C bus. The Arduino
// task reads copies and drains notifications; it performs all persistence,
// serialization and networking. Nothing waits on a network from this task.
class SensorRuntime {
 public:
  bool begin(float gasWarning, float gasCritical, bool motionExpected = true,
             float warningReset = 20, float criticalReset = 45);
  void setPersistenceDegraded(bool degraded) { persistenceDegraded_.store(degraded); }
  SensorReadings snapshot();
  SensorRuntimeStatus status();
  bool nextEvent(LocalSafetyEvent& event);
  bool running() const { return task_ != nullptr; }
 private:
  static void entry(void* argument);
  void run();
  void notify(LocalSafetyKind kind, uint8_t cleared, float value, uint32_t now);
  TaskHandle_t task_ = nullptr;
  SemaphoreHandle_t mutex_ = nullptr;
  QueueHandle_t events_ = nullptr;
  SensorReadings published_{};
  SensorRuntimeStatus publishedStatus_{};
  SensorRuntimeStatus localStatus_{};
  Safety::GasHysteresis gas_;
  SensorWatchdog watchdog_;
  std::atomic<bool> persistenceDegraded_{false};
};
extern SensorRuntime sensorRuntime;
