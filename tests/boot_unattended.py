"""Check single-guest selection, local QR display and keyboard input on a booted ISO."""
import argparse
from pathlib import Path
import hashlib
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import uuid
from xml.etree import ElementTree as ET

from boot_image import MARKER, ROOT, appliance_disk, qmp


def test_card(payload):
    xpm = subprocess.check_output(["qrencode", "-t", "XPM", "-s", "1", "-m", "4", "-o", "-", payload], text=True)
    rows = re.findall(r'^"([FB]+)"', xpm, re.M)
    assert rows and len(rows) == len(rows[0]), "unexpected qrencode XPM format"
    pixels = bytearray([15]) * (320 * 200)
    scale = 5
    for y, row in enumerate(rows):
        line = b"".join(bytes([0 if color == "F" else 15]) * scale for color in row)
        for dy in range(scale):
            start = (y * scale + dy + (200 - len(rows) * scale) // 2) * 320 + (320 - len(line)) // 2
            pixels[start:start + len(line)] = line
    return pixels


def fixture(directory, name, filesystem, bootsector):
    files = directory / (name + "-files")
    files.mkdir()
    domain = ET.parse(ROOT / "examples" / MARKER)
    domain.find("name").text = name
    domain.find("uuid").text = str(uuid.uuid4())
    domain.find("memory").text = "128"
    domain.find("vcpu").text = "1"
    mac = ":".join(f"{octet:02x}" for octet in secrets.token_bytes(3))
    domain.find("devices/interface/mac").set("address", "52:54:00:" + mac)
    domain.write(files / MARKER)
    record = bytearray(bootsector)
    record[400:416] = secrets.token_bytes(16)
    payload = name + "-" + record[400:404].hex()
    raw = directory / (name + ".img")
    with raw.open("xb") as f:
        f.write(record)
        f.write(b"?" * 512)
        f.write(test_card(payload))
        f.write(test_card(payload + "-enter"))
        f.truncate(2 * 1024**2)
    subprocess.run(["qemu-img", "convert", "-f", "raw", "-O", "vmdk", str(raw), str(files / "system.vmdk")], check=True)
    image, _ = appliance_disk(directory, name, files, filesystem=filesystem, extra_mib=32)
    return image, bytes(record), payload


def wrote_record(directory, image, filesystem, record):
    # Inspect a throwaway copy. Guest execution is proven by LBA 1, which was
    # filled with question marks before start and is unique to each guest.
    part = directory / "probe.part"
    disk = directory / "probe.vmdk"
    sector = directory / "probe.sector"
    with image.open("rb") as src, part.open("wb") as dest:
        src.seek(1024**2)
        shutil.copyfileobj(src, dest)
    disk.unlink(missing_ok=True)
    if filesystem == "ext4":
        subprocess.run(["debugfs", "-R", f"dump /system.vmdk {disk}", str(part)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    else:
        with disk.open("wb") as dest:
            result = subprocess.run(["ntfscat", "-f", str(part), "/system.vmdk"], stdout=dest, stderr=subprocess.DEVNULL)
        if result.returncode:
            return False
    result = subprocess.run(["qemu-img", "dd", "-f", "vmdk", f"if={disk}", f"of={sector}",
                             "bs=512", "skip=1", "count=2"], capture_output=True)
    return result.returncode == 0 and sector.read_bytes()[:512] == record


def boot_sector(directory):
    obj, sector = directory / "boot.o", directory / "boot.bin"
    subprocess.run(["as", "--32", "-o", obj, ROOT / "tests" / "unattended-guest.S"], check=True)
    subprocess.run(["ld", "-m", "elf_i386", "-Ttext", "0x7c00", "--oformat", "binary", "-o", sector, obj], check=True)
    return sector.read_bytes()


def await_display(directory, vm, monitor, expected, timeout):
    deadline = time.monotonic() + timeout
    screen = directory / "host.ppm"
    while vm.poll() is None and time.monotonic() < deadline:
        if monitor.exists():
            qmp(monitor, "screendump", {"filename": str(screen)})
            result = subprocess.run(["zbarimg", "--quiet", "--raw", str(screen)], capture_output=True, text=True)
            if result.stdout.strip() == expected:
                return
        time.sleep(2)
    raise RuntimeError(f"could not decode {expected} from the launcher monitor")


def key(monitor, name):
    qmp(monitor, "send-key", {"keys": [{"type": "qcode", "data": name}]})


def test(iso, directory, emulate_host=False, both_at_boot=False):
    sector = boot_sector(directory)
    cold = fixture(directory, "cold", "ext4", sector)
    hot = fixture(directory, "hot", "ntfs", sector)
    monitor = directory / "monitor"
    cpu = (["-accel", "tcg,thread=single", "-cpu", "max,vendor=AuthenticAMD,svm=on,npt=off"]
           if emulate_host else ["-enable-kvm", "-cpu", "host"])
    timeout = 600 if emulate_host else 180
    args = ["qemu-system-x86_64", *cpu, "-machine", "q35", "-m", "3072", "-smp", "2",
            "-no-reboot", "-display", "none", "-serial", "none", "-monitor", "none", "-device", "qemu-xhci",
            "-qmp", f"unix:{monitor},server=on,wait=off", "-nic", "user,model=e1000",
            "-drive", f"if=none,id=boot,file={iso},format=raw,readonly=on",
            "-device", "usb-storage,drive=boot,removable=on,bootindex=1",
            "-drive", f"if=none,id=cold,file={cold[0]},format=raw", "-device", "usb-storage,drive=cold",
            "-blockdev", f"driver=raw,node-name=hot,file.driver=file,file.filename={hot[0]}"]
    if both_at_boot:
        args.extend(["-device", "usb-storage,drive=hot,id=second"])
    original_hot = hashlib.sha256(hot[0].read_bytes()).digest()
    second = {"driver": "usb-storage", "drive": "hot", "id": "second"}
    vm = subprocess.Popen(args, stdin=subprocess.DEVNULL)
    try:
        await_display(directory, vm, monitor, cold[2], timeout)
        if not both_at_boot:
            qmp(monitor, "device_add", second)
        key(monitor, "ret")
        await_display(directory, vm, monitor, cold[2] + "-enter", 90)
        # Allow hot-plug discovery time to try the second disk.
        time.sleep(12)
        assert hashlib.sha256(hot[0].read_bytes()).digest() == original_hot, "extra drive was modified"
        assert wrote_record(directory, cold[0], "ext4", cold[1]), "selected guest did not execute"
        print("Guest QR decoded, keyboard reached the guest, extra drive remained byte-identical.", flush=True)
        qmp(monitor, "device_del", {"id": "second"})
        key(monitor, "q")
        screen = directory / "stopped.ppm"
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            qmp(monitor, "screendump", {"filename": str(screen)})
            status = subprocess.check_output(["tesseract", str(screen), "stdout", "--psm", "6"],
                                             stderr=subprocess.DEVNULL, text=True)
            if "safe to remove" in status.lower():
                break
            time.sleep(2)
        else:
            raise RuntimeError("host monitor did not return to safe-removal status")
        qmp(monitor, "device_add", second)
        await_display(directory, vm, monitor, hot[2], timeout)
        print("Host displayed safe removal and then the newly reattached NTFS guest's QR.", flush=True)
    finally:
        vm.terminate()
        vm.wait(timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path)
    parser.add_argument("--emulate-host", action="store_true", help="simulate a host with AMD virtualization extensions")
    parser.add_argument("--both-at-boot", action="store_true", help="attach both drives before powering on")
    args = parser.parse_args()
    iso = args.iso.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="launcher-unattended-") as work:
        test(iso, Path(work), args.emulate_host, args.both_at_boot)
