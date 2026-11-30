#include <Arduino.h>
#include <esp32-hal-psram.h>

#include "camera_manager.h"
#include "config.h"
#include "secrets.h"
#include "uploader.h"
#include "wifi_manager.h"

namespace {

CameraManager camera;
WifiManager wifi;
Uploader uploader;

uint32_t lastCaptureMs = 0;
uint32_t lastCameraAttemptMs = 0;
bool firstCaptureDone = false;
bool cameraAttempted = false;

void captureAndUpload() {
  camera_fb_t* frame = camera.capture();
  if (frame == nullptr) {
    Serial.printf("[SYS] capture failure, free_heap=%lu\n", static_cast<unsigned long>(ESP.getFreeHeap()));
    return;
  }

  UploadResult result = uploader.upload(frame->buf, frame->len);
  camera.release(frame);

  if (!result.success) {
    Serial.printf("[SYS] upload failure, free_heap=%lu\n", static_cast<unsigned long>(ESP.getFreeHeap()));
  }
}

}

void setup() {
  Serial.begin(config::SERIAL_BAUD);
  delay(200);
  Serial.println();
  Serial.println("[BOOT] ESP32-CAM live JPEG uploader");
  Serial.printf("[BOOT] free_heap=%lu psram=%s\n",
                static_cast<unsigned long>(ESP.getFreeHeap()),
                psramFound() ? "yes" : "no");

  if (strcmp(WIFI_SSID, "YOUR_WIFI_SSID") == 0) {
    Serial.println("[BOOT] warning: edit secrets.h and set WIFI_SSID/WIFI_PASSWORD");
  }
  if (strcmp(BACKEND_BASE_URL, "http://YOUR_COMPUTER_LAN_IP:8080") == 0) {
    Serial.println("[BOOT] warning: edit secrets.h and set BACKEND_BASE_URL");
  }

  wifi.begin();
  uploader.begin();
}

void loop() {
  wifi.loop();
  uploader.loop();

  uint32_t now = millis();

  if (!camera.isReady()) {
    if (!cameraAttempted || static_cast<uint32_t>(now - lastCameraAttemptMs) >= config::CAMERA_RETRY_MS) {
      cameraAttempted = true;
      lastCameraAttemptMs = now;
      camera.init();
    }
    return;
  }

  if (!wifi.isConnected()) {
    return;
  }

  if (!firstCaptureDone || static_cast<uint32_t>(now - lastCaptureMs) >= config::CAPTURE_INTERVAL_MS) {
    captureAndUpload();
    lastCaptureMs = millis();
    firstCaptureDone = true;
  }
}
