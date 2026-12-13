#pragma once
#include <stdint.h>
#include <string.h>

inline void esp_efuse_mac_get_default(uint8_t* mac) {
  const uint8_t fixture[] = {0, 0, 0, 0xAB, 0xCD, 0xEF};
  memcpy(mac, fixture, sizeof(fixture));
}
