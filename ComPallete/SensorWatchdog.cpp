#include "SensorWatchdog.h"
#include <sdkconfig.h>

bool SensorWatchdog::configure() {
  esp_task_wdt_config_t config{};
#if defined(CONFIG_ESP_TASK_WDT_TIMEOUT_S)
  config.timeout_ms = CONFIG_ESP_TASK_WDT_TIMEOUT_S * 1000;
#else
  config.timeout_ms = 5000;
#endif
#if CONFIG_ESP_TASK_WDT_CHECK_IDLE_TASK_CPU0
  config.idle_core_mask |= 1;
#endif
#if CONFIG_ESP_TASK_WDT_CHECK_IDLE_TASK_CPU1
  config.idle_core_mask |= 2;
#endif
  config.trigger_panic = true;
  error_ = esp_task_wdt_init(&config);
  if (error_ == ESP_ERR_INVALID_STATE) error_ = esp_task_wdt_reconfigure(&config);
  configured_ = error_ == ESP_OK;
  return configured_;
}

bool SensorWatchdog::attachCurrentTask() {
  if (!configured_) return false;
  error_ = esp_task_wdt_add(nullptr);
  registered_ = error_ == ESP_OK;
  return registered_;
}

bool SensorWatchdog::cycleComplete() {
  if (!registered_) return false;
  error_ = esp_task_wdt_reset();
  return error_ == ESP_OK;
}
