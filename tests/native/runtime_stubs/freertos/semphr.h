#pragma once
#include "FreeRTOS.h"
using SemaphoreHandle_t = bool*;
inline SemaphoreHandle_t xSemaphoreCreateMutex() { return new bool(false); }
inline BaseType_t xSemaphoreTake(SemaphoreHandle_t value, TickType_t) {
  if (*value) return pdFALSE;
  *value = true; return pdTRUE;
}
inline void xSemaphoreGive(SemaphoreHandle_t value) { *value = false; }
inline void vSemaphoreDelete(SemaphoreHandle_t value) { delete value; }
