#include "uploader.h"

#include "config.h"
#include "secrets.h"

void Uploader::begin() {
  String url = BACKEND_BASE_URL;
  if (url.startsWith("http://")) {
    url.remove(0, 7);
  } else if (url.startsWith("https://")) {
    Serial.println("[WS] wss/HTTPS is not implemented in this development build");
    url.remove(0, 8);
  }

  int slash = url.indexOf('/');
  if (slash >= 0) {
    url = url.substring(0, slash);
  }
  int colon = url.indexOf(':');
  if (colon >= 0) {
    _host = url.substring(0, colon);
    _port = static_cast<uint16_t>(url.substring(colon + 1).toInt());
  } else {
    _host = url;
    _port = 80;
  }

  char path[160];
  int pathLength = snprintf(path, sizeof(path), config::WS_PATH_TEMPLATE, CAMERA_ID);
  if (pathLength < 0 || pathLength >= static_cast<int>(sizeof(path))) {
    Serial.println("[WS] path too long");
    return;
  }
  _path = path;
  _webSocket.begin(_host.c_str(), _port, _path.c_str());
  _webSocket.onEvent(Uploader::onWebSocketEvent);
  _webSocket.setReconnectInterval(2000);
  _webSocket.enableHeartbeat(15000, 3000, 2);
  _configured = true;
  Serial.printf("[WS] connecting %s:%u%s\n", _host.c_str(), static_cast<unsigned>(_port), _path.c_str());
}

void Uploader::loop() {
  if (_configured) {
    _webSocket.loop();
  }
}

UploadResult Uploader::upload(uint8_t* data, size_t length) {
  UploadResult result = {false, 0, 0};
  if (!_configured || !_webSocket.isConnected()) {
    Serial.println("[WS] not connected; frame skipped");
    result.statusCode = -1002;
    return result;
  }
  uint32_t startedMs = millis();
  result.success = _webSocket.sendBIN(data, length);
  result.statusCode = result.success ? 202 : -1003;
  result.durationMs = millis() - startedMs;
  Serial.printf("[WS] frame %s bytes=%u duration=%lu ms\n",
                result.success ? "sent" : "failed",
                static_cast<unsigned>(length),
                static_cast<unsigned long>(result.durationMs));
  return result;
}

void Uploader::onWebSocketEvent(WStype_t type, uint8_t*, size_t) {
  if (type == WStype_CONNECTED) {
    Serial.println("[WS] connected");
  } else if (type == WStype_DISCONNECTED) {
    Serial.println("[WS] disconnected");
  }
}
