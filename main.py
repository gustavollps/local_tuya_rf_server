import tinytuya

# Replace these with your Tuya IoT Platform credentials
API_KEY = "85uyrnfr9c4crqc7rj47"
API_SECRET = "992c0be959234977a3455a180d689932"
REGION = "us"  # Options: us, eu, cn, in, or az
DEVICE_ID = "ebf11e2a8804a232e09xdw"  # Needed to find the linked account


def get_tuya_keys():
    # Connect to the Tuya Cloud API
    cloud = tinytuya.Cloud(
        apiRegion=REGION,
        apiKey=API_KEY,
        apiSecret=API_SECRET,
        devId=DEVICE_ID
    )

    # Fetch all devices and their local keys
    devices = cloud.getdevices()

    print(f"\n{'Name':<25} | {'ID':<25} | {'Local Key':<20}")
    print("-" * 75)

    for dev in devices:
        name = dev.get('name', 'Unknown')
        id = dev.get('id', 'Unknown')
        key = dev.get('key', 'Unknown')
        print(f"{name:<25} | {id:<25} | {key:<20}")


if __name__ == "__main__":
    get_tuya_keys()