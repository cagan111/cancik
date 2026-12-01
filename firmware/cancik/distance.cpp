// ============================================================
//  distance.cpp - VL53L0X'i "surekli olcum" modunda calistirir.
//  Sensor kendi kendine olcer; biz sadece "yeni olcum hazir mi?"
//  diye bakip hazirsa okuyoruz. Boylece loop() hic beklemez.
// ============================================================
#include "distance.h"
#include <Wire.h>
#include <VL53L0X.h>

static VL53L0X sensor;
static bool     sensorOk = false;
static int      lastMm = -1;
static uint32_t lastReadMs = 0;

// Bu sinirlarin disindaki olcumleri "gecersiz" sayiyoruz.
// (Onunde hicbir sey yoksa sensor 8190 gibi bir sayi dondurur.)
static const int MAX_VALID_MM = 2000;
// Bu kadar suredir yeni olcum gelmediyse eski degere guvenme.
static const uint32_t STALE_MS = 500;

bool distanceBegin() {
  sensor.setBus(&Wire);
  sensor.setTimeout(200);
  if (!sensor.init()) {
    Serial.println("[mesafe] VL53L0X bulunamadi! Kablolari (SDA/SCL/VCC/GND) kontrol et.");
    sensorOk = false;
    return false;
  }
  sensor.startContinuous();  // ara vermeden surekli olc (~33 ms'de bir)
  sensorOk = true;
  Serial.println("[mesafe] VL53L0X hazir.");
  return true;
}

void distanceUpdate() {
  if (!sensorOk) return;

  // Yeni olcum hazir mi? (sensorun "kesme durumu" kaydina bakiyoruz)
  if ((sensor.readReg(VL53L0X::RESULT_INTERRUPT_STATUS) & 0x07) == 0) return;

  // Hazir, o zaman okumak hemen biter.
  uint16_t mm = sensor.readRangeContinuousMillimeters();
  if (sensor.timeoutOccurred() || mm == 0 || mm >= MAX_VALID_MM) {
    lastMm = -1;  // onunde bir sey yok ya da olcum bozuk
  } else {
    lastMm = mm;
  }
  lastReadMs = millis();
}

int distanceMm() {
  if (!sensorOk) return -1;
  if (millis() - lastReadMs > STALE_MS) return -1;  // olcum bayatladi
  return lastMm;
}
