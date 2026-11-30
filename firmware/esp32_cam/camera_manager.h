#pragma once

#include <Arduino.h>
#include "esp_camera.h"

class CameraManager {
 public:
  bool init();
  bool isReady() const;
  camera_fb_t* capture();
  void release(camera_fb_t* fb);

 private:
  bool _ready = false;
};
