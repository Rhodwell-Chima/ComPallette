#pragma once
#include <stdint.h>
#include <stddef.h>
#include <deque>
#include <vector>
#include <cstring>

using TickType_t = uint32_t;
using BaseType_t = int;
using UBaseType_t = unsigned;
constexpr int pdTRUE = 1, pdFALSE = 0, pdPASS = 1;
#define pdMS_TO_TICKS(ms) (ms)
extern uint32_t g_mock_millis;
namespace HostRtos {
inline void (*entry)(void*) = nullptr;
inline void* argument = nullptr;
inline uint32_t stopAt = 10000;
struct Stop {};
}
