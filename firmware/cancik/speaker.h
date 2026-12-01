// ============================================================
//  speaker.h - MAX98357A I2S amfi + hoparlor
//  Internetteki bir mp3/wav adresini calar (ornek: TTS ile uretilmis ses).
// ============================================================
#pragma once
#include <Arduino.h>

// setup() icinde cagir. SPEAKER_ENABLED 0 ise hicbir sey yapmaz, false doner.
bool speakerBegin();

// loop() icinde surekli cagir: sesi internetten okuyup amfiye besler.
void speakerUpdate();

// Hoparlor config.h'de acik mi?
bool speakerAvailable();

// Adresi calmaya basla. volume: 0-21 (MAX_VOLUME ile sinirlanir), -1 = degistirme.
// Baglanti kurulamazsa false.
bool speakerPlay(const String& url, int volume);

void speakerStop();
bool speakerIsPlaying();
