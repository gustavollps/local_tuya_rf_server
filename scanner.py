import pprint

import tinytuya
from tinytuya import scanner as tinytuya_scanner

# Replace these with your Tuya IoT Platform credentials
API_KEY = "85uyrnfr9c4crqc7rj47"
API_SECRET = "992c0be959234977a3455a180d689932"
REGION = "us"  # Options: us, eu, cn, in, or az
DEVICE_ID = "ebf11e2a8804a232e09xdw"  # Needed to find the linked account
LOCAL_SCAN_TIME = 8  # Seconds to listen for local Tuya UDP broadcasts


def get_tuya_keys():
    cloud = tinytuya.Cloud(
        apiRegion=REGION,
        apiKey=API_KEY,
        apiSecret=API_SECRET,
        devId=DEVICE_ID,
    )

    devices = cloud.getdevices()
    discovered = tinytuya_scanner.devices(
        verbose=False,
        color=False,
        poll=False,
        byID=True,
        scantime=LOCAL_SCAN_TIME,
        tuyadevices=devices,
    )

    print(f"\n{'Name':<25} | {'ID':<25} | {'IP':<15} | {'Local Key':<20}")
    print("-" * 93)

    pprint.pprint(devices)
    for dev in devices:
        name = dev.get("name", "Unknown")
        device_id = dev.get("id", "Unknown")
        local = discovered.get(device_id, {})
        ip = (
            dev.get("ip")
            or dev.get("local_ip")
            or dev.get("last_ip")
            or local.get("ip")
            or "Unknown"
        )
        key = dev.get("key", "Unknown")
        print(f"{name:<25} | {device_id:<25} | {ip:<15} | {key:<20}")


if __name__ == "__main__":
    get_tuya_keys()
