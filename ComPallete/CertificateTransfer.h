#pragma once
#include "EnrollmentValidation.h"
#include <stdlib.h>

namespace Certificates {
constexpr size_t MaxPem = 4096;
constexpr size_t Chunk = 80;

// Only the two slots authorized by the manifest can receive data, once each.
struct Transfer {
  char expected[2][65]{};
  char pem[MaxPem + 1]{};
  int slot = -1;
  size_t used = 0;

  bool append(int index, const char* offset, const char* hex) {
    if (index < 0 || index > 1 || !expected[index][0] || (slot != -1 && slot != index)
        || !offset || !*offset || strlen(offset) > 4 || strspn(offset, "0123456789") != strlen(offset)
        || strtoul(offset, nullptr, 10) != used || !hex) return false;
    const size_t length = strlen(hex);
    if (!length || length % 2 || length > 2 * Chunk || used + length / 2 > MaxPem) return false;
    for (size_t i = 0; i < length; i += 2) {
      const int high = Enrollment::hex(hex[i]), low = Enrollment::hex(hex[i + 1]);
      if (high < 0 || low < 0) return false;
      const int byte = high * 16 + low;
      if (byte != '\n' && (byte < 32 || byte > 126)) return false;
      pem[used++] = char(byte);
    }
    pem[used] = 0;
    slot = index;
    return true;
  }

  void complete() {
    expected[slot][0] = 0;
    slot = -1;
    used = 0;
  }
};
}
