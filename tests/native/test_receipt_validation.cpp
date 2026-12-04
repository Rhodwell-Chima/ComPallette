#include "../../ComPallete/ReceiptValidation.h"
#include <cassert>
#include <cstdio>

int main() {
  const char* digest = "b2c310fe9f397b5e424622607f2c3c37099cc963562d0f0e551d389b11620515";
  const Receipts::Identity expected{"install", "HW01", "WEAR", "ALERT", digest, 7};
  assert(Receipts::matches(expected, expected));
  auto changed = expected;
  changed.sender = "PEER"; assert(!Receipts::matches(expected, changed));
  changed = expected; changed.installation = "old"; assert(!Receipts::matches(expected, changed));
  changed = expected; changed.hardware = "PEERHW"; assert(!Receipts::matches(expected, changed));
  changed = expected; changed.eventType = "LOCAL_ACK"; assert(!Receipts::matches(expected, changed));
  changed = expected; ++changed.sequence; assert(!Receipts::matches(expected, changed));
  changed = expected; changed.digest = "a2c310fe9f397b5e424622607f2c3c37099cc963562d0f0e551d389b11620515";
  assert(!Receipts::matches(expected, changed));
  changed = expected; changed.digest = "short"; assert(!Receipts::matches(expected, changed));
  changed = expected; changed.sequence = 0; assert(!Receipts::matches(changed, changed));
  // No boot or current-clock value participates in matching an old retained event.
  assert(Receipts::matches(expected, expected));
  puts("Production receipt identity/digest matching and malformed identity tests passed");
}
