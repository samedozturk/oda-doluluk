#pragma once

#include <Arduino.h>
#include <WebSocketsClient.h>

struct UploadResult {
  bool success;
  int statusCode;
  uint32_t durationMs;
};

class Uploader {
 public:
  void begin();
  void loop();
  UploadResult upload(uint8_t* data, size_t length);

 private:
  static void onWebSocketEvent(WStype_t type, uint8_t* payload, size_t length);

  WebSocketsClient _webSocket;
  String _host;
  String _path;
  uint16_t _port = 80;
  bool _configured = false;
};
