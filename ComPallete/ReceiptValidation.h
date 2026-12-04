#pragma once
#include <stdint.h>
#include <string.h>

namespace Receipts {
struct Identity {
  const char *installation, *hardware, *sender, *eventType, *digest;
  uint32_t sequence;
};
inline bool digestValid(const char* digest) {
  if (!digest || strlen(digest) != 64) return false;
  for (unsigned i = 0; i < 64; ++i) {
    if (!((digest[i] >= '0' && digest[i] <= '9') || (digest[i] >= 'a' && digest[i] <= 'f'))) return false;
  }
  return true;
}
inline bool matches(const Identity& expected, const Identity& actual) {
  return expected.installation && actual.installation && expected.hardware && actual.hardware
    && expected.sender && actual.sender && expected.eventType && actual.eventType
    && expected.sequence > 0 && expected.sequence <= INT32_MAX && expected.sequence == actual.sequence
    && digestValid(expected.digest) && digestValid(actual.digest)
    && !strcmp(expected.installation, actual.installation) && !strcmp(expected.hardware, actual.hardware)
    && !strcmp(expected.sender, actual.sender) && !strcmp(expected.eventType, actual.eventType)
    && !strcmp(expected.digest, actual.digest);
}
}
