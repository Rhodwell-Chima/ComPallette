#pragma once
#include <Arduino.h>
#include <map>
#include <string>

// Isolated from the byte-record stub used by the local-alarm tests.
namespace CommandNvs {
inline std::map<std::string, std::string> records;
inline unsigned writes = 0;
}
class Preferences {
 public:
  bool begin(const char* name, bool) { namespace_ = name; return true; }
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
