#pragma once
// Host cryptographic port for production WireAuthentication.cpp. ESP32 builds
// use the installed mbedTLS implementation; this port uses native OpenSSL.
#include <openssl/hmac.h>
using mbedtls_md_info_t = EVP_MD;
constexpr int MBEDTLS_MD_SHA256 = 6;
inline bool hostMacFailure = false;
inline const mbedtls_md_info_t* mbedtls_md_info_from_type(int type) {
  return type == MBEDTLS_MD_SHA256 ? EVP_sha256() : nullptr;
}
inline int mbedtls_md_hmac(const mbedtls_md_info_t* algorithm, const unsigned char* key, size_t keySize,
                         const unsigned char* input, size_t length, unsigned char* output) {
  if (hostMacFailure) return -1;
  unsigned size = 0;
  return HMAC(algorithm, key, int(keySize), input, length, output, &size) && size == 32 ? 0 : -1;
}
inline int mbedtls_md(const mbedtls_md_info_t* algorithm, const unsigned char* input, size_t length, unsigned char* output) {
  if (hostMacFailure) return -1;
  unsigned size = 0;
  return EVP_Digest(input, length, output, &size, algorithm, nullptr) == 1 && size == 32 ? 0 : -1;
}
