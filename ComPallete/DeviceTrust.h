#pragma once
#include <Arduino.h>
#include <ArduinoJson.h>
#include "ReceiptValidation.h"
#include "CaptureMetadata.h"
#include "EnrollmentStore.h"

namespace DeviceTrust {
bool begin();
bool ready();
int site();
bool certificateProof(const char* challenge, const char* mqtt, const char* http, char output[65]);
bool authorizeCertificates(const char* challenge, const char* mqtt, const char* http, const char* signature);
const char* installation();
const char* hardware();
const char* bootNonce();
int64_t nowSeconds();
bool clockValid();
void clockRequest(JsonObject payload);
bool decode(JsonVariantConst frame, JsonDocument& body);
bool applyTime(JsonVariantConst body);
bool sign(JsonDocument& body, JsonObject frame);
bool encodeOperational(JsonDocument& body, String& frame);
bool verifyPersistenceReceipt(JsonVariantConst frame, const Receipts::Identity& expected);
int64_t nowMilliseconds();
Observation::Capture captureEventNow();
Enrollment::Result provision(const char* hexKey = nullptr, const char* gatewayCredential = nullptr);
Enrollment::Result previewWipe();
Enrollment::Result wipe();
void printStatus();
}
