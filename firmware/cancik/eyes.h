// ============================================================
//  eyes.h - OLED ekrandaki hareketli gozler
// ============================================================
#pragma once
#include <Arduino.h>

enum Mood {
  MOOD_NEUTRAL,
  MOOD_HAPPY,
  MOOD_SAD,
  MOOD_SURPRISED,
  MOOD_SLEEPY,
  MOOD_THINKING,
  MOOD_COUNT
};

enum Look {
  LOOK_CENTER,
  LOOK_LEFT,
  LOOK_RIGHT,
  LOOK_UP,
  LOOK_DOWN,
  LOOK_COUNT
};

// setup() icinde, Wire.begin() SONRASI cagir. Ekran bulunursa true.
bool eyesBegin();

// loop() icinde surekli cagir. Kendi zamanlamasini kendisi yapar (~25 kare/sn).
void eyesUpdate();

void eyesSetMood(Mood m);              // kalici ruh hali
void eyesSetLook(Look l);              // bakis yonu
void eyesFlashMood(Mood m, uint32_t ms);  // kisa sureligine baska yuz, sonra eskiye don
void eyesSetTalking(bool talking);     // konusurken gozler ziplar, agiz kipirdar

Mood eyesShownMood();   // su an ekranda gorunen ruh hali
Look eyesLook();

// Sol ust kosede kucuk yazi (ornek "WiFi..."). Bos yazi ("") gizler.
void eyesSetCornerText(const char* text);
// Gozler yerine tam ekran yazi goster (ornek IP adresi), ms kadar.
void eyesShowMessage(const char* title, const char* text, uint32_t ms);

// Yazi <-> enum cevirileri (web API icin)
const char* moodName(Mood m);
const char* lookName(Look l);
bool moodFromName(const String& name, Mood& out);
bool lookFromName(const String& name, Look& out);
