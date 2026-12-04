// ============================================================
//  Cancik ayar dosyasi (ORNEK)
//  1) Bu dosyayi kopyala ve adini "config.h" yap.
//  2) Asagidaki degerleri kendi robotuna gore degistir.
//  config.h git'e gonderilmez, yani WiFi sifren gizli kalir.
// ============================================================
#pragma once

// --- WiFi ---
// Robotun baglanacagi WiFi agi (2.4 GHz olmali, ESP32 5 GHz goremez).
#define WIFI_SSID "WIFI_ADI"
#define WIFI_PASS "WIFI_SIFRESI"

// --- OLED ekran ---
// 1.3" ekranlar genelde SH1106 cipli gelir -> 1 birak.
// Ekranda sagda/solda karli cizgiler veya kaymis goruntu varsa 0 yap (SSD1306).
#define OLED_SH1106 1

// --- Guvenlik ---
// Ileri giderken onunde bu mesafeden (mm) yakin bir sey varsa robot durur.
#define STOP_DISTANCE_MM 150

// --- Motor yonleri ---
// "forward" dedigin halde bir teker geri donuyorsa o motorun degerini 1 yap.
// (Kablolari ters takmakla ayni sey, ama lehim gerektirmez.)
#define LEFT_MOTOR_INVERT  0
#define RIGHT_MOTOR_INVERT 0

// --- Hoparlor (MAX98357A I2S amfi + 8 ohm hoparlor) ---
// Hoparlor takili degilse 0 yap; o zaman /play "no_speaker" der.
#define SPEAKER_ENABLED 1
// Ses seviyesi 0-21 arasi. Hoparlor sadece 0.25 W (29 mm), amfi ise 3 W verebilir.
// Hoparlor yanmasin diye ust siniri 8 tuttuk. Ses bozuk/cizirtili gelirse dusur.
#define MAX_VOLUME 8

// --- Gece lambasi (8 LED'li WS2812 cubuk) ---
// LED cubugu takili degilse 0 yap; o zaman /light "no_light" der.
#define LIGHT_ENABLED 1
// En yuksek parlaklik (0-255). Powerbank'i yormamak icin 100'de biraktik.
#define LIGHT_MAX_BRIGHTNESS 100
// Cubuktaki LED sayisi
#define NUM_LEDS 8
// Cancik'in "imza" rengi (zumrut yesili). Acilista ve "signature"/"scan"
// modlarinda bu renk kullanilir. Istersen kendi rengini yaz (0-255).
#define SIGNATURE_R 0
#define SIGNATURE_G 255
#define SIGNATURE_B 110
