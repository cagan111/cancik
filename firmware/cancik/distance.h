// ============================================================
//  distance.h - VL53L0X lazer mesafe sensoru
// ============================================================
#pragma once
#include <Arduino.h>

// setup() icinde, Wire.begin() SONRASI cagir. Sensor bulunursa true.
bool distanceBegin();

// loop() icinde surekli cagir. Beklemez: yeni olcum hazirsa okur, degilse gecer.
void distanceUpdate();

// Son gecerli mesafe (mm). Gecerli olcum yoksa -1.
int distanceMm();
