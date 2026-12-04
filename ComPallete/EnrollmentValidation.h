#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>

namespace Enrollment {
inline int hex(char value) {
  if (value >= '0' && value <= '9') return value - '0';
  if (value >= 'a' && value <= 'f') return value - 'a' + 10;
  if (value >= 'A' && value <= 'F') return value - 'A' + 10;
  return -1;
}
inline bool decodeKey(const char* text, uint8_t (&output)[32]) {
  if (!text || strlen(text) != 64) return false;
  uint8_t decoded[32];
  for (size_t i = 0; i < 32; ++i) {
    const int high = hex(text[i * 2]), low = hex(text[i * 2 + 1]);
    if (high < 0 || low < 0) return false;
    decoded[i] = static_cast<uint8_t>((high << 4) | low);
  }
  memcpy(output, decoded, sizeof(decoded));
  return true;
}
inline bool installation(const char* text) {
  if (!text || strlen(text) != 36) return false;
  for (size_t i = 0; i < 36; ++i) {
    const bool separator = i == 8 || i == 13 || i == 18 || i == 23;
    if (separator ? text[i] != '-' : hex(text[i]) < 0) return false;
  }
  return true;
}
inline bool gatewayCredential(const char* text) {
  if (!text || strlen(text) < 32 || strlen(text) > 63) return false;
  for (; *text; ++text)
    if (!((*text >= 'A' && *text <= 'Z') || (*text >= 'a' && *text <= 'z') ||
          (*text >= '0' && *text <= '9') || *text == '_' || *text == '-')) return false;
  return true;
}
}
