#include "TrustFiles.h"
#include "WireAuthentication.h"
#include <cstdio>
#include <cerrno>
#include <dirent.h>
#include <fcntl.h>
#include <string>
#include <sys/stat.h>
#include <unistd.h>

using Enrollment::FileState;
using Enrollment::Result;

FileState TrustFiles::probe(const char* name) {
  struct stat info{};
  const std::string path = std::string(root) + name;
  if (::stat(path.c_str(), &info) == 0)
    return S_ISREG(info.st_mode) ? FileState::Present : FileState::Error;
  return errno == ENOENT ? FileState::Absent : FileState::Error;
}

bool TrustFiles::read(const char* name, char* data, size_t capacity) {
  const int fd = ::open((std::string(root) + name).c_str(), O_RDONLY);
  if (fd < 0) return false;
  size_t used = 0;
  bool eof = false;
  while (used < capacity) {
    const ssize_t count = ::read(fd, data + used, capacity - used);
    if (count <= 0) { eof = count == 0; break; }
    used += size_t(count);
  }
  if (::close(fd) != 0 || !eof || memchr(data, 0, used)) return false;
  data[used] = '\0';
  return true;
}

Result TrustFiles::create(const char* name, const char* data, size_t length) {
  const std::string path = std::string(root) + name;
  const int fd = ::open(path.c_str(), O_WRONLY | O_CREAT | O_EXCL, 0600);
  if (fd < 0) return errno == EEXIST ? Result::Exists : Result::CreateFailed;
  Result result = Result::Ready;
  if (::write(fd, data, length) != static_cast<ssize_t>(length)) result = Result::WriteFailed;
  else if (::fsync(fd) != 0) result = Result::SyncFailed;
  if (::close(fd) != 0 && result == Result::Ready) result = Result::CloseFailed;
  return result;
}

bool TrustFiles::remove(const char* name) {
  return ::unlink((std::string(root) + name).c_str()) == 0;
}

bool TrustFiles::publishCertificate(bool mqtt, char* pem, size_t capacity, const char* expected) {
  const char* finalName = mqtt ? "/mqtt-ca.pem" : "/http-ca.pem";
  const char* temp = mqtt ? "/.mqtt-ca.pending" : "/.http-ca.pending";
  const auto matches = [&](const char* file) {
    char digest[65];
    return read(file, pem, capacity) && WireAuthentication::storageSha256(pem, strlen(pem), digest)
        && !strcmp(expected, digest);
  };
  if (probe(temp) == FileState::Present && !remove(temp)) return false;
  if (create(temp, pem, strlen(pem)) != Result::Ready || !matches(temp)) {
    remove(temp);
    return false;
  }
  // LittleFS commits a single rename. Never unlink the live file before replacing it.
  if (::rename((std::string(root) + temp).c_str(), (std::string(root) + finalName).c_str()) != 0) {
    remove(temp);
    return false;
  }
  return matches(finalName);
}

Result TrustFiles::queues() {
  // Inspect physical files even when enrollment failed and no buffer was started.
  for (const char* name : {"/compallette_buffer.jsonl", "/compallette_queue.bak", "/compallette_queue.tmp"}) {
    const auto state = probe(name);
    if (state == FileState::Error) return Result::ScanFailed;
    if (state == FileState::Present) return Result::QueuePresent;
  }
  const std::string path = std::string(root) + "/priority";
  DIR* dir = opendir(path.c_str());
  if (!dir) return errno == ENOENT ? Result::Ready : Result::ScanFailed;
  Result result = Result::Ready;
  for (;;) {
    errno = 0;
    const auto* entry = readdir(dir);
    if (!entry) {
      if (errno) result = Result::ScanFailed;
      break;
    }
    if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, "..")) continue;
    // Include partial, foreign, corrupt and unknown files, even if not indexed.
    result = Result::QueuePresent;
    break;
  }
  return closedir(dir) == 0 ? result : Result::ScanFailed;
}
