#include "LittleFsPriorityStorage.h"
#include <LittleFS.h>
#include <esp_littlefs.h>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <dirent.h>
#include <limits>
#include <unistd.h>
namespace {
constexpr const char* PartitionLabel = "spiffs";
constexpr const char* MountPath = "/littlefs";
constexpr const char* PriorityDirectory = "/littlefs/priority";
std::string absolute(const std::string& path) { return std::string("/littlefs") + path; }
}
bool LittleFsPriorityStorage::begin() {
  // Never select/convert Feather's ffat partition or format after mount failure.
  available = LittleFS.begin(false, MountPath, 10, PartitionLabel);
  if (available && !LittleFS.exists("/priority")) available = LittleFS.mkdir("/priority");
  return available;
}
bool LittleFsPriorityStorage::spaceInfo(size_t& total, size_t& used) const {
  total = 0;
  used = std::numeric_limits<size_t>::max();
  size_t measuredTotal = 0, measuredUsed = 0;
  if (!available || esp_littlefs_info(PartitionLabel, &measuredTotal, &measuredUsed) != ESP_OK
      || measuredTotal == 0 || measuredUsed > measuredTotal) return false;
  total = measuredTotal;
  used = measuredUsed;
  return true;
}
size_t LittleFsPriorityStorage::totalBytes() const {
  size_t total, used;
  spaceInfo(total, used);
  return total;
}
size_t LittleFsPriorityStorage::usedBytes() const {
  size_t total, used;
  spaceInfo(total, used);
  return used;
}
bool LittleFsPriorityStorage::list(std::function<void(const std::string&)> visit) {
  if (!available) return false;
  DIR* directory = opendir(PriorityDirectory);
  if (!directory) return false;
  bool ok = true;
  while (true) {
    // A callback may change errno; only readdir's own errno distinguishes EOF.
    errno = 0;
    const struct dirent* child = readdir(directory);
    if (!child) { ok = errno == 0; break; }
    const size_t length = strnlen(child->d_name, sizeof(child->d_name));
    if (length == sizeof(child->d_name)) { ok = false; break; }
    const std::string name(child->d_name, length);
    if (name == "." || name == ".." || child->d_type == DT_DIR) continue;
    // Enumerate names without opening children. A bad child's read must not
    // truncate discovery of the remaining committed files.
    if (name.empty() || name.find('/') != std::string::npos
        || name.find('\\') != std::string::npos) { ok = false; break; }
    visit(std::string("/priority/") + name);
  }
  if (closedir(directory) != 0) ok = false;
  return ok;
}
bool LittleFsPriorityStorage::read(const std::string& path, std::string& data, size_t maximum) {
  data.clear();
  File file = LittleFS.open(path.c_str(), "r");
  if (!file || file.size() > maximum) { if (file) file.close(); return false; }
  const size_t length = file.size();
  data.resize(length);
  const bool ok = length == 0 || file.read(reinterpret_cast<uint8_t*>(&data[0]), length) == length;
  file.close(); return ok;
}
bool LittleFsPriorityStorage::write(const std::string& path, const std::string& data) {
  // File::flush/close hide failures. The same mounted VFS exposes checked
  // synchronization/close return values through stdio/POSIX instead.
  FILE* file = fopen(absolute(path).c_str(), "wb");
  if (!file) return false;
  bool ok = fwrite(data.data(), 1, data.size(), file) == data.size();
  if (fflush(file) != 0) ok = false;
  if (fsync(fileno(file)) != 0) ok = false;
  if (fclose(file) != 0) ok = false;
  return ok;
}
bool LittleFsPriorityStorage::rename(const std::string& from, const std::string& to) {
  return available && !LittleFS.exists(to.c_str()) && LittleFS.rename(from.c_str(), to.c_str());
}
bool LittleFsPriorityStorage::remove(const std::string& path) { return available && LittleFS.remove(path.c_str()); }
bool LittleFsPriorityStorage::exists(const std::string& path) { return available && LittleFS.exists(path.c_str()); }
