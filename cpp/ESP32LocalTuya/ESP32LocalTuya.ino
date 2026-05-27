#include <Arduino.h>
#include <HTTPClient.h>
#include <RCSwitch.h>
#include <WiFi.h>

// Fill these in before flashing.
constexpr const char *WIFI_SSID = "TijoloBaiano_2G";
constexpr const char *WIFI_PASSWORD = "60259943";

// tuya_server.py defaults to port 8080. Use the machine LAN IP running it.
constexpr const char *TUYA_SERVER_HOST = "192.168.0.151";
constexpr uint16_t TUYA_SERVER_PORT = 8080;

// RF receiver data pin. GPIO 27 is a common safe input on ESP32 dev boards.
constexpr uint8_t RF_RECEIVER_PIN = 15;

constexpr unsigned long WIFI_CONNECT_TIMEOUT_MS = 20000;
constexpr unsigned long WIFI_RETRY_INTERVAL_MS = 10000;
constexpr unsigned long HTTP_TIMEOUT_MS = 5000;
constexpr unsigned long HEALTH_PING_INTERVAL_MS = 10000;
constexpr unsigned long HEALTH_PING_TIMEOUT_MS = 500;
constexpr unsigned long RF_DEBOUNCE_MS = 700;

RCSwitch rfReceiver = RCSwitch();

unsigned long lastWifiAttemptMs = 0;
unsigned long lastHealthPingMs = 0;
unsigned long lastRfCode = 0;
unsigned long lastRfHandledMs = 0;
String serverUrl(const char *path) {
  return String("http://") + TUYA_SERVER_HOST + ":" + TUYA_SERVER_PORT + path;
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
  Serial.printf("Sending ping...");
  if (WiFi.status() != WL_CONNECTED) {
    return false;
  }

  HTTPClient http;
  http.setTimeout(HEALTH_PING_TIMEOUT_MS);

  const String url = serverUrl("/health");
  if (!http.begin(url)) {
    Serial.println("Failed to create health ping request.");
    return false;
  }

  const int status = http.GET();
  http.end();

  if (status < 200 || status >= 300) {
    Serial.printf("Health ping failed: HTTP %d\n", status);
    return false;
  }

  return true;
}

bool sendRawRfCode(unsigned long rfCode, unsigned int bitLength, unsigned int protocol) {
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("Skipping RF report because WiFi is disconnected.");
    return false;
  }

  const String url = serverUrl("/raw_rf");

  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);

  if (!http.begin(url)) {
    Serial.println("Failed to create HTTP request.");
    return false;
  }

  http.addHeader("Content-Type", "application/json");
  const String payload = String("{\"code\":") + rfCode +
                         ",\"bits\":" + bitLength +
                         ",\"protocol\":" + protocol + "}";
  const int status = http.POST(payload);
  const String body = http.getString();
  http.end();

  Serial.printf("POST %s -> HTTP %d\n", url.c_str(), status);
  if (body.length() > 0) {
    Serial.println(body);
  }

  return status >= 200 && status < 300;
}

void handleRfCode(unsigned long rfCode, unsigned int bitLength, unsigned int protocol) {
  const unsigned long nowMs = millis();
  if (rfCode == lastRfCode && nowMs - lastRfHandledMs < RF_DEBOUNCE_MS) {
    return;
  }

  lastRfCode = rfCode;
  lastRfHandledMs = nowMs;

  Serial.printf("RF received: code=%lu bits=%u protocol=%u\n", rfCode, bitLength, protocol);
  sendRawRfCode(rfCode, bitLength, protocol);
}

void setup() {
  Serial.begin(115200);
  delay(300);

  Serial.println();
  Serial.println("ESP32 Local Tuya RF bridge starting.");

  connectWifi();
  pingServerHealth();
  lastHealthPingMs = millis();

  rfReceiver.enableReceive(digitalPinToInterrupt(RF_RECEIVER_PIN));
  Serial.printf("RF receiver listening on GPIO %u\n", RF_RECEIVER_PIN);
  Serial.println("Press each RF button and configure its code binding in devices.py on the server.");
}

void loop() {
  if (WiFi.status() != WL_CONNECTED && millis() - lastWifiAttemptMs > WIFI_RETRY_INTERVAL_MS) {
    lastWifiAttemptMs = millis();
    connectWifi();
  }

  if (WiFi.status() == WL_CONNECTED && millis() - lastHealthPingMs > HEALTH_PING_INTERVAL_MS) {
    lastHealthPingMs = millis();
    pingServerHealth();
  }

  if (rfReceiver.available()) {
    handleRfCode(
        rfReceiver.getReceivedValue(),
        rfReceiver.getReceivedBitlength(),
        rfReceiver.getReceivedProtocol());
    rfReceiver.resetAvailable();
  }
}
