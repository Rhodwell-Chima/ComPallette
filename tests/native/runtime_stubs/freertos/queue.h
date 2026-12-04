#pragma once
#include "FreeRTOS.h"
struct HostQueue { size_t capacity, itemSize; std::deque<std::vector<unsigned char>> items; };
using QueueHandle_t = HostQueue*;
inline QueueHandle_t xQueueCreate(size_t capacity, size_t itemSize) { return new HostQueue{capacity, itemSize, {}}; }
inline BaseType_t xQueueSend(QueueHandle_t q, const void* item, TickType_t) {
  if (q->items.size() == q->capacity) return pdFALSE;
  q->items.emplace_back(q->itemSize);
  std::memcpy(q->items.back().data(), item, q->itemSize); return pdTRUE;
}
inline BaseType_t xQueueReceive(QueueHandle_t q, void* item, TickType_t) {
  if (q->items.empty()) return pdFALSE;
  std::memcpy(item, q->items.front().data(), q->itemSize); q->items.pop_front(); return pdTRUE;
}
inline void vQueueDelete(QueueHandle_t q) { delete q; }
