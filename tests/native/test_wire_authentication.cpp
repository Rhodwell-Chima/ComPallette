#include "../../ComPallete/WireAuthentication.h"
#include <mbedtls/md.h>
#include <cassert>
#include <cstring>
#include <string>
#include <cstdio>
#include <fstream>
#include <iterator>

int main(int argc, char** argv) {
  assert(argc == 4);
  std::ifstream input(argv[1], std::ios::binary);
  assert(input.good());
  const std::string encoded{std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
  uint8_t key[32];
  for (unsigned i = 0; i < 32; ++i) key[i] = uint8_t(i);
  const char* body = encoded.c_str();
  const char* expected = argv[2];
  char mac[65] = {};
  assert(WireAuthentication::mac(key, body, strlen(body), mac));
  assert(!strcmp(mac, expected));
  assert(WireAuthentication::verify(key, body, strlen(body), expected));
  char digest[65] = {};
  assert(WireAuthentication::sha256(body, strlen(body), digest));
  assert(!strcmp(digest, argv[3]));
  assert(!WireAuthentication::sha256(body, 2049, digest));
  std::string changed = body; changed[changed.find("SOS")] = 'X';
  assert(!WireAuthentication::verify(key, changed.data(), changed.size(), expected));
  key[0] ^= 1;
  assert(!WireAuthentication::verify(key, body, strlen(body), expected));
  key[0] ^= 1;
  assert(!WireAuthentication::verify(key, body, strlen(body), "invalid"));
  assert(!WireAuthentication::mac(key, body, 2049, mac));
  std::string numeric = body;
  numeric.replace(numeric.find("1.00"), 4, "1");
  assert(!WireAuthentication::verify(key, numeric.data(), numeric.size(), expected));
  hostMacFailure = true;
  assert(!WireAuthentication::mac(key, body, strlen(body), mac));
  puts("Production exact-UTF8 HMAC known-answer, tamper, key, numeric bytes and failure tests passed");
}
