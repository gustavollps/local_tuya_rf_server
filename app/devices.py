from dataclasses import dataclass

DEFAULT_RELAY_DPS = 1
DEFAULT_PORT = 6668
DEFAULT_VERSION = 3.4


@dataclass(frozen=True)
class TuyaDeviceConfig:
    key_name: str
    name: str
    id: str
    ip: str
    local_key: str
    version: float
    relay_dps: int = DEFAULT_RELAY_DPS
    port: int = DEFAULT_PORT


@dataclass(frozen=True)
class RfDeviceBinding:
    label: str
    rf_code: int
    device: TuyaDeviceConfig


OFFICE_LIGHTS = TuyaDeviceConfig(
    key_name="OFFICE_LIGHTS",
    name="office lights",
    id="eb6cab623b6303cfb10ci4",
    ip="192.168.0.39",
    local_key="maI~5hxnq)Np4Jhk",
    version=3.4
)

YARD_WATER_VALVE = TuyaDeviceConfig(
    key_name="YARD_WATER_VALVE",
    name="yard water valve",
    id="eb2a82edf65ab8a2efzo2j",
    ip="192.168.0.184",
    local_key="wm>lj0W1HG5&q't2",
    version=3.4
)

BUG_TRAP = TuyaDeviceConfig(
    key_name="BUG_TRAP",
    name="bug trap",
    id="eb1809d281844cd020axh8",
    ip="192.168.0.98",
    local_key="ipw=wIbR7md]a<iP",
    version=3.4
)

POOL_LIGHTS = TuyaDeviceConfig(
    key_name="POOL_LIGHTS",
    name="Pool lights",
    id="ebec7e96a82452a3ceymmj",
    ip="192.168.0.82",
    local_key="]/rsFaM3Pk;|['2u",
    version=3.4
)

PRINTER_3D = TuyaDeviceConfig(
    key_name="PRINTER_3D",
    name="3d printer",
    id="eb2a8163503a8202a7flup",
    ip="192.168.0.189",
    local_key="r`i:TO4B(?EvFUo]",
    version=3.4
)

PORCH_LIGHTS = TuyaDeviceConfig(
    key_name="PORCH_LIGHTS",
    name="porch lights",
    id="eb4ce53bc199351f15lk76",
    ip="192.168.0.32",
    local_key="e4h}}{0V=s[6v5j-",
    version=3.5
)

BEDROOM_LIGHTS = TuyaDeviceConfig(
    key_name="BEDROOM_LIGHTS",
    name="bedroom lights",
    id="eb11647aa823dec51aqn5k",
    ip="192.168.0.122",
    local_key="i@Ao#z6DIIFuaM@n",
    version=3.5
)

KITCHEN_LIGHTS = TuyaDeviceConfig(
    key_name="KITCHEN_LIGHTS",
    name="kitchen lights",
    id="ebf11e2a8804a232e09xdw",
    ip="192.168.0.224",
    local_key="a8Ls_PfRAsw)U3<u",
    version=3.4
)

LIVING_ROOM_LIGHTS = TuyaDeviceConfig(
    key_name="LIVING_ROOM_LIGHTS",
    name="living room lights",
    id="eb507909d2cddc7beekzs9",
    ip="192.168.0.57",
    local_key="I0aLFeN.Jb^[Fs6f",
    version=3.5
)

DEVICES = [
    OFFICE_LIGHTS,
    YARD_WATER_VALVE,
    BUG_TRAP,
    POOL_LIGHTS,
    PRINTER_3D,
    PORCH_LIGHTS,
    BEDROOM_LIGHTS,
    LIVING_ROOM_LIGHTS,
    KITCHEN_LIGHTS
]

DEVICES_BY_KEY = {device.key_name: device for device in DEVICES}
DEVICES_BY_ID = {device.id: device for device in DEVICES}
DEVICES_BY_NAME = {device.name.lower(): device for device in DEVICES}

# RF button codes sent by ESP32LocalTuya.ino to POST /raw_rf.
# 14395736, 14395732, 14395730
# 3580242, 3580244, 3580248
RF_BUTTON_1 = 3580242
RF_BUTTON_2 = 3580244
RF_BUTTON_3 = 3580248
RF_BUTTON_4 = 14395730
RF_BUTTON_5 = 14395732
RF_BUTTON_6 = 14395736

RF_BINDINGS = [
    RfDeviceBinding("button 1", RF_BUTTON_1, KITCHEN_LIGHTS),
    RfDeviceBinding("button 1", RF_BUTTON_3, LIVING_ROOM_LIGHTS),
    RfDeviceBinding("button 4", RF_BUTTON_5, POOL_LIGHTS),
    RfDeviceBinding("button 6", RF_BUTTON_6, PORCH_LIGHTS)
]

RF_BINDINGS_BY_CODE = {}
for binding in RF_BINDINGS:
    RF_BINDINGS_BY_CODE.setdefault(binding.rf_code, binding)


def find_device(value: str) -> TuyaDeviceConfig | None:
    normalized = value.strip()
    return (
            DEVICES_BY_KEY.get(normalized)
            or DEVICES_BY_ID.get(normalized)
            or DEVICES_BY_NAME.get(normalized.lower())
    )


def find_rf_binding(rf_code: int) -> RfDeviceBinding | None:
    return RF_BINDINGS_BY_CODE.get(rf_code)
