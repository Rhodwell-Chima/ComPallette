#pragma once
#include "EnrollmentStore.h"

// POSIX access to the Arduino LittleFS mount allows checking errno, sync and close.
class TrustFiles final : public Enrollment::Storage {
public:
  explicit TrustFiles(const char* mount) : root(mount) {}
  Enrollment::FileState probe(const char* name) override;
  bool read(const char* name, char* data, size_t capacity) override;
  Enrollment::Result create(const char* name, const char* data, size_t length) override;
  bool remove(const char* name) override;
  Enrollment::Result queues() override;
  // Caller validates the PEM before staging. The scratch buffer is reused for readback.
  bool publishCertificate(bool mqtt, char* pem, size_t capacity, const char* expected);
private:
  const char* root;
};
