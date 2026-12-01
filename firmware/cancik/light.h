// ============================================================
//  light.h - WS2812 LED cubugu (gece lambasi + imza isigi)
// ============================================================
#pragma once
#include <Arduino.h>

enum LightMode {
  LIGHT_OFF,
  LIGHT_WHITE,      // beyaz
  LIGHT_WARM,       // yumusak sicak beyaz
  LIGHT_COLOR,      // /light?r=&g=&b= ile secilen renk
  LIGHT_MOOD,       // gozlerdeki ruh haline uyan renk
  LIGHT_SIGNATURE,  // imza renginde yavas "nefes alan" isik
  LIGHT_SCAN,       // imza renginde ileri-geri kayan nokta (bilim kurgu tarayici)
  LIGHT_MODE_COUNT
};

// setup() icinde cagir. Kisa bir acilis animasyonu baslatir.
bool lightBegin();

// loop() icinde surekli cagir (kendi zamanlamasini yapar, beklemez).
void lightUpdate();

// LED cubugu config.h'de acik mi? (LIGHT_ENABLED)
bool lightAvailable();

void lightSetMode(LightMode mode);
void lightSetColor(int r, int g, int b);   // LIGHT_COLOR modu icin
void lightSetBrightness(int brightness);   // 0-255, LIGHT_MAX_BRIGHTNESS ile sinirlanir
LightMode lightGetMode();

// Konusma basladiginda cagir: imza modundaysa iki kez hizlica parlar.
void lightNotifySpeakingStart();

const char* lightModeName(LightMode mode);
bool lightModeFromName(const String& name, LightMode& out);
