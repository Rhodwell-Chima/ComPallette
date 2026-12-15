#include "UsbCertificates.h"
#include "CertificateTransfer.h"
#include "DeviceTrust.h"
#include "NodeConfigManager.h"
#include "TrustFiles.h"
#include "WireAuthentication.h"
#include <esp_littlefs.h>
#include <esp_system.h>
#include <mbedtls/x509_crt.h>
#include <memory>
#include <new>

namespace {
TrustFiles store("/littlefs");
char challenge[33]{};
uint32_t issued = 0;
std::unique_ptr<Certificates::Transfer> transfer;

void clearSession() {
  transfer.reset();
  challenge[0] = 0;
}

void fail(const char* reason) {
  clearSession();
  Serial.printf("CA1 {\"status\":\"%s\"}\n", reason);
}

void fingerprint(const char* path, char* buffer, char output[65]) {
  if (store.probe(path) == Enrollment::FileState::Absent) {
    strcpy(output, "missing");
  } else if (!store.read(path, buffer, Certificates::MaxPem + 1)
             || !WireAuthentication::storageSha256(buffer, strlen(buffer), output)) {
    strcpy(output, "unreadable");
  }
}

void status() {
  clearSession();
  std::unique_ptr<char[]> buffer(new (std::nothrow) char[Certificates::MaxPem + 1]);
  if (!buffer) return fail("memory");
  char mqtt[65], http[65], proof[65];
  fingerprint("/mqtt-ca.pem", buffer.get(), mqtt);
  fingerprint("/http-ca.pem", buffer.get(), http);
  uint8_t random[16];
  esp_fill_random(random, sizeof(random));
  for (size_t i = 0; i < sizeof(random); ++i) sprintf(challenge + i * 2, "%02x", random[i]);
  issued = millis();
  if (!DeviceTrust::certificateProof(challenge, mqtt, http, proof)) return fail("not_ready");
  Serial.printf("CA1 {\"status\":\"ok\",\"hardware\":\"%s\",\"site\":%d,\"challenge\":\"%s\","
                "\"mqtt\":\"%s\",\"http\":\"%s\",\"proof\":\"%s\"}\n",
                DeviceTrust::hardware(), DeviceTrust::site(), challenge, mqtt, http, proof);
}

bool validCA(const char* pem, size_t size) {
  if (strncmp(pem, "-----BEGIN CERTIFICATE-----\n", 28)) return false;
  const char* end = strstr(pem, "-----END CERTIFICATE-----\n");
  if (!end || end + 26 != pem + size) return false;
  mbedtls_x509_crt cert;
  mbedtls_x509_crt_init(&cert);
  bool valid = mbedtls_x509_crt_parse(&cert, reinterpret_cast<const unsigned char*>(pem), size + 1) == 0
               && !cert.next && mbedtls_x509_crt_get_ca_istrue(&cert) == 1;
  mbedtls_x509_crt_free(&cert);
  return valid;
}

void begin(char* args) {
  const char* mqtt = Enrollment::argument(args);
  const char* http = Enrollment::argument(args);
  const char* mac = Enrollment::argument(args);
  uint8_t decoded[32];
  if (!challenge[0] || transfer || !Enrollment::decodeKey(mqtt, decoded) || !Enrollment::decodeKey(http, decoded)
      || !mac || Enrollment::argument(args) || !DeviceTrust::authorizeCertificates(challenge, mqtt, http, mac))
    return fail("unauthorized");
  challenge[0] = 0;
  transfer.reset(new (std::nothrow) Certificates::Transfer);
  if (!transfer) return fail("memory");
  strcpy(transfer->expected[0], mqtt);
  strcpy(transfer->expected[1], http);
  Serial.println("CA1 {\"status\":\"started\"}");
}

void commit(int slot) {
  if (slot < 0 || slot != transfer->slot || !transfer->used) return fail("bad_sequence");
  char hash[65];
  if (!WireAuthentication::storageSha256(transfer->pem, transfer->used, hash)
      || strcmp(hash, transfer->expected[slot])) return fail("digest_mismatch");
  if (!validCA(transfer->pem, transfer->used)) return fail("invalid_ca");
  size_t total, used;
  // Preserve the priority queue reserve, including room for staging and metadata.
  if (esp_littlefs_info("spiffs", &total, &used) != ESP_OK || used > total || total - used < 131072 + 16384)
    return fail("low_space");
  if (!store.publishCertificate(slot == 0, transfer->pem, sizeof(transfer->pem), hash))
    return fail("storage_error");
  transfer->complete();
  Serial.printf("CA1 {\"status\":\"saved\",\"sha256\":\"%s\"}\n", hash);
}
}

void UsbCertificates::expire() {
  if ((challenge[0] || transfer) && uint32_t(millis() - issued) > 90000) clearSession();
}

void UsbCertificates::handle(char* line) {
  expire();
  if (!DeviceTrust::ready() || nodeConfigManager.getRole() != ROLE_GATEWAY
      || !esp_littlefs_mounted("spiffs")) return fail("not_ready");
  if (!strcmp(line, "ca-info-v1")) return status();
  const char* action = Enrollment::argument(line);
  if (!strcmp(action, "ca-begin-v1")) return begin(line);
  if (!transfer) return fail("expired");
  const char* name = Enrollment::argument(line);
  int slot = !name ? -1 : !strcmp(name, "mqtt") ? 0 : !strcmp(name, "http") ? 1 : -1;
  if (!strcmp(action, "ca-commit-v1") && !Enrollment::argument(line)) return commit(slot);
  if (strcmp(action, "ca-data-v1")) return fail("bad_request");
  const char* offset = Enrollment::argument(line);
  const char* data = Enrollment::argument(line);
  if (Enrollment::argument(line) || !transfer->append(slot, offset, data)) return fail("bad_sequence");
  Serial.printf("CA1 {\"status\":\"chunk\",\"offset\":%u}\n", unsigned(transfer->used));
}
