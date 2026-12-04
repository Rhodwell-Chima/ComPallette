#pragma once
#include "PriorityStore.h"
class LittleFsPriorityStorage : public Retention::Storage {
public:
  bool begin();
  bool mounted() const override { return available; }
  size_t totalBytes() const override;
  size_t usedBytes() const override;
  bool list(std::function<void(const std::string&)>) override;
  bool read(const std::string&, std::string&, size_t maximum) override;
  bool write(const std::string&, const std::string&) override;
  bool rename(const std::string&, const std::string&) override;
  bool remove(const std::string&) override;
  bool exists(const std::string&) override;
private:
  bool spaceInfo(size_t& total, size_t& used) const;
  bool available = false;
};
