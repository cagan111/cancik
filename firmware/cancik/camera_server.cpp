// ============================================================
//  camera_server.cpp - Kamera + 81 numarali port sunucusu
//
//  Not: Burada Arduino'nun WebServer'i yerine ESP32'nin kendi
//  "esp_http_server"ini kullaniyoruz, cunku video akisi icin daha hizli.
//  Her /stream izleyicisi kendi gorevinde (task) calisir; boylece
//  biri video izlerken /capture yine cevap verebilir.
// ============================================================
#include "camera_server.h"
#include <atomic>
#include "esp_camera.h"
#include "esp_http_server.h"

// --- XIAO ESP32S3 Sense kamera pinleri ---
// (Seeed / Espressif camera_pins.h -> CAMERA_MODEL_XIAO_ESP32S3 ile ayni)
#define PWDN_GPIO_NUM  -1
#define RESET_GPIO_NUM -1
#define XCLK_GPIO_NUM  10
#define SIOD_GPIO_NUM  40
#define SIOC_GPIO_NUM  39
#define Y9_GPIO_NUM    48
#define Y8_GPIO_NUM    11
#define Y7_GPIO_NUM    12
#define Y6_GPIO_NUM    14
#define Y5_GPIO_NUM    16
#define Y4_GPIO_NUM    18
#define Y3_GPIO_NUM    17
#define Y2_GPIO_NUM    15
#define VSYNC_GPIO_NUM 38
#define HREF_GPIO_NUM  47
#define PCLK_GPIO_NUM  13

static bool cameraOk = false;
static httpd_handle_t camServer = nullptr;

static const int MAX_STREAMS = 2;           // ayni anda en fazla 2 video izleyici
static std::atomic<int> activeStreams(0);

// MJPEG akisi: her kare "--sinir" + baslik + JPEG olarak gonderilir
#define PART_BOUNDARY "cancikframe"
static const char* STREAM_CONTENT_TYPE = "multipart/x-mixed-replace;boundary=" PART_BOUNDARY;
static const char* STREAM_BOUNDARY = "\r\n--" PART_BOUNDARY "\r\n";
static const char* STREAM_PART = "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n";

bool cameraBegin() {
  camera_config_t config = {};
  config.ledc_channel = LEDC_CHANNEL_7;  // motorlarla cakismasin diye son kanal
  config.ledc_timer = LEDC_TIMER_3;      // ve son zamanlayici
  config.pin_d0 = Y2_GPIO_NUM;
  config.pin_d1 = Y3_GPIO_NUM;
  config.pin_d2 = Y4_GPIO_NUM;
  config.pin_d3 = Y5_GPIO_NUM;
  config.pin_d4 = Y6_GPIO_NUM;
  config.pin_d5 = Y7_GPIO_NUM;
  config.pin_d6 = Y8_GPIO_NUM;
  config.pin_d7 = Y9_GPIO_NUM;
  config.pin_xclk = XCLK_GPIO_NUM;
  config.pin_pclk = PCLK_GPIO_NUM;
  config.pin_vsync = VSYNC_GPIO_NUM;
  config.pin_href = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn = PWDN_GPIO_NUM;
  config.pin_reset = RESET_GPIO_NUM;
  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;   // dogrudan JPEG: hizli ve kucuk
  config.frame_size = FRAMESIZE_QVGA;     // 320x240
  config.jpeg_quality = 12;               // 0-63, kucuk sayi = daha kaliteli
  config.fb_count = 2;
  config.fb_location = CAMERA_FB_IN_PSRAM;
  config.grab_mode = CAMERA_GRAB_LATEST;  // hep en yeni kareyi al

  if (!psramFound()) {
    // PSRAM yoksa (Tools > PSRAM > "OPI PSRAM" secilmemis olabilir) idare et
    Serial.println("[kamera] UYARI: PSRAM yok! Arduino IDE'de Tools > PSRAM > OPI PSRAM sec.");
    config.fb_location = CAMERA_FB_IN_DRAM;
    config.fb_count = 1;
    config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
  }

  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("[kamera] Baslatilamadi (hata 0x%x). Kamera modulu takili mi?\n", err);
    cameraOk = false;
    return false;
  }

  // Bazi XIAO Sense kartlarinda OV3660 var: goruntuyu duzelt
  sensor_t* s = esp_camera_sensor_get();
  if (s && s->id.PID == OV3660_PID) {
    s->set_vflip(s, 1);
    s->set_brightness(s, 1);
    s->set_saturation(s, -2);
  }

  cameraOk = true;
  Serial.println("[kamera] Hazir.");
  return true;
}

// ---------- /capture : tek fotograf ----------
static esp_err_t captureHandler(httpd_req_t* req) {
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  if (!cameraOk) {
    httpd_resp_set_status(req, "503 Service Unavailable");
    return httpd_resp_sendstr(req, "camera not available");
  }

  camera_fb_t* fb = esp_camera_fb_get();
  if (!fb) {
    httpd_resp_set_status(req, "503 Service Unavailable");
    return httpd_resp_sendstr(req, "camera capture failed");
  }

  httpd_resp_set_type(req, "image/jpeg");
  httpd_resp_set_hdr(req, "Content-Disposition", "inline; filename=capture.jpg");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");
  esp_err_t res = httpd_resp_send(req, (const char*)fb->buf, fb->len);
  esp_camera_fb_return(fb);  // kare tamponunu kameraya geri ver (unutma!)
  return res;
}

// ---------- /stream : canli video ----------
// Bu gorev, bir izleyiciye baglanti kopana kadar kare gonderir.
static void streamTask(void* arg) {
  httpd_req_t* req = (httpd_req_t*)arg;
  char partHeader[64];

  httpd_resp_set_type(req, STREAM_CONTENT_TYPE);
  httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
  httpd_resp_set_hdr(req, "Cache-Control", "no-store");

  while (true) {
    camera_fb_t* fb = esp_camera_fb_get();
    if (!fb) {
      vTaskDelay(pdMS_TO_TICKS(50));
      continue;
    }
    size_t hlen = snprintf(partHeader, sizeof(partHeader), STREAM_PART, (unsigned)fb->len);
    esp_err_t res = httpd_resp_send_chunk(req, STREAM_BOUNDARY, strlen(STREAM_BOUNDARY));
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, partHeader, hlen);
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, (const char*)fb->buf, fb->len);
    esp_camera_fb_return(fb);
    if (res != ESP_OK) break;  // izleyici sayfayi kapatti
    vTaskDelay(1);             // diger islere de nefes aldir
  }

  httpd_req_async_handler_complete(req);
  activeStreams--;
  vTaskDelete(nullptr);
}

static esp_err_t streamHandler(httpd_req_t* req) {
  if (!cameraOk) {
    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
    httpd_resp_set_status(req, "503 Service Unavailable");
    return httpd_resp_sendstr(req, "camera not available");
  }
  if (activeStreams >= MAX_STREAMS) {
    httpd_resp_set_hdr(req, "Access-Control-Allow-Origin", "*");
    httpd_resp_set_status(req, "503 Service Unavailable");
    return httpd_resp_sendstr(req, "too many viewers");
  }

  // Istegi ayri bir goreve devret, sunucu baska isteklere bakabilsin
  httpd_req_t* asyncReq = nullptr;
  if (httpd_req_async_handler_begin(req, &asyncReq) != ESP_OK) {
    return httpd_resp_send_500(req);
  }
  activeStreams++;
  if (xTaskCreate(streamTask, "cam_stream", 6144, asyncReq, 5, nullptr) != pdPASS) {
    activeStreams--;
    httpd_req_async_handler_complete(asyncReq);
    return ESP_FAIL;
  }
  return ESP_OK;
}

bool cameraServerBegin() {
  if (camServer) return true;  // zaten calisiyor

  httpd_config_t config = HTTPD_DEFAULT_CONFIG();
  config.server_port = 81;
  config.ctrl_port = 32769;
  config.max_open_sockets = 6;
  config.lru_purge_enable = true;  // eski baglantilar yer kaplamasin

  if (httpd_start(&camServer, &config) != ESP_OK) {
    Serial.println("[kamera] 81 portunda sunucu baslatilamadi.");
    camServer = nullptr;
    return false;
  }

  httpd_uri_t streamUri = {};
  streamUri.uri = "/stream";
  streamUri.method = HTTP_GET;
  streamUri.handler = streamHandler;
  httpd_register_uri_handler(camServer, &streamUri);

  httpd_uri_t captureUri = {};
  captureUri.uri = "/capture";
  captureUri.method = HTTP_GET;
  captureUri.handler = captureHandler;
  httpd_register_uri_handler(camServer, &captureUri);

  Serial.println("[kamera] Sunucu 81 portunda calisiyor (/stream, /capture).");
  return true;
}
