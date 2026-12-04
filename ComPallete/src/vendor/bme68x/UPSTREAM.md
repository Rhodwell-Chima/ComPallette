# Bosch BME68x SensorAPI

- Upstream: https://github.com/boschsensortec/BME68x_SensorAPI
- Revision: `80ea120a8b8ac987d7d79eb68a9ed796736be845`
- Driver version: 4.4.8
- License: BSD-3-Clause, reproduced in LICENSE and source headers.
- Files are unmodified except line endings. Arduino compiles the C driver under src/.
- Default floating-point compensation is used. Do not define BME68X_DO_NOT_USE_FPU for only one translation unit.
- Physical calibration/response verification is separate from compiling this driver.
