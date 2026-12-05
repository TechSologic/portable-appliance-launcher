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


def appliance_disk(directory, name, files=None, invalid_marker=False, filesystem="ext4", extra_mib=1024,
                   dirty_ntfs=False):
    fsid = str(uuid.uuid4())
    if files is None:
        files = directory / (name + "-files")
        files.mkdir()
        shutil.copyfile(ROOT / "examples" / MARKER, files / MARKER)
        subprocess.run(["qemu-img", "create", "-q", "-f", "vmdk", str(files / "system.vmdk"), "16M"], check=True)
        if invalid_marker:
            (files / "backup").mkdir()
            (files / MARKER).rename(files / "alternate.xml")
            shutil.copyfile(files / "alternate.xml", files / "backup" / MARKER)
            (files / MARKER).symlink_to("alternate.xml")
        size_mib = 32
    else:
        # Space for guest writes and ext4 metadata beyond the populated files.
        size_mib = sum(f.stat().st_size for f in files.iterdir()) // 1024**2 + extra_mib
    image = directory / (name + ".raw")
    with image.open("xb") as disk:
        disk.truncate(size_mib * 1024**2)
    partition_type = {"ext4": "83", "ntfs": "7"}[filesystem]
    subprocess.run(["sfdisk", "--quiet", str(image)], input=f"start=2048,type={partition_type}\n".encode(), check=True)
    if filesystem == "ext4":
        subprocess.run(["mkfs.ext4", "-q", "-F", "-U", fsid, "-b", "4096", "-E", "offset=1048576",
                        "-d", str(files), str(image), str((size_mib - 1) * 256)], check=True)
    else:
        part = directory / (name + ".ntfs")
        with part.open("xb") as data:
            data.truncate((size_mib - 1) * 1024**2)
        subprocess.run(["mkntfs", "-q", "-Q", "-F", "-C", "-s", "512", "-p", "2048",
                        "-H", "255", "-S", "63", str(part)], check=True)
        # mkntfs may choose identical serial numbers for images created in the same second.
        subprocess.run(["ntfslabel", "-f", "--new-serial=" + secrets.token_hex(8), str(part)], check=True)
        for source in sorted(files.iterdir()):
            subprocess.run(["ntfscp", "-f", str(part), str(source), "/" + source.name], check=True)
        if dirty_ntfs:
            subprocess.run(["ntfsfix", str(part)], check=True)
        fsid = subprocess.check_output(["blkid", "-p", "-o", "value", "-s", "UUID", str(part)], text=True).strip()
        with part.open("rb") as src, image.open("r+b") as dest:
            dest.seek(1024**2)
            shutil.copyfileobj(src, dest, 4 * 1024**2)
        part.unlink()
    return image, fsid


def guest_command(console, command):
    token = secrets.token_hex(8)
    console.sendline(command + "; pal_rc=$?; printf '\\n%s%s=%s\\n' PAL " + token + ' "$pal_rc"')
    console.expect(r"PAL" + token + r"=(\d+)")
    output = console.before
    if console.match.group(1) != "0":
        raise RuntimeError(f"{command} failed in guest:\n{output}")
    return output


def qmp(monitor, command, arguments):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5)
        sock.connect(str(monitor))
        with sock.makefile("rb") as responses:
            if "QMP" not in json.loads(responses.readline()):
                raise RuntimeError("missing QMP greeting")
            for request in ({"execute": "qmp_capabilities"}, {"execute": command, "arguments": arguments}):
                sock.sendall(json.dumps(request).encode() + b"\n")
                while True:
                    response = json.loads(responses.readline())
                    if "error" in response:
                        raise RuntimeError(str(response["error"]))
                    if "return" in response:
                        break


def boot(iso, directory, cold, external_media=None, definition=None, exercise=None, removable=False,
         host_memory=3072):
    external, fsid = external_media or appliance_disk(directory, "external")
    internal, internal_id = appliance_disk(directory, "internal")
    decoy, decoy_id = appliance_disk(directory, "decoy", invalid_marker=True)
    control_hash = hashlib.sha256(internal.read_bytes()).digest()
    monitor = directory / "monitor"
    host_mac = "52:54:00:16:24:35" if cold else "52:54:00:16:24:46"
    args = ["-enable-kvm", "-cpu", "host", "-machine", "q35" if cold else "pc", "-m", str(host_memory), "-smp", "2",
            "-no-reboot", "-display", "none", "-serial", "stdio",
            "-qmp", f"unix:{monitor},server=on,wait=off",
            "-device", "qemu-xhci", "-nic", f"user,id=uplink,model=e1000,mac={host_mac}",
            "-drive", f"if=none,file={iso},format=raw,readonly=on,id=bootstick",
            "-device", "usb-storage,drive=bootstick,removable=on,bootindex=1",
            "-drive", f"file={internal},format=raw,if=virtio",
            "-drive", f"file={decoy},format=raw,if=none,id=decoy",
            "-device", "usb-storage,drive=decoy,id=decoy-device",
            "-drive", f"file={external},format=raw,if=none,id=external"]
    device = "usb-storage,drive=external,id=testssd,removable=" + ("on" if removable else "off")
    if cold:
        args.extend(["-device", device])
    vm = pexpect.spawn("qemu-system-x86_64", args, encoding="utf-8", codec_errors="replace", timeout=90)
    try:
        vm.expect_exact("Boot menu")
        vm.send("\x1b")
        vm.expect_exact("boot:")
        vm.sendline("live-amd64 appliance.maintenance console=tty0 console=ttyS0,115200")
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
        guest_command(vm, "test ! -e /etc/portable-boot-test && touch /etc/portable-boot-test")
        if not cold:
            guest_command(vm, 'test -z "$(appliance scan)"')
            qmp(monitor, "device_add", {"driver": "usb-storage", "drive": "external",
                                        "removable": removable, "id": "testssd"})
        guest_command(vm, "for i in $(seq 1 20); do test -b /dev/disk/by-uuid/" + fsid +
                      " && break; sleep 1; done; udevadm settle")
        found = guest_command(vm, "appliance scan")
        matches = re.findall(r"(/dev/\S+)\s+([0-9A-Fa-f-]+)\s+([a-f0-9]{64})", found)
        expected_digest = hashlib.sha256((definition or ROOT / "examples" / MARKER).read_bytes()).hexdigest()
        if len(matches) != 1 or matches[0][1:] != (fsid, expected_digest) or internal_id in found or decoy_id in found:
            raise RuntimeError("unexpected appliance candidates:\n" + found)
        guest_command(vm, "journalctl -b --no-pager -u 'appliance-discover@*' -u appliance-lifecycle"
                      " | grep -Fq " + fsid)
        guest_command(vm, "! appliance start " + fsid + " " + "0" * 64)
        guest_command(vm, f'test -z "$(virsh list --uuid)" && ! mountpoint -q /run/appliance-launcher/{fsid}/volume')
        if exercise:
            exercise(vm, fsid, expected_digest)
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
    for removable, kind in ((False, "USB SSD"), (True, "USB flash drive")):
        for cold in (False, True):
            with tempfile.TemporaryDirectory(prefix="launcher-test-") as work:
                boot(iso, Path(work), cold, removable=removable)
            print(("Cold" if cold else "Hot-plug") + f" {kind} discovery passed.", flush=True)
