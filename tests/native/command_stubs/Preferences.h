#pragma once
#include <Arduino.h>
#include <map>
#include <string>

// Isolated from the byte-record stub used by the local-alarm tests.
namespace CommandNvs {
inline std::map<std::string, std::string> records;
inline unsigned writes = 0;
inline bool clearFails = false;
}
class Preferences {
 public:
  bool begin(const char* name, bool) { namespace_ = name; return true; }
  bool isKey(const char* key) const { return CommandNvs::records.count(namespace_ + "/" + key); }
  bool remove(const char* key) { return CommandNvs::records.erase(namespace_ + "/" + key) == 1; }
  bool clear() {
    if (CommandNvs::clearFails) return false;
    for (auto it = CommandNvs::records.begin(); it != CommandNvs::records.end();) {
      if (it->first.find(namespace_ + "/") == 0) it = CommandNvs::records.erase(it);
      else ++it;
    }
    return true;
  }
  unsigned long getULong(const char* key, unsigned long fallback) const {
    return isKey(key) ? std::stoul(getString(key, "")) : fallback;
  }
  size_t putULong(const char* key, unsigned long value) { return putString(key, std::to_string(value)); }
  bool getBool(const char* key, bool fallback) const { return getULong(key, fallback) != 0; }
  size_t putBool(const char* key, bool value) { return putULong(key, value); }
  uint8_t getUChar(const char* key, uint8_t fallback) const { return uint8_t(getULong(key, fallback)); }
  float getFloat(const char* key, float fallback) const {
    return isKey(key) ? std::stof(getString(key, "")) : fallback;
  }
  String getString(const char* key, const char* fallback) const {
    const auto found = CommandNvs::records.find(namespace_ + "/" + key);
    return found == CommandNvs::records.end() ? fallback : found->second;
  }
  size_t putString(const char* key, const String& value) {
    ++CommandNvs::writes;
    CommandNvs::records[namespace_ + "/" + key] = value;
    return value.length();
  }
  void end() {}
 private:
  std::string namespace_;
};
