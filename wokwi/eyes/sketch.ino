// ============================================================
//  Cancik GOZ SIMULASYONU (Wokwi)
//  Parcalar gelmeden once robotun yuzunu gormek icin.
//  https://wokwi.com -> yeni ESP32-S3 projesi ac, bu klasordeki
//  sketch.ino, diagram.json ve libraries.txt dosyalarini yapistir.
//
//  Goz kodu, firmware/cancik/eyes.cpp ile AYNIDIR (buraya kopyalandi).
//  Wokwi'de SH1106 olmadigi icin SSD1306 surucusunu kullaniyoruz.
//  Demo: her 3 saniyede bir ruh hali degisir, arada bakis yonu
//  ve "konusma" animasyonu da gosterilir.
// ============================================================
#include <Arduino.h>
#include <Wire.h>
#include <U8g2lib.h>

// Wokwi ESP32-S3 DevKitC-1: OLED SDA -> GPIO8, SCL -> GPIO9
static const uint8_t PIN_SDA = 8;
static const uint8_t PIN_SCL = 9;

static U8G2_SSD1306_128X64_NONAME_F_HW_I2C oled(U8G2_R0, U8X8_PIN_NONE);

// ------------------------------------------------------------
//  eyes.h (firmware'den kopya)
// ------------------------------------------------------------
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

// ------------------------------------------------------------
//  eyes.cpp (firmware'den kopya)
// ------------------------------------------------------------
static const uint8_t OLED_ADDR = 0x3C;  // ekranin I2C adresi
static const int SCREEN_W = 128;
static const int SCREEN_H = 64;
static const uint32_t FRAME_MS = 40;    // 40 ms = saniyede 25 kare

// Gozlerin orta noktalari (ekranin ortasina gore)
static const int EYE_LEFT_X = 38;
static const int EYE_RIGHT_X = 90;
static const int EYE_Y = 32;

// Bir yuz seklini tarif eden sayilar
struct FaceShape {
  float w, h, r;      // goz genisligi, yuksekligi, kose yuvarlakligi
  float dx, dy;       // butun yuzun kaymasi (bakis yonu)
  float scaleL, scaleR;  // sol / sag goz yukseklik carpani
  float happy;        // 0..1  gozun alti kavisli kesilir (mutlu)
  float sad;          // 0..1  gozun ust dis kosesi kapanir (uzgun)
};

static FaceShape current = {36, 36, 8, 0, 0, 1, 1, 0, 0};
static FaceShape target = current;

static Mood baseMood = MOOD_NEUTRAL;   // /face ile secilen ruh hali
static Mood flashMood = MOOD_NEUTRAL;  // gecici ruh hali (ornek: sasirma)
static uint32_t flashUntil = 0;
static Look look = LOOK_CENTER;

static bool oledFound = false;
static uint32_t lastFrameMs = 0;

// Goz kirpma
static uint32_t nextBlinkMs = 0;
static uint32_t blinkStartMs = 0;
static bool blinking = false;
static const uint32_t BLINK_MS = 160;

// Kucuk rastgele goz oynatmalari (canli dursun diye)
static float idleDx = 0, idleDy = 0;
static uint32_t nextIdleMs = 0;

// Konusma animasyonu
static bool talking = false;
static float talkAmount = 0;  // 0..1, yumusak gecis icin

// Yazilar
static char cornerText[24] = "";
static char msgTitle[24] = "";
static char msgText[32] = "";
static uint32_t msgUntil = 0;

// ------------------------------------------------------------
//  Yardimci fonksiyonlar
// ------------------------------------------------------------

// a sayisini b'ye dogru k orani kadar yaklastir (yumusak gecis)
static float approach(float a, float b, float k) { return a + (b - a) * k; }

// Zaman karsilastirmasi (millis() tasmasina karsi guvenli)
static bool timeReached(uint32_t now, uint32_t t) { return (int32_t)(now - t) >= 0; }

Mood eyesShownMood() {
  if (!timeReached(millis(), flashUntil)) return flashMood;
  return baseMood;
}

// Ruh hali + bakis yonunden hedef yuz seklini hesapla
static FaceShape shapeFor(Mood mood, Look lk) {
  FaceShape s = {36, 36, 8, 0, 0, 1, 1, 0, 0};

  // Bakis yonu: butun yuzu kaydir, bakilan taraftaki goz biraz buyusun
  switch (lk) {
    case LOOK_LEFT:  s.dx = -18; s.scaleL = 1.08; s.scaleR = 0.92; break;
    case LOOK_RIGHT: s.dx = 18;  s.scaleL = 0.92; s.scaleR = 1.08; break;
    case LOOK_UP:    s.dy = -10; break;
    case LOOK_DOWN:  s.dy = 10;  break;
    default: break;
  }

  switch (mood) {
    case MOOD_HAPPY:
      s.happy = 1;
      break;
    case MOOD_SAD:
      s.sad = 1;
      s.h = 32;
      s.dy += 4;
      break;
    case MOOD_SURPRISED:  // kocaman gozler
      s.w = 44; s.h = 46; s.r = 12;
      break;
    case MOOD_SLEEPY:     // ince, asagida gozler
      s.w = 38; s.h = 6; s.r = 3;
      s.dy += 8;
      break;
    case MOOD_THINKING:   // yukari-saga bakar, bir goz kisik
      s.w = 32;
      s.dx = 14; s.dy = -10;
      s.scaleL = 0.7; s.scaleR = 1.0;
      break;
    default:
      break;
  }
  return s;
}

// Kutuyu ekranin icine sigdir. Hic gorunmuyorsa false.
static bool clampBox(int& x, int& y, int& w, int& h) {
  if (x < 0) { w += x; x = 0; }
  if (y < 0) { h += y; y = 0; }
  if (x + w > SCREEN_W) w = SCREEN_W - x;
  if (y + h > SCREEN_H) h = SCREEN_H - y;
  return w > 0 && h > 0;
}

// Ekranin disina tasmayan dikey cizgi (renk = o anki cizim rengi)
static void safeVLine(int x, int y0, int y1) {
  if (x < 0 || x >= SCREEN_W) return;
  if (y0 < 0) y0 = 0;
  if (y1 > SCREEN_H - 1) y1 = SCREEN_H - 1;
  if (y1 < y0) return;
  oled.drawVLine(x, y0, y1 - y0 + 1);
}

// Tek bir gozu ciz
static void drawEye(float cx, float cy, float w, float h, bool isLeft) {
  int iw = max(2, (int)lroundf(w));
  int ih = max(2, (int)lroundf(h));
  int x = (int)lroundf(cx - w / 2);
  int y = (int)lroundf(cy - h / 2);
  const int eyeTop = y, eyeBottom = y + ih - 1, eyeLeft = x;
  const int fullW = iw;

  // 1) Beyaz, kosesi yuvarlak dikdortgen
  oled.setDrawColor(1);
  if (clampBox(x, y, iw, ih)) {
    int r = (int)lroundf(current.r);
    int maxR = min(iw, ih) / 2 - 1;
    if (r > maxR) r = maxR;
    if (r > 0) oled.drawRBox(x, y, iw, ih, r);
    else oled.drawBox(x, y, iw, ih);
  }

  // 2) Siyah "maskeler" ile ruh hali ver
  oled.setDrawColor(0);
  for (int i = 0; i < fullW; i++) {
    int col = eyeLeft + i;
    // -1 (sol kenar) ... +1 (sag kenar)
    float t = (fullW > 1) ? (2.0f * i / (fullW - 1) - 1.0f) : 0;

    // Mutlu: gozun altini yukari bombeli bir kavisle kes -> "^ ^"
    if (current.happy > 0.02f) {
      float cut = h * current.happy * (0.6f - 0.3f * t * t);  // ortada derin, kenarda sig
      safeVLine(col, eyeBottom - (int)cut, eyeBottom + 1);
    }

    // Uzgun: ust goz kapagi, dis koseye dogru asagi egik
    if (current.sad > 0.02f) {
      float outer = isLeft ? (1.0f - t) / 2.0f : (1.0f + t) / 2.0f;  // dis kenarda 1
      float lid = (h * 0.45f) * current.sad * outer;
      safeVLine(col, eyeTop - 1, eyeTop + (int)lid);
    }
  }
  oled.setDrawColor(1);
}

// Konusurken gozlerin altinda kipirdayan kucuk agiz
static void drawMouth(uint32_t now, float faceDx) {
  if (talkAmount < 0.05f) return;
  // Iki farkli hizda sinus -> rastgele gibi gorunen agiz acilip kapanmasi
  float open = fabsf(sinf(now * 0.023f)) * (0.55f + 0.45f * sinf(now * 0.0071f));
  int mh = 2 + (int)(6 * open * talkAmount);
  int mw = (int)(10 + 10 * talkAmount);
  int mx = 64 + (int)(faceDx * 0.5f) - mw / 2;
  int my = 58 - mh / 2;
  if (clampBox(mx, my, mw, mh)) {
    int r = min(mw, mh) / 2 - 1;
    if (r > 0) oled.drawRBox(mx, my, mw, mh, r);
    else oled.drawBox(mx, my, mw, mh);
  }
}

// Tam ekran yazi (ornek: IP adresi)
static void drawMessage() {
  oled.setFont(u8g2_font_6x10_tf);
  int tw = oled.getStrWidth(msgTitle);
  oled.drawStr((SCREEN_W - tw) / 2, 22, msgTitle);
  oled.setFont(u8g2_font_7x14B_tf);
  tw = oled.getStrWidth(msgText);
  oled.drawStr(max(0, (SCREEN_W - tw) / 2), 44, msgText);
}

// ------------------------------------------------------------
//  Disariya acik fonksiyonlar
// ------------------------------------------------------------

bool eyesBegin() {
  // Ekran I2C hattinda cevap veriyor mu?
  Wire.beginTransmission(OLED_ADDR);
  oledFound = (Wire.endTransmission() == 0);
  if (!oledFound) {
    Serial.println("[goz] OLED bulunamadi (adres 0x3C). Kablolari kontrol et.");
    return false;
  }
  oled.setBusClock(400000);  // hizli I2C: kareler daha akici
  oled.begin();
  oled.setFontPosBaseline();
  nextBlinkMs = millis() + random(2000, 6000);
  Serial.println("[goz] OLED hazir.");
  return true;
}

void eyesSetMood(Mood m) { if (m < MOOD_COUNT) baseMood = m; }
void eyesSetLook(Look l) { if (l < LOOK_COUNT) look = l; }
Look eyesLook() { return look; }
void eyesSetTalking(bool t) { talking = t; }

void eyesFlashMood(Mood m, uint32_t ms) {
  flashMood = m;
  flashUntil = millis() + ms;
}

void eyesSetCornerText(const char* text) {
  strncpy(cornerText, text ? text : "", sizeof(cornerText) - 1);
  cornerText[sizeof(cornerText) - 1] = '\0';
}

void eyesShowMessage(const char* title, const char* text, uint32_t ms) {
  strncpy(msgTitle, title, sizeof(msgTitle) - 1);
  msgTitle[sizeof(msgTitle) - 1] = '\0';
  strncpy(msgText, text, sizeof(msgText) - 1);
  msgText[sizeof(msgText) - 1] = '\0';
  msgUntil = millis() + ms;
}

void eyesUpdate() {
  uint32_t now = millis();
  if (now - lastFrameMs < FRAME_MS) return;  // daha kare zamani gelmedi
  lastFrameMs = now;

  // --- 1) Hedef sekli hesapla ---
  Mood mood = eyesShownMood();
  target = shapeFor(mood, look);

  // Ara sira kucuk rastgele bakislar (sadece ortaya bakarken)
  if (timeReached(now, nextIdleMs)) {
    bool calm = (look == LOOK_CENTER && mood != MOOD_THINKING && mood != MOOD_SLEEPY);
    idleDx = calm ? random(-4, 5) : 0;
    idleDy = calm ? random(-3, 4) : 0;
    nextIdleMs = now + random(1500, 4000);
  }
  target.dx += idleDx;
  target.dy += idleDy;

  // --- 2) Mevcut sekli hedefe yumusakca yaklastir ---
  const float k = 0.3f;
  current.w = approach(current.w, target.w, k);
  current.h = approach(current.h, target.h, k);
  current.r = approach(current.r, target.r, k);
  current.dx = approach(current.dx, target.dx, k);
  current.dy = approach(current.dy, target.dy, k);
  current.scaleL = approach(current.scaleL, target.scaleL, k);
  current.scaleR = approach(current.scaleR, target.scaleR, k);
  current.happy = approach(current.happy, target.happy, k);
  current.sad = approach(current.sad, target.sad, k);
  talkAmount = approach(talkAmount, talking ? 1.0f : 0.0f, 0.25f);

  // --- 3) Goz kirpma (2-6 saniyede bir) ---
  float blinkOpen = 1.0f;  // 1 = acik, 0 = kapali
  if (!blinking && timeReached(now, nextBlinkMs)) {
    blinking = true;
    blinkStartMs = now;
  }
  if (blinking) {
    uint32_t t = now - blinkStartMs;
    if (t >= BLINK_MS) {
      blinking = false;
      nextBlinkMs = now + random(2000, 6000);
    } else {
      // once kapan, sonra acil: 1 -> 0 -> 1
      blinkOpen = fabsf((float)t - BLINK_MS / 2.0f) / (BLINK_MS / 2.0f);
    }
  }

  if (!oledFound) return;  // ekran yoksa cizmeye ugrasma

  // --- 4) Ciz ---
  oled.clearBuffer();

  if (!timeReached(now, msgUntil)) {
    drawMessage();
  } else {
    // Konusurken gozler hafifce zipplar ve yukari kayar (agiza yer acilir)
    float bounce = talkAmount * (-3.0f + 1.5f * sinf(now * 0.02f));
    float squash = 1.0f - talkAmount * 0.12f * fabsf(sinf(now * 0.023f));
    float cy = EYE_Y + current.dy + bounce;
    float hL = current.h * current.scaleL * blinkOpen * squash;
    float hR = current.h * current.scaleR * blinkOpen * squash;
    drawEye(EYE_LEFT_X + current.dx, cy, current.w, hL, true);
    drawEye(EYE_RIGHT_X + current.dx, cy, current.w, hR, false);
    drawMouth(now, current.dx);

    if (cornerText[0] != '\0') {
      oled.setFont(u8g2_font_5x8_tf);
      int tw = oled.getStrWidth(cornerText);
      oled.setDrawColor(0);
      oled.drawBox(0, 0, tw + 2, 9);  // yazinin arkasi siyah olsun
      oled.setDrawColor(1);
      oled.drawStr(1, 7, cornerText);
    }
  }

  oled.sendBuffer();  // hazirlanan resmi ekrana gonder
}

// ------------------------------------------------------------
//  Yazi <-> enum
// ------------------------------------------------------------
static const char* const MOOD_NAMES[MOOD_COUNT] = {
  "neutral", "happy", "sad", "surprised", "sleepy", "thinking"
};
static const char* const LOOK_NAMES[LOOK_COUNT] = {
  "center", "left", "right", "up", "down"
};

const char* moodName(Mood m) { return (m < MOOD_COUNT) ? MOOD_NAMES[m] : "neutral"; }
const char* lookName(Look l) { return (l < LOOK_COUNT) ? LOOK_NAMES[l] : "center"; }

bool moodFromName(const String& name, Mood& out) {
  for (int i = 0; i < MOOD_COUNT; i++) {
    if (name == MOOD_NAMES[i]) { out = (Mood)i; return true; }
  }
  return false;
}

bool lookFromName(const String& name, Look& out) {
  for (int i = 0; i < LOOK_COUNT; i++) {
    if (name == LOOK_NAMES[i]) { out = (Look)i; return true; }
  }
  return false;
}

// ------------------------------------------------------------
//  DEMO: ruh hallerini sirayla goster
// ------------------------------------------------------------
struct DemoStep {
  Mood mood;
  Look look;
  bool talk;
  const char* label;
};

static const DemoStep STEPS[] = {
  {MOOD_NEUTRAL,   LOOK_CENTER, false, "neutral"},
  {MOOD_NEUTRAL,   LOOK_LEFT,   false, "look left"},
  {MOOD_NEUTRAL,   LOOK_RIGHT,  false, "look right"},
  {MOOD_HAPPY,     LOOK_CENTER, false, "happy"},
  {MOOD_HAPPY,     LOOK_CENTER, true,  "talking"},
  {MOOD_SAD,       LOOK_DOWN,   false, "sad"},
  {MOOD_SURPRISED, LOOK_CENTER, false, "surprised"},
  {MOOD_SLEEPY,    LOOK_CENTER, false, "sleepy"},
  {MOOD_THINKING,  LOOK_CENTER, false, "thinking"},
  {MOOD_NEUTRAL,   LOOK_UP,     false, "look up"},
};
static const int STEP_COUNT = sizeof(STEPS) / sizeof(STEPS[0]);
static const uint32_t STEP_MS = 3000;

static int stepIndex = -1;
static uint32_t nextStepMs = 0;

void setup() {
  Serial.begin(115200);
  Wire.begin(PIN_SDA, PIN_SCL);
  eyesBegin();
  eyesShowMessage("Merhaba!", "Cancik", 1500);  // acilis yazisi
  nextStepMs = millis() + 1500;
}

void loop() {
  uint32_t now = millis();
  if ((int32_t)(now - nextStepMs) >= 0) {
    stepIndex = (stepIndex + 1) % STEP_COUNT;
    const DemoStep& s = STEPS[stepIndex];
    eyesSetMood(s.mood);
    eyesSetLook(s.look);
    eyesSetTalking(s.talk);
    eyesSetCornerText(s.label);  // sol ustte hangi ruh hali oldugunu yaz
    Serial.printf("Ruh hali: %s\n", s.label);
    nextStepMs = now + STEP_MS;
  }
  eyesUpdate();
}
