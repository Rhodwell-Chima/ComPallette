#pragma once
#include "FreeRTOS.h"
using TaskHandle_t = void*;
inline TickType_t xTaskGetTickCount() { return g_mock_millis; }
inline BaseType_t xTaskCreate(void (*entry)(void*), const char*, unsigned, void* arg, unsigned, TaskHandle_t* handle) {
  HostRtos::entry = entry; HostRtos::argument = arg; *handle = arg; return pdPASS;
}
inline void vTaskDelayUntil(TickType_t* wake, TickType_t period) {
  *wake += period;
  if (g_mock_millis < *wake) g_mock_millis = *wake;
  if (g_mock_millis >= HostRtos::stopAt) throw HostRtos::Stop{};
}
inline unsigned uxTaskGetStackHighWaterMark(void*) { return 4096; }
