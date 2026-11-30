#include "wifi_manager.h"

#include "config.h"
#include "secrets.h"

void WifiManager::begin() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(config::WIFI_POWER_SAVE);
  WiFi.setAutoReconnect(false);

  _backoffMs = config::WIFI_RETRY_MIN_MS;

  if (strlen(WIFI_SSID) == 0 || strcmp(WIFI_SSID, "YOUR_WIFI_SSID") == 0) {
    Serial.println("[WIFI] warning: WIFI_SSID is not configured");
  }

  Serial.printf("[WIFI] connecting to \"%s\"\n", WIFI_SSID);
  startAttempt(millis());
}

void WifiManager::loop() {
  uint32_t now = millis();
  wl_status_t status = WiFi.status();

  if (status == WL_CONNECTED) {
    if (!_wasConnected) {
      _wasConnected = true;
      _connecting = false;
      _backoffMs = config::WIFI_RETRY_MIN_MS;
      Serial.printf("[WIFI] connected ip=%s rssi=%d\n", WiFi.localIP().toString().c_str(), WiFi.RSSI());
    }
    return;
  }

  if (_wasConnected) {
    _wasConnected = false;
    _connecting = false;
    _nextAttemptMs = now;
    _backoffMs = config::WIFI_RETRY_MIN_MS;
    Serial.printf("[WIFI] disconnected status=%d\n", static_cast<int>(status));
  }

  if (_connecting) {
    bool failed = status == WL_NO_SSID_AVAIL || status == WL_CONNECT_FAILED;
    bool timedOut = static_cast<uint32_t>(now - _attemptStartedMs) >= config::WIFI_CONNECT_TIMEOUT_MS;
    if (failed || timedOut) {
      _connecting = false;
      _nextAttemptMs = now + _backoffMs;
      Serial.printf("[WIFI] connect %s status=%d retry_in=%lu ms\n",
                    failed ? "failed" : "timeout",
                    static_cast<int>(status),
                    static_cast<unsigned long>(_backoffMs));
      _backoffMs = nextBackoff(_backoffMs);
    }
    return;
  }

  if (static_cast<int32_t>(now - _nextAttemptMs) >= 0) {
    startAttempt(now);
  }
}

bool WifiManager::isConnected() const {
  return WiFi.status() == WL_CONNECTED;
}

IPAddress WifiManager::localIP() const {
  return WiFi.localIP();
}

void WifiManager::startAttempt(uint32_t now) {
  _connecting = true;
  _attemptStartedMs = now;
  _nextAttemptMs = now + config::WIFI_CONNECT_TIMEOUT_MS;
  Serial.printf("[WIFI] connection attempt, backoff=%lu ms\n", static_cast<unsigned long>(_backoffMs));
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}

uint32_t WifiManager::nextBackoff(uint32_t current) const {
  uint32_t next = current * 2;
  if (next < current || next > config::WIFI_RETRY_MAX_MS) {
    next = config::WIFI_RETRY_MAX_MS;
  }
  return next;
}
