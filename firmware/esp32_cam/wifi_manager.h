#pragma once

#include <Arduino.h>
#include <WiFi.h>

class WifiManager {
 public:
  void begin();
  void loop();
  bool isConnected() const;
  IPAddress localIP() const;

 private:
  void startAttempt(uint32_t now);
  uint32_t nextBackoff(uint32_t current) const;

  bool _connecting = false;
  bool _wasConnected = false;
  uint32_t _attemptStartedMs = 0;
  uint32_t _nextAttemptMs = 0;
  uint32_t _backoffMs = 0;
};
