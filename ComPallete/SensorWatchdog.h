#pragma once
#include <esp_task_wdt.h>

// Configure once from application startup. Attach/feed only from the actual
// sensor task. This class never creates a timer that can mask a stalled task.
class SensorWatchdog {
 public:
  bool configure();
  bool attachCurrentTask();
  bool cycleComplete();
  bool registered() const { return registered_; }
  esp_err_t error() const { return error_; }
 private:
  bool configured_ = false, registered_ = false;
  esp_err_t error_ = ESP_OK;
};
