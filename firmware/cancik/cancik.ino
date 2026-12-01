// ============================================================
//   CANCIK - kucuk hobi robotu  (Hack Club Fabricate)
//   Kart: Seeed Studio XIAO ESP32S3 Sense
//
//   Arduino IDE ayarlari:
//     Tools > Board     : "XIAO_ESP32S3"
//     Tools > PSRAM     : "OPI PSRAM"   (kamera ve ses icin SART!)
//     Kart paketi       : "esp32 by Espressif" en az 3.3.13 (4.0.0 da olur)
//     Kutuphaneler      : ../libraries.txt dosyasina bak
//
//   Ilk kurulum: config.example.h dosyasini kopyala, adini config.h yap,
//   icine WiFi adini ve sifresini yaz.
//
//   Bu dosya "orkestra sefi": her parcayi baslatir ve loop() icinde
//   hepsine sirayla kisaca "senin isin var mi?" diye sorar.
//   Hicbir yerde uzun delay() yok, robot hep tepki verebilir.
// ============================================================
#include <Wire.h>
#include <WiFi.h>
#include <ESPmDNS.h>

#include "pins.h"           // pinler + config.h
#include "motors.h"
#include "distance.h"
#include "eyes.h"
#include "camera_server.h"
#include "web_api.h"
#include "speaker.h"
#include "light.h"

static const char* HOSTNAME = "cancik";          // -> http://cancik.local
static const uint32_t SURPRISE_MS = 1500;        // engel gorunce sasirma suresi
static const uint32_t SHOW_IP_MS = 3000;         // baglaninca IP'yi gosterme suresi

static bool wasConnected = false;
static bool serversStarted = false;
static bool wasSpeaking = false;

// WiFi baglandiginda bir kez calisir
static void onWifiConnected() {
  String ip = WiFi.localIP().toString();
  Serial.println();
  Serial.println("=================================");
  Serial.print("WiFi baglandi! IP adresi: ");
  Serial.println(ip);
  Serial.println("Komutlar : http://" + ip + "/status");
  Serial.println("Kamera   : http://" + ip + ":81/stream");
  Serial.println("=================================");

  eyesSetCornerText("");
  eyesShowMessage("WiFi OK", ip.c_str(), SHOW_IP_MS);

  if (!serversStarted) {
    webApiBegin();
    cameraServerBegin();
    if (MDNS.begin(HOSTNAME)) {
      MDNS.addService("http", "tcp", 80);
      Serial.println("mDNS: http://cancik.local");
    } else {
      Serial.println("mDNS baslatilamadi (onemli degil, IP ile baglan).");
    }
    serversStarted = true;
  }
}

void setup() {
  Serial.begin(115200);
  delay(300);  // USB seri port acilsin diye kisa bekleme (sadece acilista)
  Serial.println("\nCancik uyaniyor...");

  // 1) Motorlar: once durdur, robot kendi kendine kacmasin
  motorsBegin();

  // 2) I2C hatti (OLED + mesafe sensoru)
  Wire.begin(PIN_SDA, PIN_SCL);
  Wire.setClock(400000);
  eyesBegin();
  distanceBegin();

  // 3) Isik, ses, kamera
  lightBegin();
  speakerBegin();
  cameraBegin();

  // 4) WiFi: baglanmayi baslat ama BEKLEME. loop() takip edecek.
  WiFi.mode(WIFI_STA);
  WiFi.setHostname(HOSTNAME);
  WiFi.setSleep(false);          // video ve ses daha akici olur
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  eyesSetCornerText("WiFi...");
  Serial.printf("WiFi'ya baglaniliyor: %s\n", WIFI_SSID);
}

void loop() {
  // --- WiFi durumu ---
  bool connected = (WiFi.status() == WL_CONNECTED);
  if (connected && !wasConnected) onWifiConnected();
  if (!connected && wasConnected) {
    Serial.println("WiFi koptu, tekrar baglaniliyor...");
    eyesSetCornerText("WiFi...");
  }
  wasConnected = connected;

  // --- Gelen HTTP komutlari ---
  webApiHandle();

  // --- Sensor ve motorlar ---
  distanceUpdate();
  motorsUpdate();

  // --- GUVENLIK REFLEKSI: ileri giderken onumuz kapandiysa hemen dur! ---
  int d = distanceMm();
  if (motorsIsMovingForward() && d >= 0 && d < STOP_DISTANCE_MM) {
    motorsStop();
    eyesFlashMood(MOOD_SURPRISED, SURPRISE_MS);  // sonra eski yuze doner
    Serial.printf("ENGEL! %d mm - durdum.\n", d);
  }

  // --- Ses ---
  speakerUpdate();
  bool speaking = speakerIsPlaying();
  if (speaking && !wasSpeaking) lightNotifySpeakingStart();  // konusma basladi
  wasSpeaking = speaking;
  eyesSetTalking(speaking);

  // --- Isik ve yuz (en son: ekran cizimi biraz zaman alir) ---
  lightUpdate();
  eyesUpdate();
}
