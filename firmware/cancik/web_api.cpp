// ============================================================
//  web_api.cpp - HTTP komutlari (port 80)
//
//  Her cevap kucuk bir JSON metnidir, ornek: {"ok":true}
//  Tarayicidaki web sayfalari da kullanabilsin diye her cevaba
//  "Access-Control-Allow-Origin: *" (CORS) basligi ekliyoruz.
//  Not: Hata durumunda da HTTP kodu 200'dur; sonucu JSON'daki "ok" soyler.
// ============================================================
#include "web_api.h"
#include <WiFi.h>
#include <WebServer.h>
#include "pins.h"
#include "motors.h"
#include "distance.h"
#include "eyes.h"
#include "speaker.h"
#include "light.h"

static WebServer server(80);
static bool started = false;

// Hareket icin varsayilanlar ve sinirlar
static const int DEFAULT_SPEED = 180;
static const int DEFAULT_MS = 400;
static const int MAX_MS = 5000;

// JSON cevabi gonder
static void sendJson(const String& json, int code = 200) {
  server.sendHeader("Access-Control-Allow-Origin", "*");
  server.sendHeader("Cache-Control", "no-store");
  server.send(code, "application/json", json);
}

static void sendOk() { sendJson("{\"ok\":true}"); }

static void sendFail(const char* reason) {
  sendJson(String("{\"ok\":false,\"reason\":\"") + reason + "\"}");
}

// Adres parametresini sayiya cevir. Parametre yoksa varsayilan deger.
// Sayi degilse (ornek "abc") false doner.
static bool readIntArg(const char* name, int defaultValue, int& out) {
  if (!server.hasArg(name)) { out = defaultValue; return true; }
  String s = server.arg(name);
  s.trim();
  if (s.length() == 0) return false;
  for (unsigned i = 0; i < s.length(); i++) {
    char c = s[i];
    if (!(isdigit(c) || (i == 0 && c == '-'))) return false;
  }
  if (s.length() > 9) return false;  // cok buyuk sayi
  out = s.toInt();
  return true;
}

// ---------- GET /status ----------
static void handleStatus() {
  char buf[256];
  snprintf(buf, sizeof(buf),
           "{\"distance_mm\":%d,\"moving\":%s,\"mood\":\"%s\",\"look\":\"%s\","
           "\"uptime_ms\":%lu,\"ip\":\"%s\",\"speaking\":%s,\"light\":\"%s\"}",
           distanceMm(),
           motorsIsMoving() ? "true" : "false",
           moodName(eyesShownMood()),
           lookName(eyesLook()),
           (unsigned long)millis(),
           WiFi.localIP().toString().c_str(),
           speakerIsPlaying() ? "true" : "false",
           lightModeName(lightGetMode()));
  sendJson(buf);
}

// ---------- GET /move?dir=...&speed=...&ms=... ----------
static void handleMove() {
  MoveDir dir;
  if (!server.hasArg("dir") || !moveDirFromName(server.arg("dir"), dir)) {
    sendFail("bad_request");
    return;
  }
  int speed, ms;
  if (!readIntArg("speed", DEFAULT_SPEED, speed) || !readIntArg("ms", DEFAULT_MS, ms)) {
    sendFail("bad_request");
    return;
  }
  speed = constrain(speed, 0, 255);
  ms = constrain(ms, 0, MAX_MS);

  if (dir == MOVE_STOP) {
    motorsStop();
    sendOk();
    return;
  }

  // Ileri gitmeden once: onumuz kapali mi?
  if (dir == MOVE_FORWARD) {
    int d = distanceMm();
    if (d >= 0 && d < STOP_DISTANCE_MM) {
      sendFail("obstacle");
      return;
    }
  }

  motorsStartMove(dir, speed, ms);
  sendOk();
}

// ---------- GET /face?mood=...&look=... ----------
static void handleFace() {
  Mood mood;
  Look look;
  bool hasMood = server.hasArg("mood");
  bool hasLook = server.hasArg("look");
  // Once ikisini de kontrol et, sonra uygula (yarim is yapmayalim)
  if ((hasMood && !moodFromName(server.arg("mood"), mood)) ||
      (hasLook && !lookFromName(server.arg("look"), look))) {
    sendFail("bad_request");
    return;
  }
  if (hasMood) eyesSetMood(mood);
  if (hasLook) eyesSetLook(look);
  sendOk();
}

// ---------- GET /play?url=...&volume=...   veya   /play?stop=1 ----------
static void handlePlay() {
  if (!speakerAvailable()) {
    sendFail("no_speaker");
    return;
  }
  if (server.hasArg("stop")) {
    speakerStop();
    sendOk();
    return;
  }
  String url = server.arg("url");
  url.trim();
  int volume;
  if (url.length() == 0 || !readIntArg("volume", -1, volume)) {
    sendFail("bad_request");
    return;
  }
  if (volume != -1) volume = constrain(volume, 0, MAX_VOLUME);
  if (!speakerPlay(url, volume)) {
    sendFail("play_failed");  // adrese baglanilamadi
    return;
  }
  sendOk();
}

// ---------- GET /light?mode=...&r=&g=&b=&brightness=... ----------
static void handleLight() {
  if (!lightAvailable()) {
    sendFail("no_light");
    return;
  }
  LightMode mode = lightGetMode();
  if (server.hasArg("mode") && !lightModeFromName(server.arg("mode"), mode)) {
    sendFail("bad_request");
    return;
  }
  int r, g, b, brightness;
  if (!readIntArg("r", 0, r) || !readIntArg("g", 0, g) || !readIntArg("b", 0, b) ||
      !readIntArg("brightness", -1, brightness)) {
    sendFail("bad_request");
    return;
  }
  if (mode == LIGHT_COLOR && (server.hasArg("r") || server.hasArg("g") || server.hasArg("b"))) {
    lightSetColor(r, g, b);
  }
  if (brightness != -1) lightSetBrightness(brightness);  // en fazla LIGHT_MAX_BRIGHTNESS
  if (server.hasArg("mode")) lightSetMode(mode);
  sendJson(String("{\"ok\":true,\"light\":\"") + lightModeName(lightGetMode()) + "\"}");
}

static void handleNotFound() {
  sendJson("{\"ok\":false,\"reason\":\"not_found\"}", 404);
}

void webApiBegin() {
  if (started) return;
  server.on("/status", HTTP_GET, handleStatus);
  server.on("/move", HTTP_GET, handleMove);
  server.on("/face", HTTP_GET, handleFace);
  server.on("/play", HTTP_GET, handlePlay);
  server.on("/light", HTTP_GET, handleLight);
  server.onNotFound(handleNotFound);
  server.begin();
  started = true;
  Serial.println("[web] Komut sunucusu 80 portunda calisiyor.");
}

void webApiHandle() {
  if (started) server.handleClient();
}
