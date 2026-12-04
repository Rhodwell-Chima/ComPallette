#include "LocalAlarmStore.h"
#include "SafetyLogic.h"

LocalAlarmStore localAlarmStore;

namespace {
constexpr uint32_t Format = 0x43504101;
constexpr size_t Size = 20;
void write32(uint8_t* p, uint32_t value) {
  for (unsigned i = 0; i < 4; ++i) p[i] = uint8_t(value >> (8 * i));
}
uint32_t read32(const uint8_t* p) {
  uint32_t value = 0;
  for (unsigned i = 0; i < 4; ++i) value |= uint32_t(p[i]) << (8 * i);
  return value;
}
uint32_t checksum(const uint8_t* p) {
  uint32_t crc = 0xffffffff;
  for (unsigned i = 0; i < Size - 4; ++i) {
    crc ^= p[i];
    for (unsigned bit = 0; bit < 8; ++bit) crc = (crc >> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
  }
  return ~crc;
}
}

bool LocalAlarmStore::begin() {
  available_ = false;
  if (!prefs_.begin("cpalarms", false)) return false;
  if (!prefs_.isKey("state")) { available_ = true; return true; }
  uint8_t record[Size] = {};
  if (prefs_.getBytesLength("state") != Size || prefs_.getBytes("state", record, Size) != Size
      || read32(record) != Format || read32(record + 16) != checksum(record)) return false;
  const uint32_t mask = read32(record + 4), sos = read32(record + 8), fall = read32(record + 12);
  if ((mask & ~(Safety::Sos | Safety::Fall)) || sos > INT32_MAX || fall > INT32_MAX) return false;
  mask_ = uint8_t(mask); sos_ = sos; fall_ = fall;
  available_ = true;
  return true;
}

bool LocalAlarmStore::save(uint8_t mask, uint32_t sosSequence, uint32_t fallSequence) {
  if (!available_ || (mask & ~(Safety::Sos | Safety::Fall))
      || sosSequence > INT32_MAX || fallSequence > INT32_MAX) return false;
  if (mask == mask_ && sosSequence == sos_ && fallSequence == fall_) return true;
  uint8_t record[Size] = {};
  write32(record, Format); write32(record + 4, mask);
  write32(record + 8, sosSequence); write32(record + 12, fallSequence);
  write32(record + 16, checksum(record));
  if (prefs_.putBytes("state", record, Size) != Size) return false;
  mask_ = mask; sos_ = sosSequence; fall_ = fallSequence;
  return true;
}
