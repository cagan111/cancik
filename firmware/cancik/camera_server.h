// ============================================================
//  camera_server.h - Kamera ve 81 numarali porttaki goruntu sunucusu
//    http://<ip>:81/stream   -> canli video (MJPEG)
//    http://<ip>:81/capture  -> tek bir JPEG fotograf
// ============================================================
#pragma once
#include <Arduino.h>

// Kamerayi baslat. Kamera takili degilse false (robotun geri kalani calismaya devam eder).
bool cameraBegin();

// 81 numarali portta sunucuyu baslat (WiFi baglandiktan sonra cagir).
bool cameraServerBegin();
