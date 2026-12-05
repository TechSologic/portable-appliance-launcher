"""Boot the ISO with fixed, proportional and unsized VMDKs on a virtual USB drive."""
import argparse
from copy import deepcopy
import hashlib
from pathlib import Path
import subprocess
import tempfile
from xml.etree import ElementTree as ET

from boot_image import MARKER, ROOT, appliance_disk, boot, guest_command


def partition_hash(image):
    with image.open("rb") as handle:
        handle.seek(1024**2)
        return hashlib.file_digest(handle, "sha256").hexdigest()


def test(iso, directory, filesystem):
    files = directory / "files"
    files.mkdir()
    domain = ET.parse(ROOT / "examples" / MARKER)
    domain.find("memory").text = "128"
    domain.find("vcpu").text = "1"
    devices = domain.find("devices")
    template = devices.find("disk")
    devices.remove(template)
    for name, dev, capacity, size in (("system", "vda", "8M", "auto"), ("data", "vdb", "4M", "24MiB"),
                                       ("archive", "vdc", "16M", "auto"), ("seed", "vdd", "4M", None)):
        disk = deepcopy(template)
        filename = name + ".vmdk"
        disk.find("source").set("file", filename)
        disk.find("target").set("dev", dev)
        if size:
            disk.set("size", size)
        devices.append(disk)
        subprocess.run(["qemu-img", "create", "-q", "-f", "vmdk", files / filename, capacity], check=True)
    definition = files / MARKER
    domain.write(definition)
    for name, pattern in (("system", "write -P 0xa3 8388096 512"), ("archive", "write -P 0xb4 0 6M")):
        subprocess.run(["qemu-io", "-f", "vmdk", "-c", pattern, files / (name + ".vmdk")], check=True)
    image, fsid = appliance_disk(directory, "data", files, filesystem=filesystem, extra_mib=128)
    seed_hash = hashlib.sha256((files / "seed.vmdk").read_bytes()).hexdigest()
    before = partition_hash(image)

    def growth_order(output):
        fixed = output.index("Growing data.vmdk")
        first = output.index("Growing system.vmdk")
        second = output.index("Growing archive.vmdk")
        assert fixed < first < second, output

    def interrupt(vm, fsid, digest):
        def cmd(command):
            return guest_command(vm, command)
        cmd(f'test "$(sha256sum /dev/disk/by-uuid/{fsid} | cut -d" " -f1)" = {before}')
        # The two sparse copies fit. The third disk has 6 MiB of written grains.
        cmd(f'mount /dev/disk/by-uuid/{fsid} /mnt && '
            '(LC_ALL=C dd if=/dev/zero of=/mnt/fill bs=1M conv=fsync 2>/run/test-fill.log; '
            'grep -Fq "No space left on device" /run/test-fill.log) && '
            'truncate -s -2M /mnt/fill && sync -f /mnt && umount /mnt')
        failed = cmd(f'! appliance start {fsid} {digest}')
        growth_order(failed)
        assert "No space left on device" in failed, failed
        cmd(f'test -z "$(virsh list --uuid)" && mount /dev/disk/by-uuid/{fsid} /mnt && '
            'test -s /mnt/pal-growth-*.pending && rm /mnt/fill && umount /mnt')
        print("Fixed and first auto replacement completed. Second auto ran out of space.", flush=True)

    if filesystem == "ext4":
        first_host = directory / "first-host"
        first_host.mkdir()
        boot(iso, first_host, True, (image, fsid), definition=definition, exercise=interrupt)
        before = partition_hash(image)

    def exercise(vm, fsid, digest):
        def cmd(command):
            return guest_command(vm, command)
        cmd(f'test "$(sha256sum /dev/disk/by-uuid/{fsid} | cut -d" " -f1)" = {before}')
        cmd(f'vol=/run/appliance-launcher/{fsid}/volume')
        first = cmd(f'appliance start {fsid} {digest}')
        if filesystem == "ext4":
            assert "Growing archive.vmdk" in first and first.count("Growing ") == 1, first
        else:
            growth_order(first)
        cmd('budget=$(( $(stat -f -c %b "$vol") * $(stat -f -c %S "$vol") * 9 / 5120 )); '
            'remainder=$((budget - (24+4)*2048)); system=$(( (remainder+1)/3 * 512 )); '
            'archive=$(( remainder*512 - system )); test "$system" -gt 8388608')
        for dev, expected in (("vda", "$system"), ("vdb", "25165824"), ("vdc", "$archive"), ("vdd", "4194304")):
            cmd(f'test "$(virsh domblkinfo example-appliance {dev} | awk \'/Capacity/{{print $2}}\')" = "{expected}"')
        print(cmd('echo "guest capacities in bytes: $system 25165824 $archive 4194304; shared budget $((budget*512))"'),
              flush=True)
        cmd('test -z "$(find "$vol" -maxdepth 1 -name \'pal-growth-*.pending\')" && '
            'inodes=$(stat -c %i "$vol"/*.vmdk)')
        cmd('virsh destroy example-appliance && appliance maintain')
        second = cmd(f'appliance start {fsid} {digest}')
        assert "Growing " not in second, second
        cmd('test "$(stat -c %i "$vol"/*.vmdk)" = "$inodes" && virsh destroy example-appliance && appliance maintain')
        mount = "ntfs-3g -o ro" if filesystem == "ntfs" else "mount -o ro,noload"
        cmd(f'{mount} /dev/disk/by-uuid/{fsid} /mnt && '
            'qemu-io -r -f vmdk -c "read -P 0xa3 8388096 512" -c "read -P 0 $((system-512)) 512" /mnt/system.vmdk && '
            'qemu-io -r -f vmdk -c "read -P 0xb4 0 6M" /mnt/archive.vmdk && '
            f'test "$(sha256sum /mnt/seed.vmdk | cut -d" " -f1)" = {seed_hash} && umount /mnt')
        print(f"{filesystem} four-disk allocation, guest data and repeat launch passed.", flush=True)

    boot(iso, directory, True, (image, fsid), definition=definition, exercise=exercise)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path)
    parser.add_argument("filesystem", choices=("ext4", "ntfs"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="launcher-growth-") as work:
        test(args.iso.resolve(strict=True), Path(work), args.filesystem)
