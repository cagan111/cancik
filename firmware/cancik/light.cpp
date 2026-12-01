// ============================================================
//  light.cpp - WS2812 LED cubugu
//
//  Her 20 ms'de bir "su an hangi LED hangi renkte olmali?" diye
//  hesapliyoruz ve degistiyse cubuga gonderiyoruz. delay() yok!
// ============================================================
#include "light.h"
#include "pins.h"
#include "eyes.h"

static const char* const LIGHT_NAMES[LIGHT_MODE_COUNT] = {
  "off", "white", "warm", "color", "mood", "signature", "scan"
};

const char* lightModeName(LightMode mode) {
  return (mode < LIGHT_MODE_COUNT) ? LIGHT_NAMES[mode] : "off";
}

bool lightModeFromName(const String& name, LightMode& out) {
  for (int i = 0; i < LIGHT_MODE_COUNT; i++) {
    if (name == LIGHT_NAMES[i]) { out = (LightMode)i; return true; }
  }
  return false;
}

#if LIGHT_ENABLED
#include <Adafruit_NeoPixel.h>

static Adafruit_NeoPixel strip(NUM_LEDS, PIN_LED_DATA, NEO_GRB + NEO_KHZ800);

static const uint32_t FRAME_MS = 20;          // saniyede 50 kare
static const int BOOT_BRIGHTNESS = 30;        // acilista dusuk parlaklik
static const uint32_t BREATH_MS = 3000;       // imza "nefesi" ~3 saniye
static const uint32_t SCAN_MS = 1600;         // tarayici gidis-donus suresi
static const uint32_t BOOT_ANIM_MS = 900;     // acilis suprulmesi
static const uint32_t FLASH_MS = 400;         // cift parlama toplam suresi

// Renkleri 0.0-1.0 arasi tutuyoruz, hesaplamasi kolay olsun
struct Rgb { float r, g, b; };
static const Rgb SIGNATURE = {SIGNATURE_R / 255.0f, SIGNATURE_G / 255.0f, SIGNATURE_B / 255.0f};

static LightMode mode = LIGHT_SIGNATURE;
static Rgb userColor = {1, 1, 1};
static int brightness = BOOT_BRIGHTNESS;
static Rgb moodColor = {0, 0, 0};   // mood modunda yumusakca degisen renk

static uint32_t lastFrameMs = 0;
static uint32_t bootStartMs = 0;
static bool bootAnimRunning = false;
static uint32_t flashStartMs = 0;
static bool flashRunning = false;

static uint32_t shown[NUM_LEDS];     // en son cubuga gonderilen renkler
static bool firstShow = true;

// Her ruh haline bir renk
static Rgb colorForMood(Mood m) {
  switch (m) {
    case MOOD_HAPPY:     return {1.00f, 0.65f, 0.00f};  // sari-turuncu
    case MOOD_SAD:       return {0.10f, 0.15f, 1.00f};  // koyu mavi
    case MOOD_SURPRISED: return {1.00f, 0.30f, 0.80f};  // pembe
    case MOOD_SLEEPY:    return {0.25f, 0.00f, 0.50f};  // los mor
    case MOOD_THINKING:  return {0.00f, 1.00f, 0.55f};  // camgobegi-yesil
    default:             return {0.15f, 0.55f, 1.00f};  // sakin mavi (neutral)
  }
}

static int levelOf(float v, float bright) {
  int x = (int)lroundf(v * bright * 255.0f);
  return constrain(x, 0, 255);
}

// pixels[i] = renk * seviye (seviye 0..1, parlaklik ayri carpilir)
static void setPixel(int i, const Rgb& c, float level) {
  float bright = brightness / 255.0f;
  strip.setPixelColor(i, levelOf(c.r * level, bright), levelOf(c.g * level, bright),
                      levelOf(c.b * level, bright));
}

static void fillAll(const Rgb& c, float level) {
  for (int i = 0; i < NUM_LEDS; i++) setPixel(i, c, level);
}

// Tarayici: ileri geri kayan parlak nokta + cok hafif zemin isigi
static void drawScan(uint32_t now) {
  float phase = (float)(now % SCAN_MS) / SCAN_MS;          // 0..1
  float tri = phase < 0.5f ? phase * 2 : 2 - phase * 2;    // 0..1..0
  float pos = tri * (NUM_LEDS - 1);
  for (int i = 0; i < NUM_LEDS; i++) {
    float d = fabsf(i - pos);
    float dot = max(0.0f, 1.0f - d / 1.5f);
    setPixel(i, SIGNATURE, 0.06f + 0.94f * dot * dot);
  }
}

// Imza: yavas nefes, asla tamamen sonmez (%25 - %100)
static void drawSignatureBreath(uint32_t now) {
  float phase = (float)(now % BREATH_MS) / BREATH_MS;
  float wave = 0.5f - 0.5f * cosf(phase * 2.0f * PI);  // 0..1..0, yumusak
  fillAll(SIGNATURE, 0.25f + 0.75f * wave);
}

bool lightBegin() {
  strip.begin();
  strip.clear();
  strip.show();
  brightness = min(BOOT_BRIGHTNESS, (int)LIGHT_MAX_BRIGHTNESS);
  mode = LIGHT_SIGNATURE;
  bootStartMs = millis();
  bootAnimRunning = true;
  Serial.println("[isik] LED cubugu hazir.");
  return true;
}

bool lightAvailable() { return true; }

void lightSetMode(LightMode m) {
  if (m < LIGHT_MODE_COUNT) mode = m;
  bootAnimRunning = false;  // kullanici bir sey sectiyse acilis animasyonunu kes
}

void lightSetColor(int r, int g, int b) {
  userColor = {constrain(r, 0, 255) / 255.0f, constrain(g, 0, 255) / 255.0f,
               constrain(b, 0, 255) / 255.0f};
}

void lightSetBrightness(int b) { brightness = constrain(b, 0, (int)LIGHT_MAX_BRIGHTNESS); }

LightMode lightGetMode() { return mode; }

void lightNotifySpeakingStart() {
  // Sadece imza modlarinda (kapaliyken asla yanip sonmesin)
  if (mode == LIGHT_SIGNATURE || mode == LIGHT_SCAN) {
    flashStartMs = millis();
    flashRunning = true;
  }
}

void lightUpdate() {
  uint32_t now = millis();
  if (now - lastFrameMs < FRAME_MS) return;
  lastFrameMs = now;

  // mood rengi her zaman yavasca hedefe kaysin (mod degisince ani sicrama olmasin)
  Rgb target = colorForMood(eyesShownMood());
  moodColor.r += (target.r - moodColor.r) * 0.08f;
  moodColor.g += (target.g - moodColor.g) * 0.08f;
  moodColor.b += (target.b - moodColor.b) * 0.08f;

  if (bootAnimRunning) {
    // Acilis: imza renginde soldan saga bir kez suprul
    uint32_t t = now - bootStartMs;
    if (t >= BOOT_ANIM_MS) {
      bootAnimRunning = false;
    } else {
      float pos = (float)t / BOOT_ANIM_MS * (NUM_LEDS + 2) - 1;
      for (int i = 0; i < NUM_LEDS; i++) {
        float d = pos - i;  // nokta gectikten sonra arkasinda kuyruk birakir
        float lvl = (d >= -1 && d < 0) ? 1 + d : (d >= 0 ? max(0.25f, 1 - d * 0.25f) : 0);
        setPixel(i, SIGNATURE, lvl);
      }
    }
  }

  if (!bootAnimRunning) {
    if (flashRunning && now - flashStartMs >= FLASH_MS) flashRunning = false;

    if (flashRunning) {
      // Cift parlama: acik-kapali-acik-kapali (100 ms'lik dilimler)
      int slice = (now - flashStartMs) / 100;
      fillAll(SIGNATURE, (slice % 2 == 0) ? 1.0f : 0.0f);
    } else {
      switch (mode) {
        case LIGHT_WHITE: fillAll({1.0f, 1.0f, 1.0f}, 1); break;
        case LIGHT_WARM:  fillAll({1.0f, 0.55f, 0.18f}, 1); break;
        case LIGHT_COLOR: fillAll(userColor, 1); break;
        case LIGHT_MOOD: {
          // cok hafif nefes (%85 - %100), sakin dursun
          float wave = 0.5f - 0.5f * cosf((now % 4000) / 4000.0f * 2.0f * PI);
          fillAll(moodColor, 0.85f + 0.15f * wave);
          break;
        }
        case LIGHT_SIGNATURE:
          // Robot "dusunuyorsa" imza isigi otomatik olarak tarayiciya doner
          if (eyesShownMood() == MOOD_THINKING) drawScan(now);
          else drawSignatureBreath(now);
          break;
        case LIGHT_SCAN: drawScan(now); break;
        default: strip.clear(); break;
      }
    }
  }

  // Sadece bir sey degistiyse cubuga gonder
  bool changed = firstShow;
  for (int i = 0; i < NUM_LEDS; i++) {
    uint32_t c = strip.getPixelColor(i);
    if (c != shown[i]) { shown[i] = c; changed = true; }
  }
  if (changed) {
    strip.show();
    firstShow = false;
  }
}

#else  // LIGHT_ENABLED == 0  -> LED cubugu yok, bos fonksiyonlar

bool lightBegin() { return false; }
void lightUpdate() {}
bool lightAvailable() { return false; }
void lightSetMode(LightMode) {}
void lightSetColor(int, int, int) {}
void lightSetBrightness(int) {}
LightMode lightGetMode() { return LIGHT_OFF; }
void lightNotifySpeakingStart() {}

#endif
