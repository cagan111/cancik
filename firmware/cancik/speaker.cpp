// ============================================================
//  speaker.cpp - ESP32-audioI2S kutuphanesi ile ses calma
//
//  Kutuphane sesi kendi arka plan gorevinde cozer (mp3 -> ses dalgasi).
//  Bizim isimiz sadece loop() icinde audio.loop() cagirmak; o da
//  internetten gelen veriyi kutuphanenin tamponuna doldurur.
// ============================================================
#include "speaker.h"
#include "pins.h"

#if SPEAKER_ENABLED
#include <Audio.h>

static Audio audio;
static bool speakerOk = false;

bool speakerBegin() {
  if (!audio.setPinout(PIN_I2S_BCLK, PIN_I2S_LRC, PIN_I2S_DIN)) {
    Serial.println("[ses] I2S pinleri ayarlanamadi!");
    speakerOk = false;
    return false;
  }
  audio.setVolume(MAX_VOLUME);  // 0-21 arasi
  speakerOk = true;
  Serial.println("[ses] Hoparlor hazir.");
  return true;
}

void speakerUpdate() {
  if (speakerOk) audio.loop();
}

bool speakerAvailable() { return speakerOk; }

bool speakerPlay(const String& url, int volume) {
  if (!speakerOk) return false;
  if (volume >= 0) audio.setVolume(constrain(volume, 0, MAX_VOLUME));
  if (audio.isRunning()) audio.stopSong();  // onceki sesi kes
  Serial.printf("[ses] Caliniyor: %s\n", url.c_str());
  return audio.connecttohost(url.c_str());
}

void speakerStop() {
  if (speakerOk && audio.isRunning()) audio.stopSong();
}

bool speakerIsPlaying() { return speakerOk && audio.isRunning(); }

#else  // SPEAKER_ENABLED == 0 -> hoparlor yok, bos fonksiyonlar

bool speakerBegin() { return false; }
void speakerUpdate() {}
bool speakerAvailable() { return false; }
bool speakerPlay(const String&, int) { return false; }
void speakerStop() {}
bool speakerIsPlaying() { return false; }

#endif
