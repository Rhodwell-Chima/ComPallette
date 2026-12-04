#pragma once
#include <Preferences.h>
#include <stdint.h>

// Application-task-only NVS record. This stores local latch state and references,
// not an event delivery queue. Priority payload retention is a separate boundary.
class LocalAlarmStore {
 public:
  bool begin();
  bool save(uint8_t mask, uint32_t sosSequence, uint32_t fallSequence);
  uint8_t mask() const { return mask_; }
  uint32_t sosSequence() const { return sos_; }
  uint32_t fallSequence() const { return fall_; }
 private:
  Preferences prefs_;
  bool available_ = false;
  uint8_t mask_ = 0;
  uint32_t sos_ = 0, fall_ = 0;
};
extern LocalAlarmStore localAlarmStore;
