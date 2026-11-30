#include "camera_manager.h"

#include <esp32-hal-psram.h>
#include "config.h"

bool CameraManager::init() {
  if (_ready) {
    return true;
  }

  camera_config_t cameraConfig = {};
  cameraConfig.pin_pwdn = PWDN_GPIO_NUM;
  cameraConfig.pin_reset = RESET_GPIO_NUM;
  cameraConfig.pin_xclk = XCLK_GPIO_NUM;
  cameraConfig.pin_sccb_sda = SIOD_GPIO_NUM;
  cameraConfig.pin_sccb_scl = SIOC_GPIO_NUM;
  cameraConfig.pin_d7 = Y9_GPIO_NUM;
  cameraConfig.pin_d6 = Y8_GPIO_NUM;
  cameraConfig.pin_d5 = Y7_GPIO_NUM;
  cameraConfig.pin_d4 = Y6_GPIO_NUM;
  cameraConfig.pin_d3 = Y5_GPIO_NUM;
  cameraConfig.pin_d2 = Y4_GPIO_NUM;
  cameraConfig.pin_d1 = Y3_GPIO_NUM;
  cameraConfig.pin_d0 = Y2_GPIO_NUM;
  cameraConfig.pin_vsync = VSYNC_GPIO_NUM;
  cameraConfig.pin_href = HREF_GPIO_NUM;
  cameraConfig.pin_pclk = PCLK_GPIO_NUM;
  cameraConfig.xclk_freq_hz = config::XCLK_FREQ_HZ;
  cameraConfig.ledc_timer = LEDC_TIMER_0;
  cameraConfig.ledc_channel = LEDC_CHANNEL_0;
  cameraConfig.pixel_format = PIXFORMAT_JPEG;
  cameraConfig.frame_size = config::FRAME_SIZE;
  cameraConfig.jpeg_quality = config::JPEG_QUALITY;
  cameraConfig.fb_count = config::FB_COUNT;
  cameraConfig.fb_location = psramFound() ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
  cameraConfig.grab_mode = CAMERA_GRAB_LATEST;
  cameraConfig.jpeg_buffer_size = 0;

  Serial.printf("[CAM] init frame_size=%d quality=%d fb_count=%u psram=%s\n",
                static_cast<int>(config::FRAME_SIZE),
                config::JPEG_QUALITY,
                static_cast<unsigned>(config::FB_COUNT),
                psramFound() ? "yes" : "no");

  esp_err_t error = esp_camera_init(&cameraConfig);
  if (error != ESP_OK) {
    Serial.printf("[CAM] init failed: 0x%x %s\n", static_cast<unsigned>(error), esp_err_to_name(error));
    esp_camera_deinit();
    return false;
  }

  sensor_t* sensor = esp_camera_sensor_get();
  if (sensor == nullptr) {
    Serial.println("[CAM] sensor handle unavailable");
    esp_camera_deinit();
    return false;
  }

  int frameSizeResult = sensor->set_framesize(sensor, config::FRAME_SIZE);
  int qualityResult = sensor->set_quality(sensor, config::JPEG_QUALITY);
  if (frameSizeResult != 0) {
    Serial.printf("[CAM] set_framesize warning: result=%d\n", frameSizeResult);
  }
  if (qualityResult != 0) {
    Serial.printf("[CAM] set_quality warning: result=%d\n", qualityResult);
  }

  _ready = true;
  Serial.println("[CAM] ready");
  return true;
}

bool CameraManager::isReady() const {
  return _ready;
}

camera_fb_t* CameraManager::capture() {
  if (!_ready) {
    Serial.println("[CAM] capture skipped: camera not ready");
    return nullptr;
  }

  camera_fb_t* frame = esp_camera_fb_get();
  if (frame == nullptr) {
    Serial.println("[CAM] capture failed: no frame buffer");
    return nullptr;
  }

  if (frame->format != PIXFORMAT_JPEG) {
    Serial.printf("[CAM] unexpected frame format=%d\n", static_cast<int>(frame->format));
    esp_camera_fb_return(frame);
    return nullptr;
  }

  Serial.printf("[CAM] captured %ux%u %u bytes\n",
                static_cast<unsigned>(frame->width),
                static_cast<unsigned>(frame->height),
                static_cast<unsigned>(frame->len));
  return frame;
}

void CameraManager::release(camera_fb_t* fb) {
  if (fb != nullptr) {
    esp_camera_fb_return(fb);
  }
}
