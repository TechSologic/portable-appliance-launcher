"""Test Ethernet and WPA2 route selection on the booted ISO with simulated radios."""
import argparse
from pathlib import Path
import secrets
import tempfile
import time

from boot_image import boot, guest_command, qmp


def wait_for_access_point(vm):
    guest_command(vm, "for i in $(seq 1 20); do nmcli -t -f SSID device wifi list --rescan yes ifname wlan0 | "
                      "grep -Fxq Launcher-Test && break; sleep 1; done; "
                      "nmcli -t -f SSID device wifi list ifname wlan0 | grep -Fx Launcher-Test")


def start_access_point(vm):
    guest_command(vm, "modprobe mac80211_hwsim radios=2 && udevadm settle && "
                      "nmcli device set wlan1 managed no && ip netns add test-ap && "
                      "iw phy phy1 set netns name test-ap && ip -n test-ap link set lo up && "
                      "ip -n test-ap addr add 192.0.2.1/24 dev wlan1")
    password = secrets.token_hex(12)
    guest_command(vm, "printf '%s\\n' interface=wlan1 driver=nl80211 ssid=Launcher-Test hw_mode=g "
                      f"channel=1 wpa=2 wpa_passphrase={password} wpa_key_mgmt=WPA-PSK rsn_pairwise=CCMP "
                      ">/run/test-ap.conf && ip netns exec test-ap hostapd -B /run/test-ap.conf && "
                      "ip netns exec test-ap dnsmasq --interface=wlan1 --bind-interfaces --no-resolv "
                      "--dhcp-range=192.0.2.10,192.0.2.20,255.255.255.0,1h --address=/wifi-probe.test/192.0.2.1 "
                      "--pid-file=/run/test-ap-dnsmasq.pid")
    wait_for_access_point(vm)
    return password


def test_routes(vm, monitor):
    vm.timeout = 180
    guest_command(vm, "apt-get -qq update >/run/network-test-install.log 2>&1 && "
                      "DEBIAN_FRONTEND=noninteractive apt-get -y --no-install-recommends install hostapd iw "
                      ">>/run/network-test-install.log 2>&1")
    password = start_access_point(vm)
    guest_command(vm, "nmcli connection add type wifi ifname wlan0 con-name stale-test ssid Launcher-Test "
                      "connection.autoconnect no wifi-sec.key-mgmt wpa-psk wifi-sec.psk incorrect-test-password")
    guest_command(vm, "nmcli --wait 90 connection up stale-test >/run/stale-wifi.log 2>&1; "
                      "test \"$?\" = 4 && ! nmcli -t -f NAME connection show --active | grep -Fxq stale-test")
    guest_command(vm, "journalctl -b -u wpa_supplicant --no-pager | grep -F 'reason=WRONG_KEY' && "
                      "appliance-net reset && ! nmcli -t -f NAME connection show | grep -Fxq stale-test")
    wait_for_access_point(vm)
    vm.sendline("TERM=linux appliance-net wifi")
    vm.expect_exact("Launcher-Test")
    # The only access point is the last entry, below the wired connection.
    for _ in range(5):
        vm.send("\x1b[B")
        time.sleep(0.1)
    vm.send("\r")
    vm.expect(r"(?i)password")
    vm.send(password + "\r")
    vm.expect_exact("Deactivate", timeout=45)
    vm.send("\x1b")
    vm.expect(r"root@portable-launcher[^\r\n]+#")
    guest_command(vm, 'test "$(nmcli -g GENERAL.CONNECTION device show wlan0)" = Launcher-Test')
    guest_command(vm, "test -n \"$(ip -4 route show default | grep 'dev wlan0')\" && "
                      "wired=$(ip -4 route get 198.51.100.1 | sed -n 's/.* dev \\([^ ]*\\).*/\\1/p') && "
                      "test -n \"$wired\" && test \"$wired\" != wlan0")
    for up, interface in ((False, "wlan0"), (True, "$wired")):
        qmp(monitor, "set_link", {"name": "uplink", "up": up})
        guest_command(vm, "for i in $(seq 1 25); do ip -4 route get 198.51.100.1 | "
                          f'grep -q "dev {interface} " && break; sleep 1; done; '
                          f'ip -4 route get 198.51.100.1 | grep -F "dev {interface} "')
        if not up:
            guest_command(vm, "getent ahostsv4 wifi-probe.test | grep -F 192.0.2.1 && "
                              "ping -c1 -W3 wifi-probe.test")
    guest_command(vm, 'nmcli device disconnect "$wired" && '
                      'ip -4 route get 198.51.100.1 | grep -F "dev wlan0 " && '
                      'ping -c1 -W3 wifi-probe.test')
    guest_command(vm, 'nmcli device connect "$wired" && ip -4 route get 198.51.100.1 | grep -F "dev $wired "')
    guest_command(vm, "appliance-net reset && ! nmcli -t -f TYPE connection show | grep -Eq 'wireless|wifi'")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path)
    args = parser.parse_args()
    iso = args.iso.resolve(strict=True)
    if not iso.is_file() or "," in str(iso):
        parser.error("specify a regular ISO file with no comma in its path")
    with tempfile.TemporaryDirectory(prefix="launcher-network-") as work:
        directory = Path(work)
        boot(iso, directory, True, exercise=lambda vm, fsid, digest: test_routes(vm, directory / "monitor"))
    print("WPA2 credential recovery, cable failover, manual Wi-Fi selection, DNS and reset passed.", flush=True)
