// ============================================================
//  motors.cpp - DRV8833 ile iki DC motoru surme
//
//  DRV8833 mantigi (her motor icin 2 giris var):
//    IN1 = PWM, IN2 = LOW  -> ileri (PWM ne kadar buyukse o kadar hizli)
//    IN1 = LOW, IN2 = PWM  -> geri
//    ikisi de LOW          -> motor serbest kalir (durur)
// ============================================================
#include "motors.h"
#include "pins.h"

// PWM ayarlari: 20 kHz (kulak duymaz, motor vizildamaz), 8 bit (0-255)
static const uint32_t PWM_FREQ = 20000;
static const uint8_t  PWM_BITS = 8;

static MoveDir  currentDir = MOVE_STOP;
static bool     moving = false;
static uint32_t moveStartMs = 0;
static uint32_t moveDurationMs = 0;

// Tek bir motoru sur: speed -255 (tam geri) ... +255 (tam ileri)
static void driveOne(uint8_t pinA, uint8_t pinB, int speed, bool invert) {
  if (invert) speed = -speed;
  speed = constrain(speed, -255, 255);
  if (speed > 0) {
    ledcWrite(pinA, speed);
    ledcWrite(pinB, 0);
  } else if (speed < 0) {
    ledcWrite(pinA, 0);
    ledcWrite(pinB, -speed);
  } else {
    ledcWrite(pinA, 0);
    ledcWrite(pinB, 0);
  }
}

// Iki motoru birden sur
static void driveBoth(int left, int right) {
  driveOne(PIN_LEFT_IN1, PIN_LEFT_IN2, left, LEFT_MOTOR_INVERT);
  driveOne(PIN_RIGHT_IN1, PIN_RIGHT_IN2, right, RIGHT_MOTOR_INVERT);
}

void motorsBegin() {
  // Her pini PWM'e bagla (esp32 core v3 API). Kamera kendi PWM'ini
  // kanal 7 / timer 3 uzerinden aliyor, motorlar ilk bos kanallari kullanir.
  ledcAttach(PIN_LEFT_IN1, PWM_FREQ, PWM_BITS);
  ledcAttach(PIN_LEFT_IN2, PWM_FREQ, PWM_BITS);
  ledcAttach(PIN_RIGHT_IN1, PWM_FREQ, PWM_BITS);
  ledcAttach(PIN_RIGHT_IN2, PWM_FREQ, PWM_BITS);
  motorsStop();
}

void motorsStop() {
  driveBoth(0, 0);
  moving = false;
  currentDir = MOVE_STOP;
}

void motorsStartMove(MoveDir dir, int speed, uint32_t durationMs) {
  speed = constrain(speed, 0, 255);
  switch (dir) {
    case MOVE_FORWARD:  driveBoth(speed, speed);   break;
    case MOVE_BACKWARD: driveBoth(-speed, -speed); break;
    case MOVE_LEFT:     driveBoth(-speed, speed);  break;  // sol geri, sag ileri
    case MOVE_RIGHT:    driveBoth(speed, -speed);  break;  // sol ileri, sag geri
    default:            motorsStop();              return;
  }
  currentDir = dir;
  moving = true;
  moveStartMs = millis();
  moveDurationMs = durationMs;
}

void motorsUpdate() {
  // Sure doldu mu? (millis() farki ile bakmak, sayac tasmasinda da dogru calisir)
  if (moving && (millis() - moveStartMs >= moveDurationMs)) {
    motorsStop();
  }
}

bool motorsIsMoving() { return moving; }
bool motorsIsMovingForward() { return moving && currentDir == MOVE_FORWARD; }

bool moveDirFromName(const String& name, MoveDir& out) {
  if (name == "forward")  { out = MOVE_FORWARD;  return true; }
  if (name == "backward") { out = MOVE_BACKWARD; return true; }
  if (name == "left")     { out = MOVE_LEFT;     return true; }
  if (name == "right")    { out = MOVE_RIGHT;    return true; }
  if (name == "stop")     { out = MOVE_STOP;     return true; }
  return false;
}
