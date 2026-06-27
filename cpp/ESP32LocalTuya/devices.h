#ifndef DEVICES_H
#define DEVICES_H

#include <Arduino.h>
#include <stddef.h>

constexpr int DEFAULT_RELAY_DPS = 1;
constexpr int DEFAULT_PORT = 6668;
constexpr float DEFAULT_VERSION = 3.4f;

struct TuyaDeviceConfig {
  const char *keyName;
  const char *name;
  const char *id;
  const char *ip;
  const char *localKey;
  float version;
  int relayDps;
  int port;
};

constexpr TuyaDeviceConfig OFFICE_LIGHTS = {
    "OFFICE_LIGHTS",
    "office lights",
    "eb6cab623b6303cfb10ci4",
    "192.168.0.38",
    "maI~5hxnq)Np4Jhk",
    3.4f,
    DEFAULT_RELAY_DPS,
    DEFAULT_PORT,
};

constexpr TuyaDeviceConfig YARD_WATER_VALVE = {
    "YARD_WATER_VALVE",
    "yard water valve",
    "eb2a82edf65ab8a2efzo2j",
    "192.168.0.183",
    "wm>lj0W1HG5&q't2",
    3.4f,
    DEFAULT_RELAY_DPS,
    DEFAULT_PORT,
};

constexpr TuyaDeviceConfig BUG_TRAP = {
    "BUG_TRAP",
    "bug trap",
    "eb1809d281844cd020axh8",
    "192.168.0.97",
    "ipw=wIbR7md]a<iP",
    3.4f,
    DEFAULT_RELAY_DPS,
    DEFAULT_PORT,
};

constexpr TuyaDeviceConfig POOL_LIGHTS = {
    "POOL_LIGHTS",
    "Pool lights",
    "ebec7e96a82452a3ceymmj",
    "192.168.0.81",
    "]/rsFaM3Pk;|['2u",
    3.4f,
    DEFAULT_RELAY_DPS,
    DEFAULT_PORT,
};

constexpr TuyaDeviceConfig PRINTER_3D = {
    "PRINTER_3D",
    "3d printer",
    "eb2a8163503a8202a7flup",
    "192.168.0.188",
    "r`i:TO4B(?EvFUo]",
    3.4f,
    DEFAULT_RELAY_DPS,
    DEFAULT_PORT,
};

constexpr TuyaDeviceConfig PORCH_LIGHTS = {
    "PORCH_LIGHTS",
    "porch lights",
    "eb4ce53bc199351f15lk76",
    "192.168.0.31",
    "e4h}}{0V=s[6v5j-",
    3.5f,
    DEFAULT_RELAY_DPS,
    DEFAULT_PORT,
};

constexpr TuyaDeviceConfig BEDROOM_LIGHTS = {
    "BEDROOM_LIGHTS",
    "bedroom lights",
    "eb11647aa823dec51aqn5k",
    "192.168.0.120",
    "i@Ao#z6DIIFuaM@n",
    3.5f,
    DEFAULT_RELAY_DPS,
    DEFAULT_PORT,
};

constexpr const TuyaDeviceConfig *DEVICES[] = {
    &OFFICE_LIGHTS,
    &YARD_WATER_VALVE,
    &BUG_TRAP,
    &POOL_LIGHTS,
    &PRINTER_3D,
    &PORCH_LIGHTS,
    &BEDROOM_LIGHTS,
};

constexpr size_t DEVICE_COUNT = sizeof(DEVICES) / sizeof(DEVICES[0]);

#endif
