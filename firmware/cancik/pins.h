// ============================================================
//  pins.h - Hangi kablo hangi pine bagli? Hepsi burada.
//  Ayrica config.h dosyasini da buradan iceri aliyoruz.
// ============================================================
#pragma once
#include <Arduino.h>

// config.h yoksa anlasilir bir hata verelim.
#if __has_include("config.h")
#include "config.h"
#else
#error "config.h bulunamadi! config.example.h dosyasini kopyalayip adini config.h yap, sonra WiFi bilgilerini yaz."
#endif

// Eski bir config.h kullaniliyorsa eksik ayarlara varsayilan deger verelim.
#ifndef SPEAKER_ENABLED
#define SPEAKER_ENABLED 0
#endif
#ifndef MAX_VOLUME
#define MAX_VOLUME 12
#endif
#ifndef LIGHT_ENABLED
#define LIGHT_ENABLED 0
#endif
#ifndef LIGHT_MAX_BRIGHTNESS
#define LIGHT_MAX_BRIGHTNESS 100
#endif
#ifndef NUM_LEDS
#define NUM_LEDS 8
#endif
#ifndef SIGNATURE_R
#define SIGNATURE_R 0
#define SIGNATURE_G 255
#define SIGNATURE_B 110
#endif

// --- DRV8833 motor surucu ---
// Sol motor: AIN1 / AIN2,  Sag motor: BIN1 / BIN2
static const uint8_t PIN_LEFT_IN1  = D0;  // GPIO1
static const uint8_t PIN_LEFT_IN2  = D1;  // GPIO2
static const uint8_t PIN_RIGHT_IN1 = D2;  // GPIO3
static const uint8_t PIN_RIGHT_IN2 = D3;  // GPIO4

// --- I2C hatti (OLED + VL53L0X mesafe sensoru ayni iki kabloyu paylasir) ---
static const uint8_t PIN_SDA = D4;  // GPIO5
static const uint8_t PIN_SCL = D5;  // GPIO6

// --- MAX98357A hoparlor amfisi (I2S) ---
static const uint8_t PIN_I2S_BCLK = D6;  // GPIO43
static const uint8_t PIN_I2S_LRC  = D7;  // GPIO44
static const uint8_t PIN_I2S_DIN  = D8;  // GPIO7 (SD kart kullanilmadigi icin bos)

// --- WS2812 LED cubugu (gece lambasi) ---
// Besleme: XIAO'nun 5V pini. Veri: D9.
// DIKKAT: WS2812 aslinda ~5V'luk veri sinyali ister, XIAO ise 3.3V verir.
// LED'ler titrerse / yanlis renk yanarsa: cubugun 5V beslemesine SERI olarak
// bir 1N4001 diyot koy (LED'lerin VDD'si ~4.3V'a duser, 3.3V veriyi kabul eder)
// ya da araya bir seviye donusturucu (level shifter, ornek 74AHCT125) koy.
static const uint8_t PIN_LED_DATA = D9;  // GPIO8 (SD kart kullanilmadigi icin bos)

// Not: D8/D9/D10 normalde SD kart yuvasiyla ortak; biz SD kart kullanmiyoruz.
// SD karti hic takma! Kamera pinleri camera_server.cpp icinde (Sense kartinda sabit).
