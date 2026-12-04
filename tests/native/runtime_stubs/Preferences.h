#pragma once
#include <string>
#include <vector>
#include <cstring>
#include <map>

namespace HostNvs {
inline bool unavailable = false, failWrite = false;
inline std::map<std::string, std::vector<unsigned char>> records;
}
class Preferences {
 public:
  bool begin(const char*, bool) { return !HostNvs::unavailable; }
  bool isKey(const char* key) { return HostNvs::records.count(key); }
  size_t getBytesLength(const char* key) { return HostNvs::records[key].size(); }
  size_t getBytes(const char* key, void* out, size_t size) {
    auto& record = HostNvs::records[key];
    if (record.size() != size) return 0;
    std::memcpy(out, record.data(), size); return size;
  }
  size_t putBytes(const char* key, const void* value, size_t size) {
    if (HostNvs::failWrite) return 0;
    const auto* bytes = static_cast<const unsigned char*>(value);
    HostNvs::records[key] = std::vector<unsigned char>(bytes, bytes + size); return size;
  }
};
