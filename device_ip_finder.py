import tinytuya


DEVICE_ID = "eb11647aa823dec51aqn5k"
LOCAL_KEY = "i@Ao#z6DIIFuaM@n"
VERSION = 3.4
TIMEOUT = 10

BASE_IP = "192.168.0"
CANDIDATE_SUFFIXES = [166, 13, 60]


def status_has_dps(status):
    if not isinstance(status, dict) or "Err" in status:
        return False

    dps = status.get("dps") or status.get("data", {}).get("dps")
    return isinstance(dps, dict) and bool(dps)


def check_ip(ip):
    device = tinytuya.Device(
        DEVICE_ID,
        address=ip,
        local_key=LOCAL_KEY,
        version=VERSION,
        connection_timeout=TIMEOUT,
    )
    device.set_version(VERSION)
    device.set_socketTimeout(TIMEOUT)
    device.set_retry(False)

    try:
        status = device.status()
    except Exception:
        return None

    if status_has_dps(status):
        return ip
    return None


def main():
    if DEVICE_ID == "PUT_DEVICE_ID_HERE" or LOCAL_KEY == "PUT_LOCAL_KEY_HERE":
        print("Set DEVICE_ID and LOCAL_KEY at the top of this file first")
        return

    ips = [f"{BASE_IP}.{suffix}" for suffix in CANDIDATE_SUFFIXES]
    found_ips = []

    for ip in ips:
        print(f'testing for ip {ip}')
        found_ip = check_ip(ip)
        if found_ip:
            print(f'ip found {ip}')
            found_ips.append(found_ip)

    if found_ips:
        for ip in found_ips:
            print(ip)
    else:
        print("No IP found")


if __name__ == "__main__":
    main()
