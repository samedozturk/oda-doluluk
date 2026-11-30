#pragma once

#include <Arduino.h>
#include "esp_camera.h"

#ifndef CAMERA_MODEL_AI_THINKER
#define CAMERA_MODEL_AI_THINKER
#endif

#include "camera_pins.h"

namespace config {

constexpr uint32_t SERIAL_BAUD = 115200;

// Live preview target. Uploads are still sequential; the server answers before AI.
constexpr uint32_t CAPTURE_INTERVAL_MS = 250;

constexpr framesize_t FRAME_SIZE = FRAMESIZE_VGA;
constexpr int JPEG_QUALITY = 12;
constexpr int XCLK_FREQ_HZ = 20000000;
constexpr size_t FB_COUNT = 1;

constexpr uint32_t CAMERA_RETRY_MS = 5000;

constexpr uint32_t WIFI_CONNECT_TIMEOUT_MS = 20000;
constexpr bool WIFI_POWER_SAVE = true;
constexpr uint32_t WIFI_RETRY_MIN_MS = 2000;
constexpr uint32_t WIFI_RETRY_MAX_MS = 60000;

constexpr uint32_t UPLOAD_CONNECT_TIMEOUT_MS = 5000;
constexpr uint32_t UPLOAD_TIMEOUT_MS = 10000;
constexpr uint8_t UPLOAD_MAX_ATTEMPTS = 3;
constexpr uint32_t UPLOAD_RETRY_BASE_MS = 1000;
constexpr uint32_t UPLOAD_RETRY_MAX_MS = 8000;

constexpr char WS_PATH_TEMPLATE[] = "/ws/cameras/%s/frames";

}
