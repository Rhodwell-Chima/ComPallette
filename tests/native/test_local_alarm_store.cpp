#include "../../ComPallete/LocalAlarmStore.h"
#include "../../ComPallete/SafetyLogic.h"
#include <cassert>
#include <cstdio>

int main() {
  LocalAlarmStore first;
  assert(first.begin() && first.mask() == 0);
  assert(first.save(Safety::Sos | Safety::Fall, 101, 102));
  LocalAlarmStore reboot;
  assert(reboot.begin() && reboot.mask() == (Safety::Sos | Safety::Fall));
  assert(reboot.sosSequence() == 101 && reboot.fallSequence() == 102);
  HostNvs::failWrite = true;
  assert(!reboot.save(0, 101, 102));
  assert(reboot.mask() == (Safety::Sos | Safety::Fall));
  HostNvs::failWrite = false;
  LocalAlarmStore afterFailure;
  assert(afterFailure.begin() && afterFailure.mask() == (Safety::Sos | Safety::Fall));
  assert(afterFailure.save(Safety::Fall, 101, 102));
  LocalAlarmStore acknowledged;
  assert(acknowledged.begin() && acknowledged.mask() == Safety::Fall);
  HostNvs::records["state"][7] ^= 1;
  const auto corrupt = HostNvs::records["state"];
  LocalAlarmStore corruption;
  assert(!corruption.begin() && !corruption.save(0, 0, 0));
  assert(corrupt == HostNvs::records["state"]); // Never erase a corrupt record.
  HostNvs::unavailable = true;
  LocalAlarmStore unavailable;
  assert(!unavailable.begin());
  puts("Production local-alarm NVS record restart, acknowledgement, failure and corruption tests passed");
}
