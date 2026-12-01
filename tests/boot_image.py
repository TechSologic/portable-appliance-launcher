"""Boot the hybrid ISO and exercise USB discovery before and after hot-plug."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import uuid

import pexpect

ROOT = Path(__file__).resolve().parents[1]
MARKER = "portable-appliance-launcher.xml"


def appliance_disk(directory, name):
    fsid = str(uuid.uuid4())
    files = directory / (name + "-files")
    files.mkdir()
    shutil.copyfile(ROOT / "examples" / MARKER, files / MARKER)
    subprocess.run(["qemu-img", "create", "-q", "-f", "vmdk", str(files / "system.vmdk"), "16M"], check=True)
    image = directory / (name + ".raw")
    with image.open("xb") as disk:
        disk.truncate(32 * 1024**2)
    subprocess.run(["sfdisk", "--quiet", str(image)], input=b"start=2048,type=83\n", check=True)
    subprocess.run(["mkfs.ext4", "-q", "-F", "-U", fsid, "-b", "4096", "-E", "offset=1048576",
                    "-d", str(files), str(image), str(31 * 256)], check=True)
    return image, fsid


def guest_command(console, command):
    token = secrets.token_hex(8)
    console.sendline(command + "; pal_rc=$?; printf '\\n%s%s=%s\\n' PAL " + token + ' "$pal_rc"')
    console.expect(r"PAL" + token + r"=(\d+)")
    output = console.before
    if console.match.group(1) != "0":
        raise RuntimeError(f"{command} failed in guest:\n{output}")
    return output


def boot(iso, directory, cold):
    external, fsid = appliance_disk(directory, "external")
    internal, internal_id = appliance_disk(directory, "internal")
    control_hash = hashlib.sha256(internal.read_bytes()).digest()
    monitor = directory / "monitor"
    args = ["-enable-kvm", "-cpu", "host", "-machine", "q35", "-m", "3072", "-smp", "2",
            "-no-reboot", "-display", "none", "-serial", "stdio",
            "-qmp", f"unix:{monitor},server=on,wait=off",
            "-device", "qemu-xhci", "-nic", "user,model=e1000",
            "-drive", f"if=none,file={iso},format=raw,readonly=on,id=bootstick",
            "-device", "usb-storage,drive=bootstick,removable=on,bootindex=1",
            "-drive", f"file={internal},format=raw,if=virtio",
            "-drive", f"file={external},format=raw,if=none,id=external"]
    device = "usb-storage,drive=external,removable=off,id=testssd"
    if cold:
        args.extend(["-device", device])
    vm = pexpect.spawn("qemu-system-x86_64", args, encoding="utf-8", codec_errors="replace", timeout=90)
    try:
        vm.expect_exact("Boot menu")
        vm.send("\x1b")
        vm.expect_exact("boot:")
        vm.sendline("live-amd64 console=tty0 console=ttyS0,115200")
        vm.expect_exact("New password:")
        password = secrets.token_hex(16)
        vm.sendline(password)
        vm.expect_exact("Retype new password:")
        vm.sendline(password)
        vm.expect_exact("login:")
        vm.sendline("root")
        vm.expect_exact("Password:")
        vm.sendline(password)
        vm.expect(r"root@[^\r\n]+#")
        guest_command(vm, 'test "$(findmnt -no FSTYPE /)" = overlay && '
                      'test "$(findmnt -no FSTYPE /run/live/medium)" = iso9660 && '
                      'test "$(wc -l </proc/swaps)" = 1 && systemctl is-active apparmor')
        guest_command(vm, 'test -z "$(virsh -c qemu:///system list --uuid)"')
        if not cold:
            guest_command(vm, 'test -z "$(appliance scan)"')
            with socket.socket(socket.AF_UNIX) as sock:
                sock.connect(str(monitor))
                sock.settimeout(5)
                with sock.makefile("rb") as responses:
                    if "QMP" not in json.loads(responses.readline()):
                        raise RuntimeError("missing QMP greeting")
                    for message in ({"execute": "qmp_capabilities"},
                                    {"execute": "device_add", "arguments": {"driver": "usb-storage",
                                     "drive": "external", "removable": False, "id": "testssd"}}):
                        sock.sendall(json.dumps(message).encode() + b"\n")
                        while True:
                            response = json.loads(responses.readline())
                            if "error" in response:
                                raise RuntimeError(str(response["error"]))
                            if "return" in response:
                                break
        guest_command(vm, "for i in $(seq 1 20); do test -b /dev/disk/by-uuid/" + fsid +
                      " && break; sleep 1; done; udevadm settle")
        found = guest_command(vm, "appliance scan")
        matches = re.findall(r"(/dev/\S+)\s+([0-9a-f-]{36})\s+([a-f0-9]{64})", found)
        expected_digest = hashlib.sha256((ROOT / "examples" / MARKER).read_bytes()).hexdigest()
        if len(matches) != 1 or matches[0][1:] != (fsid, expected_digest) or internal_id in found:
            raise RuntimeError("unexpected appliance candidates:\n" + found)
        guest_command(vm, "journalctl -b --no-pager -u 'appliance-discover@*' -u appliance-lifecycle"
                      " | grep -Fq " + fsid)
        guest_command(vm, "! appliance start " + fsid + " " + "0" * 64)
        guest_command(vm, 'test -z "$(virsh list --uuid)" && ! mountpoint -q /run/appliance-launcher/volume')
        vm.sendline("poweroff")
        vm.expect(pexpect.EOF)
    except (pexpect.ExceptionPexpect, RuntimeError) as error:
        raise RuntimeError(f"Boot test failed. Last console output:\n{vm.before[-2000:]}") from error
    finally:
        vm.close(force=True)
    if hashlib.sha256(internal.read_bytes()).digest() != control_hash:
        raise RuntimeError("internal control disk changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path)
    args = parser.parse_args()
    iso = args.iso.resolve(strict=True)
    if not iso.is_file() or "," in str(iso):
        parser.error("specify a regular ISO file with no comma in its path")
    for cold in (False, True):
        with tempfile.TemporaryDirectory(prefix="launcher-test-") as work:
            boot(iso, Path(work), cold)
        print(("Cold" if cold else "Hot-plug") + " USB discovery passed.", flush=True)
