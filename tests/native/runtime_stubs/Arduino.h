#pragma once
#include "../Arduino.h"
#include <string>
#include <algorithm>
using String = std::string;
constexpr int LOW = 0, HIGH = 1, INPUT = 0, OUTPUT = 1, INPUT_PULLUP = 2, ADC_11db = 3;
inline int hostPins[64] = {};
inline void pinMode(int, int) {}
inline void digitalWrite(int pin, int value) { hostPins[pin] = value; }
inline int digitalRead(int pin) { return hostPins[pin]; }
inline void analogReadResolution(int) {}
inline void analogSetPinAttenuation(int, int) {}
inline int analogRead(int) { return 0; }
inline void delay(unsigned ms) { g_mock_millis += ms; }
inline void delayMicroseconds(unsigned) {}
inline long random(long lower, long) { return lower; }
template<class T> T constrain(T value, T lower, T upper) { return std::max(lower, std::min(value, upper)); }
