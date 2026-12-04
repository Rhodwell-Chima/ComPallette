#pragma once
#include <stdint.h>
#include <stddef.h>
namespace WireAuthentication {
bool mac(const uint8_t key[32], const char* body, size_t length, char output[65]);
bool verify(const uint8_t key[32], const char* body, size_t length, const char* supplied);
bool sha256(const char* body, size_t length, char output[65]);
// Storage records include bounded metadata in addition to a wire frame.
// This does not relax any operational frame or HMAC input limit.
bool storageSha256(const char* record, size_t length, char output[65]);
}
