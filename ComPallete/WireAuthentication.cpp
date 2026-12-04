#include "WireAuthentication.h"
#include <mbedtls/md.h>
#include <string.h>
namespace {
int hex(char c) {
  return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10
       : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
}
void encodeHex(const uint8_t bytes[32], char output[65]) {
  static const char digits[] = "0123456789abcdef";
  for (size_t i = 0; i < 32; ++i) { output[2 * i] = digits[bytes[i] >> 4]; output[2 * i + 1] = digits[bytes[i] & 15]; }
  output[64] = 0;
}
}
bool WireAuthentication::mac(const uint8_t key[32], const char* body, size_t length, char output[65]) {
  if (!key || !body || !output || length > 2048) return false;
  uint8_t bytes[32];
  const auto* algorithm = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
  if (!algorithm || mbedtls_md_hmac(algorithm, key, 32, reinterpret_cast<const uint8_t*>(body), length, bytes)) return false;
  encodeHex(bytes, output);
  return true;
}
bool WireAuthentication::verify(const uint8_t key[32], const char* body, size_t length, const char* supplied) {
  if (!supplied || strlen(supplied) != 64) return false;
  char expected[65];
  if (!mac(key, body, length, expected)) return false;
  unsigned difference = 0;
  for (unsigned i = 0; i < 64; ++i) {
    const int value = hex(supplied[i]);
    difference |= unsigned(value < 0 ? 16 : value) ^ unsigned(hex(expected[i]));
  }
  return difference == 0;
}
bool WireAuthentication::sha256(const char* body, size_t length, char output[65]) {
  if (!body || !output || length > 2048) return false;
  return storageSha256(body, length, output);
}
bool WireAuthentication::storageSha256(const char* body, size_t length, char output[65]) {
  if (!body || !output || length > 4096) return false;
  uint8_t bytes[32];
  const auto* algorithm = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
  if (!algorithm || mbedtls_md(algorithm, reinterpret_cast<const uint8_t*>(body), length, bytes)) return false;
  encodeHex(bytes, output);
  return true;
}
