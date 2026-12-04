#include "SensorHAL.h"
#include "Logging.h"
#include <math.h>

static const char* const SENSOR_TAG = "CP_SENSOR";
static const char* const IMU_TAG = "CP_IMU";
static const char* const POWER_TAG = "CP_POWER";

// Global HAL singleton instance
SensorHAL sensorHAL;

// MPU6050 Registers
#define MPU_REG_PWR_MGMT_1    0x6B
#define MPU_REG_ACCEL_CONFIG  0x1C
#define MPU_REG_ACCEL_XOUT_H  0x3B
#define MPU_REG_TEMP_OUT_H    0x41
#define MPU_REG_WHO_AM_I      0x75

// Vendor callbacks share the sensor owner's bounded I2C context.
#include "src/vendor/bme68x/bme68x.h"
struct BmeBusContext {
  uint8_t address = BME688_I2C_ADDR_DEFAULT;
  uint8_t operations = 0;
  bool runtime = false;
  bool delayed = false;
} bmeBus;
static bme68x_dev bmeDevice{};
static bme68x_conf bmeConfiguration{};
static bool bmeConversionPending = false;
static uint32_t bmeConversionAt = 0, bmeWaitMs = 0;

static BME68X_INTF_RET_TYPE bmeRead(uint8_t reg, uint8_t* bytes, uint32_t length, void* pointer) {
  auto& bus = *static_cast<BmeBusContext*>(pointer);
  if (!bus.operations || length > 32) return -1;
  --bus.operations;
  Wire.beginTransmission(bus.address);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom(bus.address, static_cast<uint8_t>(length)) != length) return -1;
  for (uint32_t i = 0; i < length; ++i) bytes[i] = Wire.read();
  return 0;
}

static BME68X_INTF_RET_TYPE bmeWrite(uint8_t reg, const uint8_t* bytes, uint32_t length, void* pointer) {
  auto& bus = *static_cast<BmeBusContext*>(pointer);
  if (!bus.operations || length > 31) return -1;
  --bus.operations;
  Wire.beginTransmission(bus.address);
  Wire.write(reg);
  for (uint32_t i = 0; i < length; ++i) Wire.write(bytes[i]);
  return Wire.endTransmission() == 0 ? 0 : -1;
}

static void bmeDelay(uint32_t microseconds, void* pointer) {
  auto& bus = *static_cast<BmeBusContext*>(pointer);
  if (bus.runtime) {
    // Vendor polling must never sleep the 50 Hz owner. Exhausting the I/O
    // budget also makes a repeated vendor polling loop terminate with error.
    bus.delayed = true;
    bus.operations = 0;
  } else {
    delayMicroseconds(microseconds); // Bounded vendor reset/configuration at boot.
  }
}

SensorHAL::SensorHAL()
  : _initialized(false),
    _bmeAvailable(false),
    _bmeWarming(true),
    _mpuAvailable(false),
    _mqAvailable(false),
    _batteryAvailable(false),
    _bmeI2cAddress(BME688_I2C_ADDR_DEFAULT),
    _mpuI2cAddress(MPU6050_I2C_ADDR),
    _batteryGaugeType(255),
    _gaugeI2cAddress(0),
    _mqRo(MQ7_RO_CLEAN_AIR),
    _bootTimeMs(0),
    _bmeWarmupStartMs(0),
    _fallDetector(FALL_FREE_FALL_G, FALL_IMPACT_G, FALL_INACTIVITY_MS),
    _sosPressedEvent(false) {
}

bool SensorHAL::begin() {
  _bootTimeMs = millis();
  _bmeWarmupStartMs = millis();

  // 1. Configure Actuators & Discrete Inputs
  pinMode(PIN_STATUS_LED, OUTPUT);
  digitalWrite(PIN_STATUS_LED, LOW);

  pinMode(PIN_BUZZER, OUTPUT);
  digitalWrite(PIN_BUZZER, LOW);

  pinMode(PIN_SOS_BUTTON, INPUT_PULLUP);
#if defined(PIN_ACK_BUTTON) && (PIN_ACK_BUTTON >= 0)
  pinMode(PIN_ACK_BUTTON, INPUT_PULLUP);
#endif
  pinMode(PIN_BOOT_BUTTON, INPUT_PULLUP);

  // If Feather STEMMA QT power pin is defined, energize I2C bus sensors
#if defined(PIN_I2C_POWER) && (PIN_I2C_POWER >= 0)
  pinMode(PIN_I2C_POWER, OUTPUT);
  digitalWrite(PIN_I2C_POWER, HIGH);
  delay(10);
#endif

  // 2. Configure ESP32 ADC for Analog Inputs (classic/generic profiles only)
#if defined(PIN_GAS_ANALOG) && (PIN_GAS_ANALOG >= 0)
  pinMode(PIN_GAS_ANALOG, INPUT);
  analogReadResolution(12);
  analogSetPinAttenuation(PIN_GAS_ANALOG, ADC_11db);
#endif
#if defined(PIN_BATTERY_ADC) && (PIN_BATTERY_ADC >= 0)
  pinMode(PIN_BATTERY_ADC, INPUT);
  analogReadResolution(12);
  analogSetPinAttenuation(PIN_BATTERY_ADC, ADC_11db);
#endif

  ESP_LOGI(SENSOR_TAG, "Initializing hardware; profile=%d simulated=%u",
           ACTIVE_HARDWARE_PROFILE, static_cast<unsigned>(SIMULATE_SENSORS));

  // 3. Initialize I2C Bus with Safe Timeout
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL);
  Wire.setTimeOut(5); // Bound each transaction; sample gaps are measured by the owner.

  // 4. Probe Battery Fuel Gauge on Feather S3
  if (initBatteryGauge()) {
    _batteryAvailable = true;
  } else {
#if defined(PIN_BATTERY_ADC) && (PIN_BATTERY_ADC >= 0)
    int battRaw = analogRead(PIN_BATTERY_ADC);
    float testVolt = (battRaw / 4095.0f) * 3.3f * BATTERY_DIVIDER_RATIO * BATTERY_ADC_CALIBRATION;
    if (testVolt >= 2.0f && testVolt <= 5.0f) {
      _batteryAvailable = true;
      _batteryGaugeType = 0; // Divider
      ESP_LOGI(POWER_TAG, "Battery divider available; gpio=%d", PIN_BATTERY_ADC);
    } else {
      _batteryAvailable = false;
      _batteryGaugeType = 255;
    }
#else
    _batteryAvailable = false;
    _batteryGaugeType = 255;
    ESP_LOGW(POWER_TAG, "Battery gauge unavailable");
#endif
  }

  // 5. Probe BME688 Environmental Sensor
  if (probeI2CDevice(BME688_I2C_ADDR_DEFAULT)) {
    _bmeI2cAddress = BME688_I2C_ADDR_DEFAULT;
    _bmeAvailable = initBME688();
  } else if (probeI2CDevice(BME688_I2C_ADDR_ALT)) {
    _bmeI2cAddress = BME688_I2C_ADDR_ALT;
    _bmeAvailable = initBME688();
  } else {
    _bmeAvailable = false;
    ESP_LOGW(SENSOR_TAG, "BME688 unavailable on I2C bus");
  }

  // 6. Probe MPU6050 IMU
  if (probeI2CDevice(MPU6050_I2C_ADDR)) {
    _mpuI2cAddress = MPU6050_I2C_ADDR;
    _mpuAvailable = initMPU6050();
  } else if (probeI2CDevice(MPU6050_I2C_ADDR_ALT)) {
    _mpuI2cAddress = MPU6050_I2C_ADDR_ALT;
    _mpuAvailable = initMPU6050();
  } else {
    _mpuAvailable = false;
    ESP_LOGW(IMU_TAG, "MPU6050 unavailable on I2C bus");
  }

  // 7. Probe Legacy MQ Gas Sensor if on analog profile
#if defined(PIN_GAS_ANALOG) && (PIN_GAS_ANALOG >= 0)
  int mqRaw = analogRead(PIN_GAS_ANALOG);
  if (mqRaw > 30 && mqRaw < 4080) {
    _mqAvailable = true;
    ESP_LOGI(SENSOR_TAG, "MQ-7 analog input available; gpio=%d", PIN_GAS_ANALOG);
  } else {
    _mqAvailable = false;
  }
#else
  _mqAvailable = false;
#endif

  _initialized = true;
  printDiagnostics();

  // Indicate successful HAL boot via short double LED flash
  digitalWrite(PIN_STATUS_LED, HIGH);
  delay(50);
  digitalWrite(PIN_STATUS_LED, LOW);
  delay(50);
  digitalWrite(PIN_STATUS_LED, HIGH);
  delay(50);
  digitalWrite(PIN_STATUS_LED, LOW);

  Serial.flush();
  return true;
}

bool SensorHAL::probeI2CDevice(uint8_t addr) {
  Wire.beginTransmission(addr);
  return (Wire.endTransmission() == 0);
}

bool SensorHAL::initBatteryGauge() {
  // Check MAX17048 at 0x36
  if (probeI2CDevice(MAX17048_I2C_ADDR)) {
    _batteryGaugeType = 1; // MAX17048
    _gaugeI2cAddress = MAX17048_I2C_ADDR;
    ESP_LOGI(POWER_TAG, "MAX17048 fuel gauge detected");
    return true;
  }
  // Check LC709203F at 0x0B
  if (probeI2CDevice(LC709203F_I2C_ADDR)) {
    _batteryGaugeType = 2; // LC709203F
    _gaugeI2cAddress = LC709203F_I2C_ADDR;
    ESP_LOGI(POWER_TAG, "LC709203F fuel gauge detected");
    return true;
  }
  return false;
}

bool SensorHAL::readBatteryGauge(float &volts, float &pct) {
  if (_batteryGaugeType == 1) { // MAX17048
    Wire.beginTransmission(_gaugeI2cAddress);
    Wire.write(0x02); // VCELL register
    if (Wire.endTransmission(false) != 0) return false;
    if (Wire.requestFrom(_gaugeI2cAddress, (uint8_t)2) < 2) return false;
    uint16_t vcell = (Wire.read() << 8) | Wire.read();
    volts = (float)vcell * 78.125e-6f;

    Wire.beginTransmission(_gaugeI2cAddress);
    Wire.write(0x04); // SOC register
    if (Wire.endTransmission(false) == 0 && Wire.requestFrom(_gaugeI2cAddress, (uint8_t)2) >= 2) {
      uint16_t soc = (Wire.read() << 8) | Wire.read();
      pct = constrain((float)soc / 256.0f, 0.0f, 100.0f);
    } else {
      pct = NAN;
    }
    return (volts >= 2.0f && volts <= 4.5f);
  } else if (_batteryGaugeType == 2) { // LC709203F
    Wire.beginTransmission(_gaugeI2cAddress);
    Wire.write(0x09); // Cell Voltage mV
    if (Wire.endTransmission(false) != 0) return false;
    if (Wire.requestFrom(_gaugeI2cAddress, (uint8_t)2) < 2) return false;
    uint16_t mv = Wire.read() | (Wire.read() << 8);
    volts = (float)mv / 1000.0f;

    Wire.beginTransmission(_gaugeI2cAddress);
    Wire.write(0x0D); // SOC %
    if (Wire.endTransmission(false) == 0 && Wire.requestFrom(_gaugeI2cAddress, (uint8_t)2) >= 2) {
      uint16_t soc = Wire.read() | (Wire.read() << 8);
      pct = constrain((float)soc, 0.0f, 100.0f);
    } else {
      pct = NAN;
    }
    return (volts >= 2.0f && volts <= 4.5f);
  }
  return false;
}

bool SensorHAL::initBME688() {
  bmeBus = {_bmeI2cAddress, 64, false, false};
  bmeDevice = {};
  bmeDevice.intf = BME68X_I2C_INTF;
  bmeDevice.intf_ptr = &bmeBus;
  bmeDevice.read = bmeRead;
  bmeDevice.write = bmeWrite;
  bmeDevice.delay_us = bmeDelay;
  bmeDevice.amb_temp = 25;
  if (bme68x_init(&bmeDevice) != BME68X_OK) return false;
  bmeConfiguration = {};
  bmeConfiguration.filter = BME68X_FILTER_OFF;
  bmeConfiguration.odr = BME68X_ODR_NONE;
  bmeConfiguration.os_hum = BME68X_OS_1X;
  bmeConfiguration.os_pres = BME68X_OS_4X;
  bmeConfiguration.os_temp = BME68X_OS_2X;
  if (bme68x_set_conf(&bmeConfiguration, &bmeDevice) != BME68X_OK) return false;
  bme68x_heatr_conf heater{};
  heater.enable = BME68X_ENABLE;
  heater.heatr_temp = 300;
  heater.heatr_dur = 100;
  if (bme68x_set_heatr_conf(BME68X_FORCED_MODE, &heater, &bmeDevice) != BME68X_OK) return false;
  bmeWaitMs = (bme68x_get_meas_dur(BME68X_FORCED_MODE, &bmeConfiguration, &bmeDevice) + 999) / 1000 + heater.heatr_dur + 5;
  bmeConversionPending = false;
  return true;
}

// 1 = conversion pending; 0 = valid environmental sample; -1 = failed sample.
int8_t SensorHAL::readBME688(float& temp, float& hum, float& press, float& gasRes, bool& warming, bool& gasValid) {
  if (!_bmeAvailable) return -1;
  bmeBus.runtime = true;
  bmeBus.operations = 8;
  bmeBus.delayed = false;
  if (!bmeConversionPending) {
    if (bme68x_set_op_mode(BME68X_FORCED_MODE, &bmeDevice) != BME68X_OK || bmeBus.delayed) return -1;
    bmeConversionAt = millis();
    bmeConversionPending = true;
    return 1;
  }
  if (uint32_t(millis() - bmeConversionAt) < bmeWaitMs) return 1;
  bmeConversionPending = false;
  uint8_t status = 0;
  if (bme68x_get_regs(BME68X_REG_FIELD0, &status, 1, &bmeDevice) != BME68X_OK || !(status & BME68X_NEW_DATA_MSK)) return -1;
  bme68x_data data{};
  uint8_t fields = 0;
  if (bme68x_get_data(BME68X_FORCED_MODE, &data, &fields, &bmeDevice) != BME68X_OK || !fields || bmeBus.delayed) return -1;
  temp = data.temperature;
  hum = data.humidity;
  press = data.pressure;
  gasValid = (data.status & BME68X_GASM_VALID_MSK) && (data.status & BME68X_HEAT_STAB_MSK);
  warming = !(data.status & BME68X_HEAT_STAB_MSK) || uint32_t(millis() - _bmeWarmupStartMs) < 30000;
  _bmeWarming = warming;
  gasRes = gasValid && isfinite(data.gas_resistance) && data.gas_resistance > 0 ? data.gas_resistance : NAN;
  return isfinite(temp) && temp >= -40 && temp <= 85 && isfinite(hum) && hum >= 0 && hum <= 100 &&
         isfinite(press) && press >= 30000 && press <= 110000 ? 0 : -1;
}

bool SensorHAL::initMPU6050() {
  Wire.beginTransmission(_mpuI2cAddress);
  Wire.write(MPU_REG_WHO_AM_I);
  if (Wire.endTransmission(false) != 0) return false;
  Wire.requestFrom(_mpuI2cAddress, (uint8_t)1);
  if (!Wire.available()) return false;
  uint8_t whoAmI = Wire.read();
  if (whoAmI != 0x68 && whoAmI != 0x69 && whoAmI != 0x70) {
    ESP_LOGW(IMU_TAG, "MPU6050 identity mismatch; id=0x%02X", static_cast<unsigned>(whoAmI));
    return false;
  }

  Wire.beginTransmission(_mpuI2cAddress);
  Wire.write(MPU_REG_PWR_MGMT_1);
  Wire.write(0x00); // Wake up
  if (Wire.endTransmission() != 0) return false;

  Wire.beginTransmission(_mpuI2cAddress);
  Wire.write(MPU_REG_ACCEL_CONFIG);
  Wire.write(0x08); // +/- 4g (8192 LSB/g)
  if (Wire.endTransmission() != 0) return false;

  ESP_LOGI(IMU_TAG, "MPU6050 initialized; i2c=0x%02X range_g=4", static_cast<unsigned>(_mpuI2cAddress));
  return true;
}

bool SensorHAL::readMPU6050(float &ax, float &ay, float &az, float &temp) {
  if (!_mpuAvailable) return false;

  Wire.beginTransmission(_mpuI2cAddress);
  Wire.write(MPU_REG_ACCEL_XOUT_H);
  if (Wire.endTransmission(false) != 0) return false;

  if (Wire.requestFrom(_mpuI2cAddress, (uint8_t)8) < 8) return false;
  int16_t rawAx = (Wire.read() << 8) | Wire.read();
  int16_t rawAy = (Wire.read() << 8) | Wire.read();
  int16_t rawAz = (Wire.read() << 8) | Wire.read();
  int16_t rawTemp = (Wire.read() << 8) | Wire.read();

  ax = (float)rawAx / 8192.0f;
  ay = (float)rawAy / 8192.0f;
  az = (float)rawAz / 8192.0f;
  temp = ((float)rawTemp / 340.0f) + 36.53f;
  return true;
}

bool SensorHAL::updateEmergencyInputs(uint32_t now) {
  bool rawSos = (digitalRead(PIN_SOS_BUTTON) == LOW);
  bool sosTriggered = _sosButton.update(now, rawSos);
  if (sosTriggered) {
    _sosPressedEvent = true;
    _alarms.raise(Safety::Sos);
    refreshAlarmIndication();
  }

#if defined(PIN_ACK_BUTTON) && (PIN_ACK_BUTTON >= 0)
  bool rawAck = (digitalRead(PIN_ACK_BUTTON) == LOW);
  _ackButton.update(now, rawAck);
#endif

  return sosTriggered;
}

uint8_t SensorHAL::checkAlarmAcknowledge(uint32_t now) {
#if defined(PIN_ACK_BUTTON) && (PIN_ACK_BUTTON >= 0)
  bool ackHeld = (digitalRead(PIN_ACK_BUTTON) == LOW);
  uint8_t cleared = _alarms.acknowledge(now, ackHeld);
  if (cleared != 0) {
    refreshAlarmIndication();
    if (cleared & Safety::Fall) _fallDetector.reset();
  }
  return cleared;
#else
  (void)now;
  return 0;
#endif
}

bool SensorHAL::checkPanicButton() {
  bool triggered = _sosPressedEvent;
  _sosPressedEvent = false;
  return triggered;
}

void SensorHAL::raiseAlarm(Safety::Alarm alarm) {
  _alarms.raise(alarm);
  refreshAlarmIndication();
}

void SensorHAL::refreshAlarmIndication() {
  unsigned sev = _alarms.severity();
  if (sev >= 3) {
    setAlarmIndication(true, SEVERITY_CRITICAL);
  } else if (sev == 2) {
    setAlarmIndication(true, SEVERITY_WARNING);
  } else {
    setAlarmIndication(false, SEVERITY_NONE);
  }
}

void SensorHAL::setAlarmIndication(bool active, AlertSeverity severity) {
  if (!active) {
    digitalWrite(PIN_STATUS_LED, LOW);
    digitalWrite(PIN_BUZZER, LOW);
    return;
  }
  if (severity == SEVERITY_CRITICAL) {
    digitalWrite(PIN_STATUS_LED, HIGH);
    digitalWrite(PIN_BUZZER, HIGH);
  } else {
    digitalWrite(PIN_STATUS_LED, HIGH);
    digitalWrite(PIN_BUZZER, LOW);
  }
}

void SensorHAL::resetFallFlag() {
  _fallDetector.reset();
  ESP_LOGD(IMU_TAG, "Fall detector reset");
}

float SensorHAL::readGasSensor(bool &healthy) {
#if defined(PIN_GAS_ANALOG) && (PIN_GAS_ANALOG >= 0)
  if (!_mqAvailable) { healthy = false; return NAN; }
  uint32_t adcSum = 0;
  for (int i = 0; i < 8; i++) { adcSum += analogRead(PIN_GAS_ANALOG); delayMicroseconds(250); }
  float adcAvg = (float)adcSum / 8.0f;
  if (adcAvg < 20.0f || adcAvg > 4080.0f) { healthy = false; return NAN; }
  float vOut = (adcAvg / 4095.0f) * MQ7_VREF;
  if (vOut <= 0.05f) { healthy = false; return NAN; }
  float rs = ((MQ7_VREF - vOut) / vOut) * MQ7_RL_VALUE;
  float ratio = rs / _mqRo;
  if (ratio <= 0.01f) ratio = 0.01f;
  float ppm = MQ7_CURVE_A * powf(ratio, MQ7_CURVE_B);
  healthy = true;
  return constrain(ppm, 0.0f, 1000.0f);
#else
  healthy = false;
  return NAN;
#endif
}

float SensorHAL::readBatteryDivider(bool &healthy) {
#if defined(PIN_BATTERY_ADC) && (PIN_BATTERY_ADC >= 0)
  if (!_batteryAvailable) { healthy = false; return NAN; }
  uint32_t adcSum = 0;
  for (int i = 0; i < 8; i++) { adcSum += analogRead(PIN_BATTERY_ADC); delayMicroseconds(250); }
  float adcAvg = (float)adcSum / 8.0f;
  float vPin = (adcAvg / 4095.0f) * 3.3f * BATTERY_ADC_CALIBRATION;
  float vBatt = vPin * BATTERY_DIVIDER_RATIO;
  healthy = (vBatt >= 2.5f && vBatt <= 4.5f);
  return healthy ? vBatt : NAN;
#else
  healthy = false;
  return NAN;
#endif
}

void SensorHAL::calibrateMqZero(float customRo) {
#if defined(PIN_GAS_ANALOG) && (PIN_GAS_ANALOG >= 0)
  if (customRo > 100.0f) { _mqRo = customRo; return; }
  int mqRaw = analogRead(PIN_GAS_ANALOG);
  float vOut = (mqRaw / 4095.0f) * MQ7_VREF;
  if (vOut > 0.05f && vOut < 3.25f) {
    float rsAir = ((MQ7_VREF - vOut) / vOut) * MQ7_RL_VALUE;
    _mqRo = rsAir / 27.0f;
  }
#else
  (void)customRo;
#endif
}

#if ALLOW_SIMULATION
SensorReadings SensorHAL::generateFallbackReadings() {
  SensorReadings r;
  r.co_ppm = 0.0f;
  r.temp_c = 26.5f + (float)random(-10, 10) / 10.0f;
  r.humidity_pct = 75.0f + (float)random(0, 50) / 10.0f;
  r.pressure_pa = 101325.0f;
  r.gas_resistance_ohm = 45000.0f;
  r.bme_healthy = _bmeAvailable;
  r.bme_warming = false;
  r.bme_gas_valid = true;
  r.bme_heater_stable = true;
  r.fall_detected = (_alarms.active() & Safety::Fall) != 0;
  r.battery_v = 3.82f;
  r.battery_pct = 80.0f;
  r.battery_gauge_type = _batteryGaugeType;
  r.battery_healthy = _batteryAvailable;
  r.accel_x = 0.01f;
  r.accel_y = 0.01f;
  r.accel_z = 0.99f;
  r.accel_magnitude = 1.00f;
  r.imu_temp_c = 28.0f;
  r.mq_healthy = _mqAvailable;
  r.mpu_healthy = _mpuAvailable;
  r.sensor_ok = false;
  r.is_simulated = true;
  r.panic_pressed = false;
  r.ack_pressed = false;
  r.active_alarms = _alarms.active();
  r.alarm_severity = _alarms.severity();
  strncpy(r.status_message, "Operating in Resilient Simulation Fallback Mode", sizeof(r.status_message) - 1);
  return r;
}
#endif

bool SensorHAL::readEnvironmentStep(uint8_t phase, SensorReadings& r) {
#if ALLOW_SIMULATION && SIMULATE_SENSORS
  r = generateFallbackReadings();
  return true;
#endif
  // No forced-conversion wait here: read the previous conversion and trigger
  // the next one. Each slow peripheral gets a separate 20 ms scheduling slot.
  if (phase == 0 && EXPECT_BME_SENSOR) {
    bool warming = false, gasValid = false;
    const int8_t result = readBME688(r.temp_c, r.humidity_pct, r.pressure_pa, r.gas_resistance_ohm, warming, gasValid);
    if (result == 1) return false;
    const bool bmeOk = result == 0;
    _environmentHealth.sample(bmeOk);
    if (!bmeOk) r.temp_c = r.humidity_pct = r.pressure_pa = r.gas_resistance_ohm = NAN;
    r.bme_healthy = bmeOk;
    r.bme_warming = warming;
    r.bme_gas_valid = gasValid;
    r.bme_heater_stable = !warming;
    r.co_ppm = NAN; // BME688 does not measure CO concentration.
    r.mq_healthy = false;
  } else if (phase == 1 && !EXPECT_BME_SENSOR) {
    // Legacy MQ-7
    bool mqOk = false;
    r.co_ppm = readGasSensor(mqOk);
    _environmentHealth.sample(mqOk);
    r.mq_healthy = mqOk;
    r.bme_healthy = false;
    r.temp_c = r.humidity_pct = r.pressure_pa = r.gas_resistance_ohm = NAN;
  } else if (phase == 0 && !EXPECT_BME_SENSOR) {
    r.temp_c = r.humidity_pct = r.pressure_pa = r.gas_resistance_ohm = NAN;
    r.bme_healthy = false;
    r.co_ppm = NAN;
    r.mq_healthy = false;
  }

  if (phase != 2) return true;

  // Battery access has a separate bounded slot from the environmental device.
  r.battery_gauge_type = _batteryGaugeType;
  if (_batteryGaugeType == 1 || _batteryGaugeType == 2) {
    float v = NAN, pct = NAN;
    bool battOk = readBatteryGauge(v, pct);
    r.battery_v = v;
    r.battery_pct = pct;
    r.battery_healthy = battOk;
  } else if (_batteryGaugeType == 0) {
    bool battOk = false;
    r.battery_v = readBatteryDivider(battOk);
    r.battery_healthy = battOk;
    r.battery_pct = constrain(((r.battery_v - BATTERY_VOLTAGE_EMPTY) /
                              (BATTERY_VOLTAGE_FULL - BATTERY_VOLTAGE_EMPTY)) * 100.0f, 0.0f, 100.0f);
  } else {
    r.battery_healthy = false;
    r.battery_v = NAN;
    r.battery_pct = NAN;
  }
  if (!r.battery_healthy) r.battery_v = r.battery_pct = NAN;
  _batteryHealth.sample(r.battery_healthy);
  return true;
}

void SensorHAL::sampleMotion(uint32_t now, SensorReadings& r, bool timingValid) {
  float ax = NAN, ay = NAN, az = NAN, mpuTemp = NAN;
  bool mpuOk = readMPU6050(ax, ay, az, mpuTemp);
  _motionHealth.sample(mpuOk && timingValid);
  r.mpu_healthy = mpuOk;
  r.accel_x = ax;
  r.accel_y = ay;
  r.accel_z = az;
  r.accel_magnitude = sqrtf(ax * ax + ay * ay + az * az);
  r.imu_temp_c = mpuOk ? mpuTemp : NAN;

  // Run fall detection state machine
  {
    bool fallConfirmed = _fallDetector.update(now, r.accel_magnitude, mpuOk && timingValid);
    if (fallConfirmed) {
      _alarms.raise(Safety::Fall);
      refreshAlarmIndication();
    }
  }
  r.fall_detected = (_alarms.active() & Safety::Fall) != 0;

  // Active alarms & severity
  _alarms.setSensorFault(sensorFaultMask() != 0);
  r.active_alarms = _alarms.active();
  r.alarm_severity = _alarms.severity();

  // Overall system health
  r.sensor_ok = (EXPECT_BME_SENSOR ? r.bme_healthy : r.mq_healthy) &&
                (r.mpu_healthy || !_motionHealth.expected()) && r.battery_healthy && sensorFaultMask() == 0;

  if (_bmeAvailable && r.bme_healthy) {
    strncpy(r.status_message, r.bme_warming ? "BME688 active (gas sensor conditioning)" : "BME688 & IMU nominal", sizeof(r.status_message) - 1);
  } else {
    strncpy(r.status_message, "Sensors operating in degraded/fallback mode", sizeof(r.status_message) - 1);
  }

}

void SensorHAL::printDiagnostics() {
  Serial.println("\n--------------------------------------------------------------");
  Serial.println("           COMPALLETTE HARDWARE ABSTRACTION LAYER DIAGNOSTICS ");
  Serial.println("--------------------------------------------------------------");
  Serial.printf("  Hardware Mode        : %s\n", SIMULATE_SENSORS ? "FORCED SYNTHETIC" : "PHYSICAL SAMPLING");
  Serial.printf("  Profile ID           : %d\n", ACTIVE_HARDWARE_PROFILE);
  Serial.printf("  BME688 Envr Sensor   : %s (I2C: 0x%02X, SDA=%d, SCL=%d)\n",
                _bmeAvailable ? "ONLINE (Healthy)" : "NOT FOUND",
                _bmeI2cAddress, PIN_I2C_SDA, PIN_I2C_SCL);
  Serial.printf("  MPU6050 6-Axis IMU   : %s (I2C Addr: 0x%02X)\n",
                _mpuAvailable ? "ONLINE (Healthy)" : "NOT FOUND",
                _mpuI2cAddress);
  Serial.printf("  Battery Monitor      : Gauge Type %d, Healthy: %s\n",
                _batteryGaugeType, _batteryAvailable ? "YES" : "NO");
  Serial.printf("  SOS Panic Button     : READY (GPIO %d, Active LOW)\n", PIN_SOS_BUTTON);
#if defined(PIN_ACK_BUTTON) && (PIN_ACK_BUTTON >= 0)
  Serial.printf("  Acknowledge Button   : READY (GPIO %d, 2s Hold To Ack)\n", PIN_ACK_BUTTON);
#endif
  Serial.printf("  Emergency Strobe/Buzz: READY (LED=%d, Buzzer=%d)\n", PIN_STATUS_LED, PIN_BUZZER);
  Serial.println("--------------------------------------------------------------\n");
  Serial.flush();
}
