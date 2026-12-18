#pragma once
#include <Arduino.h>
#include <vector>
#include "Config.h"
#include "Protocol.h"
#include "LittleFsPriorityStorage.h"
#include "RoutineStore.h"
struct BufferedItem {
  String rawJson;
  MessageType type = MSG_UNKNOWN;
  bool isPriority = false;
  uint32_t queuedTimestampMs = 0;
  Retention::Identity retainedIdentity;
  Routine::Token routineToken;
};
class OfflineBuffer {
public:
  OfflineBuffer();
  bool begin(size_t maxRamItems = BUFFER_MAX_RAM_ITEMS, size_t maxFlashItems = BUFFER_MAX_FLASH_ITEMS);
  bool push(const String&, MessageType, bool priority);
  bool peek(BufferedItem&);
  bool peekReady(BufferedItem&, uint32_t now);
  bool pop(); // Compatibility only; asynchronous callers must use removeExact.
  bool removeExact(const BufferedItem&);
  // Call only after matching an authorized backend persistence receipt.
  // False means local cleanup remains queued/degraded, not database rollback.
  bool completePersisted(const BufferedItem&);
  void handleRejected(const BufferedItem&, uint32_t now, bool retryable);
  void deferTimeout(const BufferedItem&, uint32_t now);
  void clearTransientDeferrals();
  size_t deferredPriorityCount(uint32_t now) const { return m_store.deferredCount(now); }
  size_t deferredStandardCount(uint32_t now) const {
    return m_routine.deferredRoutineCount(now) + m_routine.deferredControlCount(now);
  }
  size_t count() const { return m_store.count() + m_routine.count(); }
  size_t getPriorityCount() const { return m_store.count(); }
  size_t getStandardCount() const { return m_routine.count(); }
  bool isEmpty() const { return count() == 0; }
  bool isFull() const { return m_store.count() >= m_maxFlashItems; }
  size_t getTotalFlushed() const { return m_totalFlushed; }
  size_t getTotalDropped() const { return m_totalDropped; }
  bool isFlashAvailable() const { return m_storage.mounted(); }
  bool cutoverBlocked() const { return m_cutoverBlocked; }
  bool storageDegraded() const { return m_cutoverBlocked || m_retentionFailed || m_store.degraded(); }
  bool capacityReady() const { return m_store.capacityReady(); }
  size_t priorityBytes() const { return m_store.bytes(); }
  size_t corruptCount() const { return m_store.corruptCount(); }
  size_t foreignCount() const { return m_store.foreignCount(); }
  size_t filesystemTotal() const { return m_storage.totalBytes(); }
  size_t filesystemUsed() const { return m_storage.usedBytes(); }
  QueueDiagnostics diagnostics() const;
  bool containsRoutine(Routine::Token token) const { return m_routine.contains(token); }
  bool priorityIdentityAt(size_t index, Retention::Identity& id) const {
    return !m_cutoverBlocked && m_store.identityAt(index, id);
  }
  bool hasPriorityKey(const char* key) const;
  void refreshPriority();
  bool readPriority(const Retention::Identity&, BufferedItem&);
  bool acceptPersistenceReceipt(const String& signedReceipt);
  bool archiveForCutover(const String& installation);
  void clear(); // Never erases retained priority records.
  bool syncToFlash() { return isFlashAvailable() && !m_cutoverBlocked; }
private:
  LittleFsPriorityStorage m_storage;
  Retention::PriorityStore m_store;
  Routine::RoutineStore m_routine;
  size_t m_maxRamItems = BUFFER_MAX_RAM_ITEMS, m_maxFlashItems = BUFFER_MAX_FLASH_ITEMS;
  bool m_cutoverBlocked = false, m_retentionFailed = false;
  BufferedItem m_peeked;
  size_t m_totalFlushed = 0, m_totalDropped = 0;
  uint32_t m_priorityRejected = 0, m_invalidRoutine = 0, m_heapRejected = 0, m_controlRejected = 0;
  bool identityFor(const String&, MessageType, Retention::Identity&);
};
