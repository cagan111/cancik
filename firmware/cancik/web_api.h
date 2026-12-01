// ============================================================
//  web_api.h - 80 numarali porttaki komut sunucusu
//  Python "beyin" programi robotu bu adreslerle yonetir:
//    /status  /move  /face  /play  /light
// ============================================================
#pragma once
#include <Arduino.h>

// WiFi baglandiktan sonra bir kez cagir.
void webApiBegin();

// loop() icinde surekli cagir (gelen istekleri cevaplar).
void webApiHandle();
