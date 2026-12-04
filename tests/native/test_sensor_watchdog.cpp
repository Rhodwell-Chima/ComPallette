#include "../../ComPallete/SensorWatchdog.h"
#include <cassert>
#include <cstdio>

int main() {
  SensorWatchdog watchdog;
  assert(!watchdog.cycleComplete() && HostWatchdog::feeds == 0);
  assert(watchdog.configure() && HostWatchdog::configurations == 1);
  assert(HostWatchdog::configuration.timeout_ms == 5000);
  assert(HostWatchdog::configuration.idle_core_mask == 1 && HostWatchdog::configuration.trigger_panic);
  assert(watchdog.attachCurrentTask() && watchdog.registered());
  assert(watchdog.cycleComplete() && HostWatchdog::feeds == 1);
  HostWatchdog::feedResult = ESP_FAIL;
  assert(!watchdog.cycleComplete() && watchdog.error() == ESP_FAIL);
  HostWatchdog::reconfigureResult = ESP_FAIL;
  SensorWatchdog badConfiguration;
  assert(!badConfiguration.configure() && !badConfiguration.attachCurrentTask());
  HostWatchdog::initResult = ESP_OK;
  HostWatchdog::addResult = ESP_FAIL;
  SensorWatchdog failedSubscription;
  assert(failedSubscription.configure() && !failedSubscription.attachCurrentTask());
  const unsigned feeds = HostWatchdog::feeds;
  assert(!failedSubscription.cycleComplete() && HostWatchdog::feeds == feeds);
  puts("Production watchdog configuration, explicit task subscription and failure handling passed");
}
