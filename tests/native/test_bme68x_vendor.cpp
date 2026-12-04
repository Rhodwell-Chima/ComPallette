#include "../../ComPallete/src/vendor/bme68x/bme68x.h"
#include <assert.h>
#include <cmath>
#include <cstring>
#include <stdio.h>

static bool failRead = false;
static unsigned delays = 0;
static void adc20(uint8_t* bytes, uint32_t value) {
  bytes[0] = value >> 12; bytes[1] = value >> 4; bytes[2] = value << 4;
}
static int8_t readRegisters(uint8_t reg, uint8_t* data, uint32_t length, void*) {
  if (failRead) return -1;
  std::memset(data, 0, length);
  if (reg == BME68X_REG_FIELD0) {
    assert(length == 17);
    data[0] = BME68X_NEW_DATA_MSK;
    adc20(data + 2, 500000);
    adc20(data + 5, 51200);
    data[8] = 16000 >> 8; data[9] = 16000 & 0xff;
    data[15] = 128;
    data[16] = BME68X_GASM_VALID_MSK | BME68X_HEAT_STAB_MSK | 3;
  }
  return 0;
}
static int8_t writeRegisters(uint8_t, const uint8_t*, uint32_t, void*) { return 0; }
static void delayUs(uint32_t, void*) { ++delays; }

int main() {
  bme68x_dev device{};
  device.intf = BME68X_I2C_INTF;
  device.read = readRegisters; device.write = writeRegisters; device.delay_us = delayUs;
  device.variant_id = BME68X_VARIANT_GAS_HIGH;
  device.calib.par_t2 = 16384;
  device.calib.par_p1 = 32768;
  device.calib.par_h2 = 512;
  bme68x_data sample{};
  uint8_t count = 0;
  assert(bme68x_get_data(BME68X_FORCED_MODE, &sample, &count, &device) == BME68X_OK);
  assert(count == 1 && delays == 0);
  assert(std::fabs(sample.temperature - 10.0f) < 0.001f);
  assert(std::fabs(sample.humidity - 31.25f) < 0.001f);
  assert(std::fabs(sample.pressure - 104632.57f) < 0.1f); // Pa, not hPa.
  assert(std::isfinite(sample.gas_resistance) && sample.gas_resistance > 0);
  assert(sample.status & BME68X_GASM_VALID_MSK);
  failRead = true;
  assert(bme68x_get_data(BME68X_FORCED_MODE, &sample, &count, &device) < 0);
  puts("Pinned Bosch compensation register vectors and I/O failure tests passed");
}
