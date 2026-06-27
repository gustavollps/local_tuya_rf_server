from dataclasses import dataclass
import tinytuya


@dataclass
class TuyaDeviceConfig:
    key_name: str
    name: str
    id: str
    ip: str
    local_key: str
    version: float


OFFICE_LIGHTS = TuyaDeviceConfig(
    key_name="OFFICE_LIGHTS",
    name="office lights",
    id="eb6cab623b6303cfb10ci4",
    ip="192.168.0.39",
    local_key="maI~5hxnq)Np4Jhk",
    version=3.4
)


class TuyaSwitch:
    def __init__(self, config: TuyaDeviceConfig):
        self.device = tinytuya.OutletDevice(
            dev_id=config.id,
            address=config.ip,
            local_key=config.local_key,
        )
        self.device.set_version(config.version)

    def status(self):
        return self.device.status()

    def on(self):
        return self.device.turn_on()

    def off(self):
        return self.device.turn_off()

    def toggle(self):
        status = self.device.status()

        # DPS 1 is the main relay on almost all Tuya switches
        is_on = status["dps"]["1"]

        if is_on:
            return self.device.turn_off()
        else:
            return self.device.turn_on()


if __name__ == "__main__":
    tinytuya.set_debug(True)

    device = tinytuya.OutletDevice(
        dev_id="eb6cab623b6303cfb10ci4",
        address="192.168.0.39",
        local_key="maI~5hxnq)Np4Jhk"
    )

    device.set_version(3.4)
    device.turn_on()


    # print(device.status())
    #
    # print(d.status())
    #
    # switch = TuyaSwitch(BEDROOM_LIGHTS)
    #
    # print("Status:")
    # print(switch.status())
    #
    # print("Turning ON...")
    # switch.toggle()