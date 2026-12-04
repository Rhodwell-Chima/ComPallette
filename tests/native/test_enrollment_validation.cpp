#include "../../ComPallete/EnrollmentValidation.h"
#include <cassert>
#include <string>
#include <cstdio>
int main() {
  uint8_t output[32];
  memset(output, 0x55, sizeof(output));
  const auto key = std::string(64, 'a');
  assert(!Enrollment::decodeKey(nullptr, output));
  assert(!Enrollment::decodeKey((key + "a").c_str(), output));
  assert(!Enrollment::decodeKey(std::string(63, 'a').c_str(), output));
  assert(!Enrollment::decodeKey((std::string(63, 'a') + "g").c_str(), output));
  for (auto byte : output) assert(byte == 0x55); // Invalid input cannot leave a partial key.
  assert(Enrollment::decodeKey(key.c_str(), output));
  for (auto byte : output) assert(byte == 0xaa);
  assert(Enrollment::decodeKey(std::string(64, 'B').c_str(), output));
  assert(Enrollment::installation("11111111-1111-4111-8111-111111111111"));
  assert(!Enrollment::installation("11111111_1111-4111-8111-111111111111"));
  assert(!Enrollment::installation("zzzzzzzz-1111-4111-8111-111111111111"));
  assert(!Enrollment::gatewayCredential(""));
  assert(Enrollment::gatewayCredential(std::string(32, 'a').c_str()));
  assert(Enrollment::gatewayCredential(std::string(63, 'b').c_str()));
  assert(!Enrollment::gatewayCredential(std::string(64, 'b').c_str()));
  assert(!Enrollment::gatewayCredential((std::string(31, 'b') + " ").c_str()));
  puts("Enrollment validation: key, installation and credential boundaries PASS");
}
