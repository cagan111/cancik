// ============================================================
//  motors.h - Tekerleri donduren kod (DRV8833 surucu)
// ============================================================
#pragma once
#include <Arduino.h>

enum MoveDir {
  MOVE_STOP,
  MOVE_FORWARD,
  MOVE_BACKWARD,
  MOVE_LEFT,   // yerinde sola don
  MOVE_RIGHT   // yerinde saga don
};

// setup() icinde bir kez cagir.
void motorsBegin();

// Hareketi baslat: yon, hiz (0-255), sure (ms). Sure bitince kendisi durur.
void motorsStartMove(MoveDir dir, int speed, uint32_t durationMs);

// Hemen dur.
void motorsStop();

// loop() icinde surekli cagir: suresi biten hareketi durdurur.
void motorsUpdate();

bool motorsIsMoving();
bool motorsIsMovingForward();

// Yazidan yone cevir ("forward" -> MOVE_FORWARD). Bilinmeyen yazi icin false.
bool moveDirFromName(const String& name, MoveDir& out);
