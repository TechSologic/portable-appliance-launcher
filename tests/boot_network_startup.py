"""Exercise normal boot through the physical keyboard, with a disposable AP and appliance."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import time

import pexpect

from boot_image import guest_command, qmp
from boot_network import start_access_point
from boot_unattended import boot_sector, fixture


def wait_for(vm, condition):
    guest_command(vm, f"for i in $(seq 1 90); do {condition} && break; sleep 1; done; {condition}")


def key(monitor, code):
    qmp(monitor, "send-key", {"keys": [{"type": "qcode", "data": code}], "hold-time": 70})
    time.sleep(0.15)


def test(iso, directory, mode, tools_iso, emulate_host):
    recovery = mode == "ntfs-recovery"
    disk, _, payload = fixture(directory, "network-test", "ntfs" if recovery else "ext4",
                               boot_sector(directory), dirty_ntfs=recovery)
    monitor = directory / "monitor"
    cpu = (["-accel", "tcg,thread=single", "-cpu", "max,vendor=AuthenticAMD,svm=on,npt=off"]
           if emulate_host else ["-enable-kvm", "-cpu", "host"])
    args = [*cpu, "-machine", "q35", "-m", "3072", "-smp", "2", "-display", "none", "-serial", "stdio",
            "-no-reboot", "-monitor", "none", "-qmp", f"unix:{monitor},server=on,wait=off",
            "-nic", "user,model=e1000" if mode == "wired" else "none", "-device", "qemu-xhci",
            "-drive", f"if=none,id=boot,file={iso},format=raw,readonly=on",
            "-device", "usb-storage,drive=boot,removable=on,bootindex=1",
            "-drive", f"if=none,id=ssd,file={disk},format=raw"]
    if mode != "skip" and not recovery:
        args += ["-device", "usb-storage,drive=ssd"]
    if mode == "wifi":
        args += ["-cdrom", str(tools_iso)]
    vm = pexpect.spawn("qemu-system-x86_64", args, encoding="utf-8", codec_errors="replace", timeout=300)
    try:
        vm.expect_exact("Boot menu")
        vm.send("\x1b")
        vm.expect_exact("boot:")
        # The diagnostic shell is on a separate serial port from the boot UI.
        radio = "" if mode == "no-radio" or recovery else " modules_load=mac80211_hwsim"
        vm.sendline("live-amd64 systemd.debug_shell=ttyS0 console=tty0" + radio)
        vm.expect(r"root@[^\r\n]+#|:/#|~#|/ #")
        guest_command(vm, "stty -echo")
        if recovery:
            wait_for(vm, "grep -aq 'Waiting for an appliance drive' /dev/vcs1")
            guest_command(vm, "grep -aq 'Searching for an appliance drive' /dev/vcs1 && "
                              'test "$(cat /sys/class/tty/tty0/active)" = tty1')
            qmp(monitor, "device_add", {"driver": "usb-storage", "drive": "ssd"})
            wait_for(vm, "virsh domid network-test >/dev/null 2>&1")
            for message in ("Appliance drive found", "marked dirty", "dirty flag was cleared", "Starting the appliance"):
                guest_command(vm, f"grep -aFq '{message}' /dev/vcs1")
        if mode in ("wifi", "skip"):
            wait_for(vm, "grep -aq 'choose a Wi-Fi network' /dev/vcs3 && "
                         "test \"$(cat /sys/class/tty/tty0/active)\" = tty3")
            if mode == "skip":
                qmp(monitor, "device_add", {"driver": "usb-storage", "drive": "ssd"})
                guest_command(vm, "udevadm settle")
            guest_command(vm, 'test "$(systemctl show -p ActiveState --value appliance-network-setup)" = activating && '
                              '! systemctl is-active --quiet appliance-lifecycle && test -z "$(virsh list --uuid)"')
            if mode == "wifi":
                guest_command(vm, "mount -o ro /dev/sr0 /mnt && dpkg -i /mnt/*.deb >/run/test-tools.log")
                password = start_access_point(vm)
                key(monitor, "ret")
                wait_for(vm, "grep -aq Launcher-Test /dev/vcs3")
                for _ in range(5):
                    key(monitor, "down")
                key(monitor, "ret")
                wait_for(vm, "grep -aiq password /dev/vcs3")
                for char in password:
                    key(monitor, char)
                key(monitor, "ret")
                wait_for(vm, "ip -4 route show default dev wlan0 | grep -Fq 192.0.2.1")
                guest_command(vm, "ping -c1 -W3 wifi-probe.test && test -z \"$(virsh list --uuid)\"")
                key(monitor, "esc")
            else:
                # Leaving an unconnected picker returns to setup, keeping the guest stopped.
                key(monitor, "ret")
                wait_for(vm, "pgrep -x nmtui-connect >/dev/null")
                key(monitor, "esc")
                wait_for(vm, "grep -aq 'No default route yet' /dev/vcs3")
                guest_command(vm, 'test -z "$(virsh list --uuid)"')
                key(monitor, "o")
                key(monitor, "ret")

        wait_for(vm, "systemctl is-active --quiet appliance-lifecycle")
        guest_command(vm, 'test "$(virsh domid network-test)" -gt 0')
        if mode == "wired":
            guest_command(vm, "ip -4 route show default | grep -q '^default' && "
                              "nmcli -g TYPE device | grep -Fxq wifi")
        if mode in ("no-radio", "skip"):
            guest_command(vm, 'test -z "$(ip -4 route show default)$(ip -6 route show default)"')
        if emulate_host:
            # Verify the guest actually executes and reclaims the physical monitor.
            image = directory / "console.ppm"
            deadline = time.monotonic() + 360
            while time.monotonic() < deadline:
                qmp(monitor, "screendump", {"filename": str(image)})
                qr = subprocess.run(["zbarimg", "--quiet", "--raw", f"{image}[640x400]"],
                                    capture_output=True, text=True)
                if qr.stdout.strip() == payload:
                    break
                time.sleep(2)
            else:
                raise RuntimeError("guest QR did not appear on the host screen")
    finally:
        vm.close(force=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path)
    parser.add_argument("mode", choices=["wired", "wifi", "skip", "no-radio", "ntfs-recovery"])
    parser.add_argument("--ap-tools", type=Path, help="ISO containing Debian 13 amd64 hostapd and iw .debs")
    parser.add_argument("--emulate-host", action="store_true", help="emulate AMD SVM and decode the guest QR")
    args = parser.parse_args()
    if args.mode == "wifi" and not args.ap_tools:
        parser.error("wifi mode requires --ap-tools")
    with tempfile.TemporaryDirectory(prefix="launcher-network-boot-") as work:
        test(args.iso.resolve(strict=True), Path(work), args.mode, args.ap_tools, args.emulate_host)
    print(f"{args.mode}: normal boot passed", flush=True)
