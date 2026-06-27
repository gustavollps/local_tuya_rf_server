#include <Arduino.h>
#include <HTTPClient.h>
#include <RCSwitch.h>
#include <WiFi.h>

// Fill these in before flashing.
constexpr const char *WIFI_SSID = "TijoloBaiano_2G";
constexpr const char *WIFI_PASSWORD = "60259943";

// Initial Tuya HTTP server IP. The sketch will rescan the LAN if health checks fail.
constexpr const char *DEFAULT_TUYA_SERVER_HOST = "192.168.0.253";
constexpr uint16_t TUYA_SERVER_PORT = 8080;

// RF receiver data pin. GPIO 27 is a common safe input on ESP32 dev boards.
constexpr uint8_t RF_RECEIVER_PIN = 15;

constexpr unsigned long WIFI_CONNECT_TIMEOUT_MS = 20000;
constexpr unsigned long WIFI_RETRY_INTERVAL_MS = 10000;
constexpr unsigned long HTTP_TIMEOUT_MS = 1500;
constexpr unsigned long HEALTH_PING_INTERVAL_MS = 10000;
constexpr unsigned long HEALTH_PING_TIMEOUT_MS = 1000;
constexpr unsigned long HEALTH_SCAN_TIMEOUT_MS = 200;
constexpr uint8_t MAX_CONSECUTIVE_HEALTH_FAILURES = 5;
constexpr unsigned long RF_DEBOUNCE_MS = 700;
constexpr unsigned long RF_SEND_RETRY_INTERVAL_MS = 2000;
constexpr size_t MAX_PENDING_RF_CODES = 32;
constexpr uint8_t MAX_RF_SEND_RETRIES = 3;
constexpr TickType_t RF_TASK_DELAY_TICKS = pdMS_TO_TICKS(2);
constexpr TickType_t NETWORK_TASK_DELAY_TICKS = pdMS_TO_TICKS(10);

RCSwitch rfReceiver = RCSwitch();
portMUX_TYPE pendingRfMux = portMUX_INITIALIZER_UNLOCKED;

unsigned long lastWifiAttemptMs = 0;
unsigned long lastHealthPingMs = 0;
unsigned long lastRfCode = 0;
unsigned long lastRfHandledMs = 0;
unsigned long nextRfSendAttemptMs = 0;
unsigned long pendingRfCodes[MAX_PENDING_RF_CODES];
uint8_t pendingRfRetryCounts[MAX_PENDING_RF_CODES];
size_t pendingRfCodeCount = 0;
IPAddress tuyaServerIp;
uint8_t consecutiveHealthFailures = 0;

String serverUrl(const char *path) {
  return String("http://") + tuyaServerIp.toString() + ":" + TUYA_SERVER_PORT + path;
}

bool pingHealthAtIp(const IPAddress &ip, unsigned long timeoutMs) {
  HTTPClient http;
  http.setTimeout(timeoutMs);

  const String url = String("http://") + ip.toString() + ":" + TUYA_SERVER_PORT + "/health";
  if (!http.begin(url)) {
    return false;
  }

  const int status = http.GET();
  http.end();

  return status >= 200 && status < 300;
}

void discoverServerIp() {
  if (WiFi.status() != WL_CONNECTED) {
    return;
  }

  Serial.println("Health ping failed 5 times; scanning LAN for Tuya server.");

  const IPAddress candidateIpOriginal1(192, 168, 0, 151);
  const IPAddress candidateIpOriginal2(192, 168, 0, 253);

  boolean ping1 = pingHealthAtIp(candidateIpOriginal1, HEALTH_SCAN_TIMEOUT_MS);
  boolean ping2 = pingHealthAtIp(candidateIpOriginal2, HEALTH_SCAN_TIMEOUT_MS);
  if (ping1) {
    tuyaServerIp = candidateIpOriginal1;
    consecutiveHealthFailures = 0;
    Serial.printf("Tuya server found at %s\n", tuyaServerIp.toString().c_str());
    return;
  }

  if (ping2) {
    tuyaServerIp = candidateIpOriginal2;
    consecutiveHealthFailures = 0;
    Serial.printf("Tuya server found at %s\n", tuyaServerIp.toString().c_str());
    return;
  }

  for (;;) {
    for (uint16_t lastOctet = 255; lastOctet >= 2; --lastOctet) {
      const IPAddress candidateIp(192, 168, 0, lastOctet);
      Serial.printf("Checking %s/health\n", candidateIp.toString().c_str());

      if (pingHealthAtIp(candidateIp, HEALTH_SCAN_TIMEOUT_MS)) {
        tuyaServerIp = candidateIp;
        consecutiveHealthFailures = 0;
        Serial.printf("Tuya server found at %s\n", tuyaServerIp.toString().c_str());
        return;
      }
    }

    if (WiFi.status() != WL_CONNECTED) {
      Serial.println("WiFi lost during scan; waiting for reconnect.");
      return;
    }
  }
}

void connectWifi() {
  if (WiFi.status() == WL_CONNECTED) {
    return;
  }

  Serial.printf("Connecting to WiFi SSID %s\n", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  const unsigned long startedMs = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - startedMs < WIFI_CONNECT_TIMEOUT_MS) {
    delay(250);
    Serial.print('.');
  }
  Serial.println();

  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("WiFi connected. ESP32 IP: ");
    Serial.println(WiFi.localIP());
  } else {
    Serial.println("WiFi connection timed out; will retry in loop.");
  }
}

bool pingServerHealth() {
  if (WiFi.status() != WL_CONNECTED) {
    return false;
  }

  Serial.printf("Sending ping to %s\n", tuyaServerIp.toString().c_str());
  const bool ok = pingHealthAtIp(tuyaServerIp, HEALTH_PING_TIMEOUT_MS);
  if (ok) {
    consecutiveHealthFailures = 0;
    return true;
  }

  consecutiveHealthFailures++;
  Serial.printf("Health ping failed (%u/%u)\n", consecutiveHealthFailures, MAX_CONSECUTIVE_HEALTH_FAILURES);
  if (consecutiveHealthFailures >= MAX_CONSECUTIVE_HEALTH_FAILURES) {
    discoverServerIp();
  }

  return false;
}

void enqueueRfCode(unsigned long rfCode) {
  bool duplicate = false;
  bool droppedOldest = false;

  portENTER_CRITICAL(&pendingRfMux);
  for (size_t i = 0; i < pendingRfCodeCount; ++i) {
    if (pendingRfCodes[i] == rfCode) {
      duplicate = true;
      break;
    }
  }

  if (!duplicate) {
    if (pendingRfCodeCount >= MAX_PENDING_RF_CODES) {
      for (size_t i = 1; i < pendingRfCodeCount; ++i) {
        pendingRfCodes[i - 1] = pendingRfCodes[i];
        pendingRfRetryCounts[i - 1] = pendingRfRetryCounts[i];
      }
      pendingRfCodeCount--;
      droppedOldest = true;
    }

    pendingRfCodes[pendingRfCodeCount] = rfCode;
    pendingRfRetryCounts[pendingRfCodeCount] = 0;
    pendingRfCodeCount++;
    nextRfSendAttemptMs = 0;
  }
  portEXIT_CRITICAL(&pendingRfMux);

  if (duplicate) {
    Serial.printf("RF code %lu is already pending; skipping duplicate.\n", rfCode);
  }
  if (droppedOldest) {
    Serial.println("RF queue full; dropped oldest pending code.");
  }
}

size_t copyPendingRfCodes(unsigned long *codes, size_t maxCount) {
  portENTER_CRITICAL(&pendingRfMux);
  const size_t count = pendingRfCodeCount < maxCount ? pendingRfCodeCount : maxCount;
  for (size_t i = 0; i < count; ++i) {
    codes[i] = pendingRfCodes[i];
  }
  portEXIT_CRITICAL(&pendingRfMux);
  return count;
}

void scheduleRfSendRetry() {
  const unsigned long retryAtMs = millis() + RF_SEND_RETRY_INTERVAL_MS;
  portENTER_CRITICAL(&pendingRfMux);
  nextRfSendAttemptMs = retryAtMs;
  portEXIT_CRITICAL(&pendingRfMux);
}

bool isRfSendDue() {
  const unsigned long nowMs = millis();
  portENTER_CRITICAL(&pendingRfMux);
  const bool due = pendingRfCodeCount > 0 &&
                   (nextRfSendAttemptMs == 0 ||
                    static_cast<long>(nowMs - nextRfSendAttemptMs) >= 0);
  portEXIT_CRITICAL(&pendingRfMux);
  return due;
}

String pendingRfPayload(const unsigned long *codes, size_t count) {
  String payload = "{\"codes\":[";
  for (size_t i = 0; i < count; ++i) {
    if (i > 0) {
      payload += ",";
    }
    payload += String(codes[i]);
  }
  payload += "]}";
  return payload;
}

void removeSentRfCodes(size_t sentCount) {
  portENTER_CRITICAL(&pendingRfMux);
  if (sentCount >= pendingRfCodeCount) {
    pendingRfCodeCount = 0;
    nextRfSendAttemptMs = 0;
    portEXIT_CRITICAL(&pendingRfMux);
    return;
  }

  for (size_t i = sentCount; i < pendingRfCodeCount; ++i) {
    pendingRfCodes[i - sentCount] = pendingRfCodes[i];
    pendingRfRetryCounts[i - sentCount] = pendingRfRetryCounts[i];
  }
  pendingRfCodeCount -= sentCount;
  nextRfSendAttemptMs = 0;
  portEXIT_CRITICAL(&pendingRfMux);
}

void recordRfSendFailure(size_t sentCount) {
  unsigned long droppedCodes[MAX_PENDING_RF_CODES];
  uint8_t droppedRetryCounts[MAX_PENDING_RF_CODES];
  size_t droppedCount = 0;
  const unsigned long retryAtMs = millis() + RF_SEND_RETRY_INTERVAL_MS;

  portENTER_CRITICAL(&pendingRfMux);
  size_t writeIndex = 0;
  for (size_t readIndex = 0; readIndex < pendingRfCodeCount; ++readIndex) {
    bool dropCode = false;
    if (readIndex < sentCount) {
      pendingRfRetryCounts[readIndex]++;
      dropCode = pendingRfRetryCounts[readIndex] > MAX_RF_SEND_RETRIES;
      if (dropCode) {
        droppedCodes[droppedCount] = pendingRfCodes[readIndex];
        droppedRetryCounts[droppedCount] = pendingRfRetryCounts[readIndex];
        droppedCount++;
      }
    }

    if (!dropCode) {
      pendingRfCodes[writeIndex] = pendingRfCodes[readIndex];
      pendingRfRetryCounts[writeIndex] = pendingRfRetryCounts[readIndex];
      writeIndex++;
    }
  }
  pendingRfCodeCount = writeIndex;
  nextRfSendAttemptMs = retryAtMs;
  portEXIT_CRITICAL(&pendingRfMux);

  for (size_t i = 0; i < droppedCount; ++i) {
    Serial.printf(
        "Dropping RF code %lu after %u failed send attempts (%u retries).\n",
        droppedCodes[i],
        droppedRetryCounts[i],
        MAX_RF_SEND_RETRIES);
  }
}

bool sendPendingRfCodes() {
  unsigned long codesToSend[MAX_PENDING_RF_CODES];
  const size_t sendCount = copyPendingRfCodes(codesToSend, MAX_PENDING_RF_CODES);
  if (sendCount == 0) {
    return true;
  }

  if (WiFi.status() != WL_CONNECTED) {
    scheduleRfSendRetry();
    return false;
  }

  const String payload = pendingRfPayload(codesToSend, sendCount);
  const String url = serverUrl("/raw_rf");

  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);

  if (!http.begin(url)) {
    Serial.println("Failed to create HTTP request.");
    recordRfSendFailure(sendCount);
    return false;
  }

  http.addHeader("Content-Type", "application/json");
  const int status = http.POST(payload);
  const String body = http.getString();
  http.end();

  Serial.printf("POST %s (%u RF code(s)) -> HTTP %d\n", url.c_str(), static_cast<unsigned int>(sendCount), status);
  if (body.length() > 0) {
    Serial.println(body);
  }

  if (status >= 200 && status < 300) {
    removeSentRfCodes(sendCount);
    return true;
  }

  recordRfSendFailure(sendCount);
  return false;
}

void handleRfCode(unsigned long rfCode, unsigned int bitLength, unsigned int protocol) {
  const unsigned long nowMs = millis();
  if (rfCode == lastRfCode && nowMs - lastRfHandledMs < RF_DEBOUNCE_MS) {
    return;
  }

  lastRfCode = rfCode;
  lastRfHandledMs = nowMs;

  Serial.printf("RF received: code=%lu bits=%u protocol=%u\n", rfCode, bitLength, protocol);
  enqueueRfCode(rfCode);
}

void rfReceiverTask(void *parameter) {
  (void)parameter;

  for (;;) {
    if (rfReceiver.available()) {
      const unsigned long rfCode = rfReceiver.getReceivedValue();
      const unsigned int bitLength = rfReceiver.getReceivedBitlength();
      const unsigned int protocol = rfReceiver.getReceivedProtocol();
      rfReceiver.resetAvailable();
      handleRfCode(rfCode, bitLength, protocol);
    }
    vTaskDelay(RF_TASK_DELAY_TICKS);
  }
}

void networkTask(void *parameter) {
  (void)parameter;

  connectWifi();
  pingServerHealth();
  lastHealthPingMs = millis();

  for (;;) {
    const unsigned long nowMs = millis();

    if (WiFi.status() != WL_CONNECTED && nowMs - lastWifiAttemptMs > WIFI_RETRY_INTERVAL_MS) {
      lastWifiAttemptMs = nowMs;
      connectWifi();
    }

    if (WiFi.status() == WL_CONNECTED && nowMs - lastHealthPingMs > HEALTH_PING_INTERVAL_MS) {
      lastHealthPingMs = nowMs;
      pingServerHealth();
    }

    if (isRfSendDue()) {
      sendPendingRfCodes();
    }

    vTaskDelay(NETWORK_TASK_DELAY_TICKS);
  }
}

void setup() {
  Serial.begin(115200);
  delay(300);
  tuyaServerIp.fromString(DEFAULT_TUYA_SERVER_HOST);

  Serial.println();
  Serial.println("ESP32 Local Tuya RF bridge starting.");
  Serial.printf("Initial Tuya server target: %s\n", tuyaServerIp.toString().c_str());

  rfReceiver.enableReceive(digitalPinToInterrupt(RF_RECEIVER_PIN));
  Serial.printf("RF receiver listening on GPIO %u\n", RF_RECEIVER_PIN);
  Serial.println("Press each RF button and configure its code binding in app/devices.py on the server.");

  xTaskCreatePinnedToCore(
      rfReceiverTask,
      "rf-receiver",
      4096,
      nullptr,
      3,
      nullptr,
      1);

  xTaskCreatePinnedToCore(
      networkTask,
      "network",
      8192,
      nullptr,
      1,
      nullptr,
      0);
}

void loop() {
  vTaskDelay(pdMS_TO_TICKS(1000));
}
